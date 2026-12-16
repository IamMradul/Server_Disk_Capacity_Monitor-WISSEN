# Server Disk Capacity Monitor | AI prompt log

## 01 · Requirements and planning

**Prompt 1**

> Review the attached Wissen Technology placement brief. Before writing code, explain the required behaviour, recommend a stack, and present a step-by-step implementation and verification plan. Identify ambiguous cases and suggest optional enhancements that preserve the required CLI output. Keep a separate Markdown log of all project prompts with polished wording.

**Review notes**

The sample CSV covers only part of the illustrated output. Use a separate complete fixture to check all four rules. Missing dates and ID ordering need documented assumptions. No implementation or tests have been run yet.

## 02 · Implementation and verification


**Prompt 2**

> Implement the four rules from the Wissen brief in one concise Python 3 script and one test file using only the standard library. Support `python alerts.py disk_usage.csv rules.json`. Highlight alerts in the terminal. Print only alert lines by default and add the underlying values and arithmetic with `--explain`.
>
> Warn about invalid rows and discard them. Reject all copies of a duplicate host/date. Process each host chronologically and order alerts by date and numeric rule ID. Break daily growth streaks at missing dates. For inode divergence, compare with the previous available reading.
>
> Wait for N + 1 readings for a forecast over N gaps. Divide net growth by actual elapsed days, compare the exact estimate and round up only in the displayed parentheses. Fire again only after the condition clears.
>
> Run focused tests for boundaries, resets, date gaps, unsorted input, invalid data, nonpositive growth and output ordering. Report observed results and write a one-page README covering execution, decisions, prompts and any genuine mistakes and corrections.

**Verification notes**

The first 13 tests passed. A separate check exposed loss of threshold precision in the alert label. The final suite adds checks for that label, an unaffected host on a duplicate date and rearming a forecast after a flat day. All 16 passed.

## 03 · Terminal formatting

**Prompt 3**

> Preserve the rule engine and default alert text. Render alert lines in bold red on compatible terminals, including Windows. In explanation mode only, prefix each alert with `ALERT: ` and reset the colour before printing its calculation. Keep redirected output free of colour codes and omit days without alerts. Update the README and tests, run the complete suite and report the results.

**Verification notes**

All 20 tests passed on Linux. A pseudo-terminal check confirmed the colour reset before each calculation. The Windows console calls were tested with mocks.

## 04 · Alert suppression explanations

**Prompt 4**

> I want you to add a feature to my code :
> Alert Suppression Explanation
> This complements the explainable alerts feature.
> Sometimes understanding why an alert **didn't fire** is equally important.


**Implementation and verification**

The optional `--trace HOST` view shows each rule decision for one host. It works with `--explain`. Five new tests cover the four rules, host filtering and combined output. All 25 tests passed.
