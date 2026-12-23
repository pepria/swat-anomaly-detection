# Independent check of the rule extensions on SWaT 2015

The optional rules `stuck_s=60` (frozen sensor) and `jump_w_s=300, jump_slack=2.0` (level jump on the analysers) were chosen on A12
(`docs/rule_extensions_evaluation.md`), where the level-jump rule is judged on a single attack (#11) and "all 11 attacks detected" is a result selected on the
test day. Here they are applied to SWaT 2015 **unchanged**: no parameter was touched after the first run. Script: `scripts/eval_jump_2015.py`,
outputs in `outputs/jump_2015/`.

Setup: the 2015 normal data (first 6.5 days) is the training set, its last 12 hours calibrate the rules (as in the main experiments), the 4-day attack file is
the test. Rules only (no model), event level: an attack counts as detected if an alarm starts in [start, end + 5 min]. The 36 attacks of the iTrust list are
used; six of them target an analyser (#6 AIT202, #19 and #20 AIT504, #22 AIT502 with P501 and UV401, #38 AIT402 and AIT502, #39 AIT502 with FIT401).

| Rules | Attacks detected (of 36) | Analyser attacks detected (of 6) | False-alarm events in 4 days |
|---|---|---|---|
| published rules | 17 | 1 | 104 |
| + level jump (300 s, slack 2.0) | 21 | 4 | 147 |
| + frozen sensor (60 s) + level jump | 22 | 4 | 150 |

## What this shows

1. **The level-jump rule transfers.** Without any tuning on 2015 it raises the analyser attacks from 1 to 4 of 6 (#6, #19, #20, #38), and it fires inside the window of
   all six. #22 and #39 are not counted as detected only because an alarm that had started shortly before the attack (24 s and 40 s) was still running, so no
   alarm *starts* inside the window. On A12 it found its one attack (#11),
   so the A12 result was not a coincidence of one attack.
2. **It is not free on 2015.** The jump rule alone raises 56 false-alarm events (13,762 flagged rows) in the 4 days, 43 more false-alarm events than the published
   rules overall, almost all from **AIT201** (6,131 rows outside the attacks; then AIT502 597, AIT402 330, AIT504 200, AIT501 77, AIT202 22). On the 6.5 hours of A12 it had none. Why AIT201
   (the conductivity after the NaCl dosing): in the training week it is almost flat (252-273, the largest natural step in 5 minutes is 2.4, so the limit is 4.8), whereas in the
   attack file its level is different and moves much more (median 194 against 266, range 168-268, steps up to 39). It is a shift of the analyser between the two weeks, not an attack:
   65 jump segments (median 95 s) on 5 days, mostly 31 Dec - 2 Jan, and 26 of them (40 %) follow a change of a dosing pump status in the preceding 5 minutes (19 % for random times),
   so the dosing explains part of it, not all. "No false alarm" on A12 is therefore specific to that recording and should not be quoted as a general property.
3. **The frozen-sensor rule adds one attack and 3 false-alarm events** on 2015 (22 against 21 attacks; 150 against 147 events).
4. The conclusions "all 11 A12 attacks detected with the window AE or the GMM" and "no false alarm" are results of A12 only; the check on 2015 supports the
   detection gain of the level-jump rule and contradicts the "free" part.

## Limits

Rules only, one run, no seeds involved (the rules are deterministic). Attack #22 and #39 show that event-level scoring misses an attack whose window already has an
alarm of another tag. An analyser limit per tag (for example from a quantile, not the maximum) or a ratio to the tag's own noise level could reduce the AIT201 false alarms;
that was not tried so that the check stays an independent one.
