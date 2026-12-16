# Server Disk Capacity Monitor

Use Python 3.8+ with the standard library. Unzip the project and run these commands from its folder.

```sh
python alerts.py disk_usage.csv rules.json
python alerts.py disk_usage.csv rules.json --explain
python -m unittest -v
```

The included sample extends the brief’s CSV and triggers all four rules. Alerts appear in bold yellow on ANSI terminals. Redirection, a dumb terminal or NO_COLOR gives plain text. Only --explain adds calculations. Warnings go to stderr.

## Decisions

- Sort readings by date within each host. Warn and skip invalid rows. Discard every copy of a repeated host/date. Sort alerts by date, then numeric ID (2 before 10). Text IDs follow in alphabetical order.
- **Utilization** fires at or above the limit. Rearm strictly below the limit minus hysteresis.
- **Daily growth** fires once when the required consecutive increases reach the streak length. A smaller increase or missing day breaks the streak.
- **Days to full** waits for N + 1 readings. Across the last N gaps, divide net GB growth by elapsed calendar days. For positive growth, compare remaining GB divided by that rate with the limit using exact fractions. Round up only for the parenthesized estimate. Rearm when the condition becomes false, including nonpositive growth.
- **Inode divergence** needs a previous available reading below the gap limit and a current gap at or above it. The first reading alone cannot trigger it.

## AI use and verification

I asked ChatGPT to review the brief and suggest a plan, then requested a two-file Python implementation, highlighted alerts, explanations and focused tests. PROMPTS.md records both requests.

The first implementation shortened the threshold 86.500000001% to 86.5% in the output. That made an earlier reading of 86.5% look eligible even though the decision was correct. The fix preserves decimal thresholds in labels. A regression test checks both the date and the printed threshold.

All 16 command-line tests passed on Python 3.12.16. They cover boundaries, resets, gaps, bad data, ordering and explanations.
