# Rule extensions: frozen-sensor limit and analyser level jumps

Two open items of RESULTS section 6 are about the rule layer: the frozen-sensor (`stuck`) rule caught only 1 of 6 frozen
injections, and A12 attack #11 (AIT402 high-value spoof, 70 s) was missed by every configuration because the water-quality
analysers (AIT*) drift from week to week and are excluded from the models and from the range rule. Both were tuned on the real
A12 recording with `scripts/eval_rule_extensions.py` (rules only, about 2 minutes on 8 cores). The outputs are in
`outputs/rule_extensions/`.

Both rules are optional and off by default, so the published numbers do not change unless they are switched on:
`RuleMonitor(stuck_s=60, jump_w_s=300, jump_slack=2.0)`.

**Caveat.** The settings below were chosen on A12, the same recording they are evaluated on (the same selection-on-the-test-day
issue as the rest of the A12 configuration, RESULTS section 5). The level-jump rule has one real attack to be judged on.

## 1. Level-jump rule for the analysers (finds #11)

The value of each AIT tag is compared with its own median over the previous `jump_w_s` seconds (a moving baseline, i.e.
detrending). The limit is `jump_slack` times the largest difference seen in the training data (A11 + A10; the baseline restarts
at every break in time, so the step between the two recordings is not counted). A slow drift moves the baseline with it, a sudden
spoofed step does not. Rows of a communication gap are left out of the baseline and never reported. Like the other rules, a tag that
fires on the normal calibration hour is disabled.

| baseline window | slack | AIT tags monitored | #11 detected | delay | AIT alarms outside attacks | 5 % step recall | 10 % step recall |
|---|---|---|---|---|---|---|---|
| 300 s | 1.2 | 12 / 12 | yes (AIT402) | 6 s | 0 | 0.17 | 0.25 |
| 300 s | 2.0 | 12 / 12 | yes (AIT402) | 6 s | 0 | 0.17 | 0.17 |
| 600 s | 1.2 - 2.0 | 12 / 12 | yes (AIT402) | 6 s | 0 | 0 - 0.17 | 0.17 - 0.22 |
| 1800 s | 1.2 | 12 / 12 | yes (AIT402) | 6 s | 0 | 0.08 | 0.22 |
| 1800 s | 1.5 - 2.0 | 12 / 12 | no | - | 0 | 0 - 0.03 | 0.08 - 0.17 |

(Full table: `outputs/rule_extensions/jump_sweep.csv`. Step injections: 70 s steps of 2, 5 or 10 % of the tag median at three random
times on the clean part of A12, 10:35-13:15; the 2 % steps are never detected.)

- **#11 is detected 6 s after it starts, by the attacked tag, with no false alarm on A12** (on SWaT 2015 the same settings add 56 false-alarm events, see [rule_extensions_2015_validation.md](rule_extensions_2015_validation.md)) in every setting except the longest baseline with a
  high slack. No AIT tag is disabled by the calibration hour, and no AIT alarm is raised anywhere outside the attacks.
- **The rule is not sensitive.** The limit is set by the largest natural step in about 120 hours of training, so a step of 5-10 % of the
  value is usually missed. #11 is found because it is a large spoof. Chosen: 300 s, slack 2.0 (the most conservative setting that
  still finds #11).

## 2. Frozen-sensor limit

The limit was `stuck_slack` (1.2) times the longest flat run of the tag in training. It can now come from a quantile of the flat-run
lengths instead (`stuck_quantile`). For every continuous non-AIT sensor (19), the sensor was frozen at its current value for 120,
300 or 600 s at three random times on the clean part of A12 (171 injections); detected = the stuck rule fires on that tag.

| `stuck_s` | quantile | sensors monitored | injection recall (120 / 300 / 600 s) | all | A12 rules: attacks | A12 false-alarm events |
|---|---|---|---|---|---|---|
| 60 | 1.0 (longest run) | 15 / 19 | 0.16 / 0.37 / 0.42 | **0.32** | 10 / 11 | **0** |
| 60 | 0.999 | 15 / 19 | 0.47 / 0.51 / 0.61 | 0.53 | 10 / 11 | 5 |
| 60 | 0.99 | 11 / 19 | 0.47 / 0.56 / 0.54 | 0.53 | 9 / 11 | 18 |
| 60 | 0.95 | 9 / 19 | 0.47 / 0.47 / 0.47 | 0.47 | 11 / 11 | 32 |
| 120 | 1.0 (longest run) | 15 / 19 | 0.04 / 0.37 / 0.42 | 0.28 | 10 / 11 | 0 |
| 120 | 0.999 | 16 / 19 | 0.26 / 0.56 / 0.67 | 0.50 | 10 / 11 | 3 |
| 120 | 0.99 | 14 / 19 | 0.33 / 0.72 / 0.70 | 0.59 | 9 / 11 | 14 |
| 120 | 0.95 | 13 / 19 | 0.33 / 0.68 / 0.68 | 0.57 | 10 / 11 | 12 |

(Full table: `outputs/rule_extensions/stuck_sweep.csv`.)

- **Any limit below the longest training run adds false alarms on real data.** The new alarms come from the flow meters FIT401 and
  FIT501-504, from LIT301 and DPIT301: these tags have long, legitimate flat runs (for example a flow that stays at the same reading while
  a pump is off). Lower quantiles also make the calibration hour disable more tags (up to 9 of 19), which then cannot alarm at all, and one
  attack is lost at 0.99.
- **Kept: the longest run (quantile 1.0) with `stuck_s = 60`.** It adds no false alarm on A12 and catches 32 % of the frozen injections (16 % of the
  2-minute ones); 4 of the 19 sensors are flat for longer than an hour in training and cannot be monitored this way. A better frozen-sensor
  rule needs the process state (a flow meter is allowed to be flat when its pump is off), which is left open.

## 3. Combined with the models

First seed of the main configuration (A11 + A10, noAIT, run again on 2026-11-30), "model+rules" with the published rules and with both
extensions switched on (`outputs/rule_extensions/combined.csv`):

| model | published rules: attacks, false-alarm events, event F1 | + stuck + level jump |
|---|---|---|
| IForest | 9 / 11, 8, 0.68 | 10 / 11, 8, 0.72 |
| GMM | 10 / 11, 5, 0.75 | **11 / 11**, 5, 0.80 |
| AE | 9 / 11, 12, 0.62 | 10 / 11, 12, 0.66 |
| WinAE | 10 / 11, 3, 0.82 | **11 / 11**, 3, **0.87** |
| LSTM-AE | 9 / 11, 3, 0.79 | 10 / 11, 3, 0.84 |

Every model gains attack #11 and no model gets an extra false alarm. With the window AE or the GMM all 11 A12 attacks are detected. This is a result selected on the
test day (one attack to judge the level-jump rule on); the independent check on SWaT 2015 with unchanged settings is in
[rule_extensions_2015_validation.md](rule_extensions_2015_validation.md): the detection gain transfers (analyser attacks 1 -> 4 of 6), the absence of false alarms does not (56 extra events). IForest,
AE and LSTM-AE still miss attack #9 (DPIT301 spoof) with this seed.
