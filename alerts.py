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
            if pct < Fraction(limit) - Fraction(rule["hysteresis_pct"]):
                active = False
            if active or pct < limit:
                continue
            active = True
            label = f">= {fmt(limit)}%"
            why = f"{fmt(used)} / {fmt(total)} x 100 = {fmt(pct)}%"

        elif kind == "daily_growth_gb":
            delta, n = rule["min_delta_gb"], rule["streak_days"]
            daily = i > 0 and (day - rows[i-1][0]).days == 1
            streak = streak + 1 if daily and used - rows[i-1][1] >= delta else 0
            if streak != n:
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
                continue
            start, initial = rows[i-n][:2]
            span = (day - start).days
            rate = (used - initial) / span
            if rate <= 0 or (total - used) / rate > limit:
                active = False
                continue
            if active:
                continue
            active = True
            left = (total - used) / rate
            label = f"<= {fmt(limit)}d ({math.ceil(left)}d)"
            why = (f"({fmt(used)} - {fmt(initial)}) / {span} days = {fmt(rate)} GB/day, "
                   f"({fmt(total)} - {fmt(used)}) / {fmt(rate)} = {fmt(left)} days")

        elif kind == "inode_divergence":
            limit = rule["min_gap_pct"]
            old, previous_gap = previous_gap, inode - pct
            if old is None or not old < limit <= previous_gap:
                continue
            label = f">= {fmt(limit)}%"
            why = (f"Previous gap {fmt(old)} points, now {fmt(inode)}% - "
                   f"{fmt(pct)}% disk = {fmt(previous_gap)} points")
        else:
            raise ValueError(f"unknown rule type {kind}")
        rid = str(rule["id"])
        order = (0, int(rid)) if rid.isdecimal() else (1, rid)
        yield day, order, f"{day} {rule['id']} {rule['host']} {kind} {label}", why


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
    args = parser.parse_args()
    try:
        hosts = read_usage(args.usage)
        with open(args.rules, encoding="utf-8-sig") as source:
            rules = json.load(source, parse_float=Decimal)
        alerts = sorted(event for r in rules for event in evaluate(hosts[r["host"]], r))
    except (OSError, ValueError, TypeError, KeyError, IndexError, ZeroDivisionError) as error:
        parser.error(str(error))

    color = use_color()
    for _, _, line, why in alerts:
        if args.explain:
            line = "ALERT: " + line
        print(f"\033[1;31m{line}\033[0m" if color else line)
        if args.explain:
            print("  " + why)


if __name__ == "__main__":
    main()
