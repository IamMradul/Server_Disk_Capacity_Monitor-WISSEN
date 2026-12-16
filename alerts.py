"""Evaluate disk alerts in chronological order, independently for each rule."""
import argparse
import csv
import json
import math
import os
import sys
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from typing import NamedTuple


class Decision(NamedTuple):
    day: date
    order: tuple
    line: str
    calculation: str = ""


def read_usage(path):
    seen, valid = set(), {}
    with open(path, encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        fields = {"date", "host", "used_gb", "total_gb", "inode_pct"}
        if not fields.issubset(reader.fieldnames or []):
            raise ValueError("missing CSV columns")
        for row in reader:
            try:
                host = (row["host"] or "").strip()
                day = date.fromisoformat((row["date"] or "").strip())
                if not host or not host.isprintable():
                    raise ValueError("invalid host")
                key = host, day
                if key in seen:
                    valid.pop(key, None)
                    raise ValueError(f"duplicate {host} {day}, all copies skipped")
                seen.add(key)
                if None in row or None in row.values():
                    raise ValueError("wrong number of columns")
                used, total, inode = (Fraction(Decimal(row[k])) for k in
                                      ("used_gb", "total_gb", "inode_pct"))
                if total <= 0 or not 0 <= used <= total or not 0 <= inode <= 100:
                    raise ValueError("usage or capacity out of range")
                valid[key] = (day, used, total, inode)
            except (ValueError, InvalidOperation, OverflowError) as error:
                print(f"Warning: line {reader.line_num} skipped ({error})", file=sys.stderr)
    hosts = defaultdict(list)
    for key in sorted(valid):
        hosts[key[0]].append(valid[key])
    return hosts


def fmt(value):
    if isinstance(value, Fraction):
        value = Decimal(value.numerator) / Decimal(value.denominator)
    return str(int(value)) if value == int(value) else format(value, "f").rstrip("0")


def evaluate(rows, rule):
    kind = rule["type"]
    rid = str(rule["id"])
    order = (0, int(rid)) if rid.isdecimal() else (1, rid)
    name = f"{rid} {rule['host']} {kind}"

    def quiet(day, status, reason):
        return Decision(day, order, f"{day} {name} | {status}: {reason}")

    active = False
    streak = 0
    previous_gap = None
    for key in ("lookback_days", "streak_days"):
        if key in rule and (type(rule[key]) is not int or rule[key] < 1):
            raise ValueError(f"{key} must be a positive integer")
    for i, (day, used, total, inode) in enumerate(rows):
        pct = used * 100 / total
        if kind == "utilization_pct":
            limit = rule["threshold_pct"]
            reset = Fraction(limit) - Fraction(rule["hysteresis_pct"])
            if active and pct >= reset:
                yield quiet(day, "SUPPRESSED", f"{fmt(pct)}% remains active until below {fmt(reset)}%")
                continue
            if pct < limit:
                if active:
                    yield quiet(day, "RESET", f"{fmt(pct)}% < {fmt(reset)}%")
                else:
                    yield quiet(day, "BELOW", f"{fmt(pct)}% < {fmt(limit)}%")
                active = False
                continue
            active = True
            label = f">= {fmt(limit)}%"
            why = f"{fmt(used)} / {fmt(total)} x 100 = {fmt(pct)}%"

        elif kind == "daily_growth_gb":
            delta, n = rule["min_delta_gb"], rule["streak_days"]
            if i == 0:
                yield quiet(day, "WAITING", "Need a previous reading for daily growth")
                continue
            days = (day - rows[i-1][0]).days
            change = used - rows[i-1][1]
            if days != 1 or change < delta:
                reason = (f"{days} days between readings, streak broken" if days != 1
                          else f"{fmt(change)} GB < {fmt(delta)} GB")
                yield quiet(day, "RESET" if streak else ("GAP" if days != 1 else "BELOW"), reason)
                streak = 0
                continue
            streak += 1
            if streak != n:
                if streak < n:
                    yield quiet(day, "WAITING", f"{fmt(change)} GB growth, streak {streak}/{n}")
                else:
                    yield quiet(day, "SUPPRESSED", f"Streak already triggered on day {n}, now day {streak}")
                continue
            label = f">= {fmt(delta)}GB ({n}d)"
            steps = []
            for j in range(i-n+1, i+1):
                a, b = rows[j-1][1], rows[j][1]
                steps.append(f"{fmt(b)} - {fmt(a)} = {fmt(b-a)}")
            why = "Daily growth (GB): " + ", ".join(steps)

        elif kind == "days_to_full":
            n, limit = rule["lookback_days"], rule["max_days_left"]
            if i < n:
                yield quiet(day, "WAITING", f"{i+1}/{n+1} readings for {n} gaps")
                continue
            start, initial = rows[i-n][:2]
            span = (day - start).days
            rate = (used - initial) / span
            left = (total - used) / rate if rate > 0 else None
            if left is None or left > limit:
                reason = (f"Growth {fmt(rate)} GB/day is not positive" if left is None
                          else f"{fmt(left)} days > {fmt(limit)} days")
                yield quiet(day, "RESET" if active else "CLEAR", reason)
                active = False
                continue
            if active:
                yield quiet(day, "SUPPRESSED", f"Still within limit ({fmt(left)} <= {fmt(limit)} days)")
                continue
            active = True
            label = f"<= {fmt(limit)}d ({math.ceil(left)}d)"
            why = (f"({fmt(used)} - {fmt(initial)}) / {span} days = {fmt(rate)} GB/day, "
                   f"({fmt(total)} - {fmt(used)}) / {fmt(rate)} = {fmt(left)} days")

        elif kind == "inode_divergence":
            limit = rule["min_gap_pct"]
            old, previous_gap = previous_gap, inode - pct
            if old is None:
                yield quiet(day, "WAITING", f"Gap {fmt(previous_gap)} points, no previous reading")
                continue
            if previous_gap < limit:
                yield quiet(day, "RESET" if old >= limit else "BELOW",
                      f"Gap {fmt(previous_gap)} < {fmt(limit)} points")
                continue
            if old >= limit:
                yield quiet(day, "SUPPRESSED", f"Previous gap {fmt(old)} already >= {fmt(limit)} points")
                continue
            label = f">= {fmt(limit)}%"
            why = (f"Previous gap {fmt(old)} points, now {fmt(inode)}% - "
                   f"{fmt(pct)}% disk = {fmt(previous_gap)} points")
        else:
            raise ValueError(f"unknown rule type {kind}")
        yield Decision(day, order, f"{day} {name} {label}", why)


def use_color():
    if not sys.stdout.isatty() or "NO_COLOR" in os.environ or os.getenv("TERM") == "dumb":
        return False
    if os.name != "nt":
        return True

    # Windows consoles need virtual terminal processing for ANSI styles.
    import ctypes
    import msvcrt
    console = ctypes.windll.kernel32
    handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdout.fileno()))
    mode = ctypes.c_ulong()
    if not console.GetConsoleMode(handle, ctypes.byref(mode)):
        return False
    return bool(console.SetConsoleMode(handle, mode.value | 0x0001 | 0x0004))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("usage")
    parser.add_argument("rules")
    parser.add_argument("--explain", action="store_true")
    parser.add_argument("--trace", metavar="HOST", help="Show every rule decision for one host")
    args = parser.parse_args()
    try:
        hosts = read_usage(args.usage)
        with open(args.rules, encoding="utf-8-sig") as source:
            rules = json.load(source, parse_float=Decimal)
        events = []
        if args.trace is not None:
            rules = [r for r in rules if r["host"] == args.trace]
            if not rules:
                parser.error(f"No rules for {args.trace}")
            if not hosts.get(args.trace):
                parser.error(f"No valid readings for {args.trace}")
        for rule in rules:
            for event in evaluate(hosts[rule["host"]], rule):
                if args.trace or event.calculation:
                    events.append(event)
        events.sort(key=lambda event: event[:2])
    except (OSError, ValueError, TypeError, KeyError, IndexError, ZeroDivisionError) as error:
        parser.error(str(error))

    color = use_color()
    for _, _, line, why in events:
        if not why:
            print(line)
            continue
        if args.explain or args.trace:
            line = "ALERT: " + line
        print(f"\033[1;31m{line}\033[0m" if color else line)
        if args.explain:
            print("  " + why)


if __name__ == "__main__":
    main()
