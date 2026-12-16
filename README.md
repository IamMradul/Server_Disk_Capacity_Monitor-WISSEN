# Server Disk Capacity Monitor

Replay daily server snapshots to find when disk or inode capacity first becomes a concern. The sample covers two hosts and produces four alerts. Python 3.8+ is the only requirement.

```sh
python alerts.py disk_usage.csv rules.json
python alerts.py disk_usage.csv rules.json --explain
python alerts.py disk_usage.csv rules.json --trace db-prod-01
python -m unittest -v
```

![Two sample graphs. Disk usage reaches 86.5% on September 3. The inode gap reaches 25 points on September 8.](sample-trends.png)

## Reading the alerts

Each JSON rule selects a host by name. The monitor sorts that host’s CSV readings by date and tracks each rule independently. Alerts appear by date, then numeric ID (2 before 10). Text IDs follow alphabetically.

| Rule | Trigger and reset | Sample result |
| --- | --- | --- |
| Utilization | Fire at or above the threshold. Reset strictly below threshold minus hysteresis. | Sep 3 · 86.5% exceeds 85%. Exactly 82% keeps the alert active. |
| Daily growth | Fire once per streak. A missed date or smaller increase breaks it. | Sep 5 · 270 → 310 → 350 GB gives two consecutive 40 GB increases. |
| Days to full | Wait for N + 1 readings. Divide net growth over N gaps by elapsed calendar days. Rearm when the forecast exceeds the limit or growth becomes nonpositive. | Sep 6 · Four gaps span five days. Compare the exact 3.125 days with 5. Round up only for display. |
| Inode divergence | Fire when inode usage minus disk usage crosses from below the limit to at least the limit. Use the previous available reading. | Sep 8 · The gap rises from 24 to 25 percentage points. |

![Forecast alert in explanation mode. The server has 100 GB free and grows by 32 GB per day.](forecast-alert.png)

**Why was there no alert?** `--trace HOST` shows every decision for that host. On Sep 4, disk usage is 88%. The Sep 3 alert is still active, so another alert is **SUPPRESSED**. Usage must fall below 82% to **RESET**. The forecast is **WAITING** for its fifth reading. Combine with `--explain` for calculations on fired alerts.

Default output skips quiet days. Trace and explanation modes prefix fired alerts with `ALERT: `. Supported terminals highlight alerts in bold red. Files and pipes stay plain. Invalid rows and all copies of duplicate host/date pairs are skipped with warnings on stderr.

## Verification and AI use

**25 tests passed** on Linux with Python 3.12.16, covering boundaries, resets, missing dates, invalid rows, ordering, tracing and formatting. The Windows console test used a simulated API.

I asked ChatGPT to plan the tool, implement and test the rules, then refine terminal output and explain suppressed alerts. [PROMPTS.md](PROMPTS.md) records those requests. The first version displayed 86.500000001% as 86.5%, making a lower reading look eligible. Preserving decimal labels fixed the discrepancy. A regression test checks the alert date and printed threshold.
