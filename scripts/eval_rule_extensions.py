"""Tune the two optional rules on real data (rules only, no model training, a few minutes):

1. ``stuck`` (frozen sensor): the limit is ``stuck_slack`` x a quantile of the flat-run lengths in training
   (``stuck_quantile``, 1.0 = the longest run, the published setting). For each setting we report
   * how many sensors are monitored after calibration,
   * frozen-sensor injections on the clean part of A12 (10:35-13:15): every monitored or unmonitored
     continuous sensor is frozen at its current value for 120 / 300 / 600 s at 3 random times; detected =
     the stuck rule fires on that tag before the end of the injection + 120 s,
   * the rule-only result on the real A12 attacks and the false-alarm events (a new false alarm is the price).
2. ``level_jump`` (water-quality analysers, AIT*): the value minus its median over the previous
   ``jump_w_s`` seconds must stay below ``jump_slack`` x the largest such difference in training. Reported:
   AIT tags monitored after calibration, whether A12 attack #11 (AIT402 spoof, 70 s) is detected and by which
   tag, AIT rule hits outside the attacks, and step injections of 2 / 5 / 10 % of the tag median for 70 s.

Both rules are calibrated like the other rules (a tag that fires on the normal calibration hour is disabled).
If the main run's scores exist (outputs/runs/a12_A11-A10_noAIT/scores.parquet, written by run_experiments.py),
the best settings are also combined with each model ("model+rules", first seed).

    python scripts/eval_rule_extensions.py

Writes outputs/rule_extensions/{stuck_sweep.csv, jump_sweep.csv, combined.csv, summary.md}.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from swatad import config as C  # noqa: E402
from swatad.evaluate import alarm_segments, full_report, score_ratio  # noqa: E402
from swatad.features import is_discrete  # noqa: E402
from swatad.pipeline import make_setup, valid_mask  # noqa: E402
from swatad.rules import RuleMonitor  # noqa: E402

OUT = C.OUT_DIR / "rule_extensions"
OUT.mkdir(parents=True, exist_ok=True)
TOL = pd.Timedelta(seconds=120)
REGION = ("10:35:00", "13:15:00")

S = make_setup("a12", "A11+A10")
train = S.train[valid_mask(S.train)]
test = S.test
calib = S.calib_df[S.calib_mask]
em = S.eval_mask
idx = test.index[em]
y = test["_label"].values.astype(int)
clean_end = S.events.start.min()
hh = test.index.strftime("%H:%M:%S")
region = np.flatnonzero((hh >= REGION[0]) & (hh < REGION[1]))


def fitted(**kw):
    return RuleMonitor(**kw).fit(train).calibrate(calib)


def rule_report(rm):
    alarm, hits = rm.alarm(test)
    r = full_report(alarm[em].astype(float), y[em], 0.5, idx, S.events)
    segs = alarm_segments(alarm[em], idx)
    r["false_alarm_events_clean"] = int(((segs.end < clean_end)).sum())
    return r, alarm, hits


base_r, base_alarm, base_hits = rule_report(fitted())
print(f"baseline rules: recall {base_r['event_recall']:.2f} ({base_r['detected_ids']}), "
      f"false alarm events {base_r['false_alarm_events']}")
summary = {"baseline_rules": {k: base_r[k] for k in ("event_recall", "detected_ids", "false_alarm_events",
                                                        "false_alarm_events_clean")}}

# ----------------------------------------------------------------------------- 1. stuck rule
continuous = [c for c in train.columns if not c.startswith("_") and not is_discrete(c)
              and not c.split(".")[0].startswith("AIT")]
rng = np.random.default_rng(0)
injections = []
for c in continuous:
    for dur in (120, 300, 600):
        for _ in range(3):
            i0 = int(rng.integers(region[0], region[-1] - dur))
            injections.append((c, dur, i0))

rows = []
for stuck_s in (60, 120):
    for q in (1.0, 0.999, 0.99, 0.95):
        for slack in (1.2,):
            rm = fitted(stuck_s=stuck_s, stuck_quantile=q, stuck_slack=slack)
            r, alarm, hits = rule_report(rm)
            det = {}
            for c, dur, i0 in injections:
                if c not in rm.stuck_limit:
                    det.setdefault(dur, []).append(False)
                    continue
                df = test.iloc[region[0] - 3600:region[-1] + 600][[c, "_gap"]].copy()
                j0 = i0 - (region[0] - 3600)
                df.iloc[j0:j0 + dur, 0] = df.iloc[j0, 0]
                h = rm._stuck(df[c].values, rm.stuck_limit[c], df["_gap"].values)
                det.setdefault(dur, []).append(bool(h[j0:j0 + dur + int(TOL.total_seconds())].any()))
            row = {"stuck_s": stuck_s, "stuck_quantile": q, "stuck_slack": slack,
                   "sensors_monitored": len(rm.stuck_limit), "sensors_total": len(continuous),
                   "median_limit_s": float(np.median(list(rm.stuck_limit.values()))) if rm.stuck_limit else np.nan,
                   "disabled_after_calibration": len(rm.disabled) - len(fitted().disabled),
                   **{f"recall_{d}s": float(np.mean(v)) for d, v in det.items()},
                   "recall_all": float(np.mean(sum(det.values(), []))),
                   "a12_event_recall": r["event_recall"], "a12_detected_ids": r["detected_ids"],
                   "a12_false_alarm_events": r["false_alarm_events"],
                   "a12_false_alarm_events_clean": r["false_alarm_events_clean"],
                   "a12_stuck_hit_tags": ",".join(sorted(
                       c for c in rm.stuck_limit if c in hits
                       and (hits[c].values & ~(base_hits[c].values if c in base_hits else False)).any()))}
            rows.append(row)
            print(f"stuck_s={stuck_s} q={q}: monitored {row['sensors_monitored']}/{len(continuous)}, "
                  f"injection recall {row['recall_all']:.2f}, A12 FA events {row['a12_false_alarm_events']}")
stuck = pd.DataFrame(rows)
stuck.to_csv(OUT / "stuck_sweep.csv", index=False)

# ----------------------------------------------------------------------------- 2. level-jump rule (AIT)
ait = [c for c in train.columns if c.split(".")[0].startswith("AIT") and not is_discrete(c)]
a11 = S.events[S.events.event_id.astype(str) == "11"].iloc[0]
attack_any = np.zeros(len(test), bool)
for _, ev in S.events.iterrows():
    attack_any |= (test.index >= ev.start) & (test.index <= ev.end + pd.Timedelta(seconds=C.EVENT_TOLERANCE_S))
rows = []
for w in (300, 600, 1800):
    for slack in (1.2, 1.5, 2.0):
        rm = fitted(jump_w_s=w, jump_slack=slack)
        r, alarm, hits = rule_report(rm)
        jt = [c for c in rm.jump_limit if c in hits]
        win11 = (test.index >= a11.start) & (test.index <= a11.end + pd.Timedelta(seconds=C.EVENT_TOLERANCE_S))
        tags11 = [c for c in jt if hits[c].values[win11].any()]
        first11 = min((test.index[win11][np.argmax(hits[c].values[win11])] for c in tags11), default=None)
        outside = sum(len(alarm_segments((hits[c].values & ~attack_any)[em], idx)) for c in jt)
        # step injections on the clean part (70 s, like #11)
        det = {}
        for c in jt:
            v0 = test[c].values
            for pct in (2, 5, 10):
                for _ in range(3):
                    i0 = int(rng.integers(region[0], region[-1] - 70))
                    df = test.iloc[region[0] - 2 * w:region[-1] + 300][[c, "_gap"]].copy()
                    j0 = i0 - (region[0] - 2 * w)
                    df.iloc[j0:j0 + 70, 0] = df.iloc[j0:j0 + 70, 0] + pct / 100 * abs(float(np.median(v0)))
                    h = np.nan_to_num(np.abs(rm._jump(df, c)), nan=0) > rm.jump_limit[c]
                    det.setdefault(pct, []).append(bool(h[j0:j0 + 70].any()))
        row = {"jump_w_s": w, "jump_slack": slack, "ait_monitored": len(jt), "ait_total": len(ait),
               "ait_disabled_after_calibration": sorted(set(ait) - set(jt)).__len__(),
               "attack11_detected": "11" in r["detected_ids"].split(","),
               "attack11_tags": ",".join(tags11),
               "attack11_delay_s": (first11 - a11.start).total_seconds() if first11 is not None else np.nan,
               "ait_alarm_events_outside_attacks": int(outside),
               **{f"step_recall_{p}pct": float(np.mean(v)) if v else np.nan for p, v in det.items()},
               "a12_event_recall": r["event_recall"], "a12_detected_ids": r["detected_ids"],
               "a12_false_alarm_events": r["false_alarm_events"],
               "a12_false_alarm_events_clean": r["false_alarm_events_clean"]}
        rows.append(row)
        print(f"jump w={w} slack={slack}: AIT monitored {len(jt)}/{len(ait)}, #11 "
              f"{'yes' if row['attack11_detected'] else 'no'} ({row['attack11_tags']}), "
              f"AIT alarms outside attacks {outside}, A12 FA events {row['a12_false_alarm_events']}")
jump = pd.DataFrame(rows)
jump.to_csv(OUT / "jump_sweep.csv", index=False)

# ----------------------------------------------------------------------------- 3. choice + combination with the models
# stuck: the highest injection recall that adds no false-alarm event on A12; jump: detects #11 with
# no AIT alarm outside the attacks, then the highest step recall
ok = stuck[stuck.a12_false_alarm_events <= base_r["false_alarm_events"]]
best_stuck = (ok if len(ok) else stuck).sort_values(["recall_all", "stuck_s"], ascending=[False, False]).iloc[0]
okj = jump[(jump.ait_alarm_events_outside_attacks == 0) & jump.attack11_detected]
best_jump = (okj if len(okj) else jump).sort_values(["step_recall_5pct", "jump_slack"], ascending=[False, False]).iloc[0]
best_kw = {"stuck_s": int(best_stuck.stuck_s), "stuck_quantile": float(best_stuck.stuck_quantile),
           "jump_w_s": int(best_jump.jump_w_s), "jump_slack": float(best_jump.jump_slack)}
summary["chosen"] = best_kw
summary["chosen_stuck_ok_without_new_false_alarm"] = bool(len(ok))
summary["chosen_jump_ok"] = bool(len(okj))
r_best, alarm_best, _ = rule_report(fitted(**best_kw))
summary["rules_with_both"] = {k: r_best[k] for k in ("event_recall", "detected_ids", "false_alarm_events",
                                                     "false_alarm_events_clean")}

comb = []
run_dir = C.OUT_DIR / "runs" / "a12_A11-A10_noAIT"
if (run_dir / "scores.parquet").exists():
    sc = pd.read_parquet(run_dir / "scores.parquet").reindex(test.index)
    meta = json.loads((run_dir / "meta.json").read_text())
    for name, th in meta["thresholds"].items():
        if name not in sc:
            continue
        s = sc[name].values
        for label, alarm in (("rules (published)", base_alarm), ("rules + stuck + level_jump", alarm_best)):
            v = np.maximum(score_ratio(s, th["calib"]), 2.0 * alarm)
            r = full_report(v[em], y[em], 1.0, idx, S.events)
            comb.append({"model": name, "rules": label, "event_recall": r["event_recall"],
                         "detected_ids": r["detected_ids"], "false_alarm_events": r["false_alarm_events"],
                         "event_f1": r["event_f1"]})
    pd.DataFrame(comb).to_csv(OUT / "combined.csv", index=False)
else:
    print(f"(no {run_dir / 'scores.parquet'}: run scripts/run_experiments.py for the model+rules combination)")

(OUT / "summary.json").write_text(json.dumps(summary, indent=1, default=str))
md = ["# Rule extensions on A12 (rules only)", "",
      f"Baseline rules: event recall {base_r['event_recall']:.2f} ({base_r['detected_ids']}), "
      f"{base_r['false_alarm_events']} false-alarm events.", "", "## Frozen-sensor rule", "",
      stuck.round(3).to_markdown(index=False), "", "## Level-jump rule for the analysers", "",
      jump.round(3).to_markdown(index=False), "", f"Chosen: `{best_kw}`", "",
      f"Rules with both: event recall {r_best['event_recall']:.2f} ({r_best['detected_ids']}), "
      f"{r_best['false_alarm_events']} false-alarm events."]
if comb:
    md += ["", "## Combined with the models (first seed of the main run)", "",
           pd.DataFrame(comb).round(3).to_markdown(index=False)]
(OUT / "summary.md").write_text("\n".join(md) + "\n")
print("\n".join(md[-6:]))
