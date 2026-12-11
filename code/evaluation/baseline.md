# Baseline (m1, deterministic only, no messages or images)

How to reproduce:
- `python code/main.py --split samples`
- `python code/evaluation/score.py code/evaluation/sample_predictions.csv --diffs`

## Sample scores (25 public samples)

| Variant | amount (within 1 unit) | status | method | plan | earliest | changes | amount mean rel err |
|---|---|---|---|---|---|---|---|
| fixed, max3 (design default) | 2 | 14 | 14 | 13 | 14 | 21 | 14.1% |
| **fixed, mean90 (adopted)** | 2 | **15** | **17** | **16** | 14 | 21 | **13.2%** |
| fixed, last30 | 2 | 15 | 17 | 16 | 14 | 21 | 13.7% |
| rolling, max3 | 2 | 13 | 13 | 12 | 12 | 21 | 14.1% |
| rolling, mean90 | 2 | 13 | 15 | 14 | 13 | 22 | 13.2% |
| rolling, last30 | 2 | 13 | 15 | 14 | 13 | 22 | 13.7% |
| fixed, max3, pending=in_balance | 2 | 14 | 14 | 13 | 14 | 21 | 14.5% |
| fixed, max3, salary=confirmed_only | 0 | 7 | 7 | 7 | 7 | 22 | 44.7% |

Decisions taken from this table:
- **`mean90` is adopted.** Over `max3` it gains 3 plans, 3 methods and 1 status, which passes the ≥2-sample rule.
- **The fixed window is kept** (D2). The rolling window is worse on every column.
- **`pending=reserve` is kept.** It's the spec rule, and the difference is within noise.

Full evaluation run: 250 of 250 rows pass the output contract.

## Why the change samples (06, 11, 21) don't fire

| Request | Change search reached? | Forecast vs gold | Root cause |
|---|---|---|---|
| request_06 | yes | too strict: safe 561.77 vs 603.3; earliest matches (2026-01-15) | Too much variable spend projected before the low point on Jan 14. Stopping event_476 saves 19, which is less than our 58.63 shortfall but more than gold's 17.10. |
| request_11 | yes | too strict: 10.67M vs 12.51M; earliest matches | The gold target event_989 sits inside variable dining spend. Under `max3` its modelled cut was 0; it is still being checked under `mean90`. |
| request_21 | **no** | too generous: plan safe today, gold safe 1543.35 | A debit of at least 31.05 before 2026-04-14 is missing, so no change is ever needed. |

## Other error patterns (input to calibration; evidence isn't applied yet)

- **Safe amount 0 where gold is positive** (03, 07, 08, 10, 14, 15): projected outflows are too strict, or an income is missing. Several of these users have messages that the evidence agent will process.
- **Too generous** (05: 15488 vs 737; 20, 23, 24): probably obligations that only appear in messages or images.
- **The gold amounts look rounded** (873000, 8401800, 12700, 5400, 13420, 1425000): not acted on. A rounding rule would need to fix at least 2 samples before it is adopted.
