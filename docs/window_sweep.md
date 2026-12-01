# Window length and calibration window

Open item 4 of RESULTS section 6. `scripts/sweep_window.py 0,1,2` on the main configuration (A11 + A10 training, noAIT, A12 test,
published rules), run on 2026-11-30 (8 CPU cores, about 5 hours). Results: `outputs/window_sweep/summary.csv`. Means over 3 seeds;
LSTM-AE windows other than 2 minutes were run with one seed only. The `train_s` column of the 4- and 5-minute LSTM-AE runs is not a
real training time (the computer slept during them).

## Window length (window models, calibration window 60 min)

| model | window | AUC | attacks (event recall) | false-alarm events | event F1 | median delay |
|---|---|---|---|---|---|---|
| WinAE | 1 min | 0.903 | 0.91 | 1.7 | **0.88** | 45 s |
| WinAE | **2 min (published)** | 0.901 | 0.91 | 2.0 | 0.87 | 46 s |
| WinAE | 3 min | 0.883 | 0.91 | 2.0 | 0.87 | 60 s |
| WinAE | 4 min | 0.880 | 0.85 | 4.0 | 0.79 | 53 s |
| WinAE | 5 min | 0.863 | 0.76 | 3.0 | 0.74 | 54 s |
| LSTM-AE (1 seed) | 1 min | 0.872 | 0.82 | 1 | 0.86 | 49 s |
| LSTM-AE | **2 min (published)** | 0.867 | 0.82 | 4.7 | 0.75 | 188 s |
| LSTM-AE (1 seed) | 3 min | 0.860 | 0.73 | 6 | 0.67 | 157 s |
| LSTM-AE (1 seed) | 4 / 5 min | 0.851 / 0.841 | 0.82 | 3 | 0.78 | 285 s |

- **Windows of 1-3 minutes are equivalent for the window AE** (same 10 of 11 attacks, 1.7-2 false alarms, F1 0.87-0.88; the
  differences are within one seed's noise). Longer windows are worse: they dilute a short attack (the attack occupies a smaller part of
  the window) and lose attacks (0.85 at 4 min, 0.76 at 5 min).
- The AUC falls steadily with the window length for both models (0.90 -> 0.86 for WinAE).
- LSTM-AE looks better with 1 minute (F1 0.86 vs 0.75), but that is a single seed against three.
- **The 2-minute window is kept**: it is in the flat optimum, and changing it would mean regenerating every published number for a
  difference smaller than the seed noise.

## Calibration window (threshold = 99.5 % quantile of the last N minutes before 10:30)

| model | 20 min | 40 min | **60 min (published)** | 80 min |
|---|---|---|---|---|
| WinAE: attacks / false alarms | 0.79 / 17.7 | 0.91 / 2.0 | 0.91 / 2.0 | 0.36 / 0 |
| LSTM-AE | 0.79 / 9.3 | 0.85 / 4.3 | 0.82 / 4.7 | 0.39 / 0 |
| GMM | 0.52 / 18.7 | 0.64 / 6.7 | 0.64 / 6.7 | 0.58 / 3 |
| AE | 0.70 / 13.3 | 0.70 / 7.7 | 0.70 / 10.3 | 0.52 / 1 |
| IForest | 0.45 / 9 | 0.48 / 7 | 0.52 / 7.3 | 0.52 / 8 |

(model alone; "model+rules" is in the CSV.)

- **20 minutes is too short**: the 99.5 % quantile of 1,200 seconds is set by a handful of samples, the threshold is too low and the false
  alarms rise for every model (WinAE 17.7 instead of 2, GMM 18.7 instead of 6.7).
- **40 and 60 minutes give the same result** for every model, so the threshold is not sensitive in that range.
- **80 minutes reaches back to 09:10, into the morning start-up** that the project otherwise skips (`A12_SKIP_UNTIL`). The start-up
  transient raises the threshold so much that the window models detect only 4 of 11 attacks on their own. With the rules the recall stays
  at 0.91 and the F1 looks best (0.95, no false alarm), but only because the rules do the detecting and the models are almost silent; this is
  not a better model threshold.
- **60 minutes (09:30-10:30) is kept.** The calibration hour should be normal, steady operation, long enough for a stable quantile (at least
  about 40 minutes at 1 Hz) and should not contain a start-up.
