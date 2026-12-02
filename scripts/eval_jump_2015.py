"""Independent check of the level-jump and stuck rules on SWaT 2015, without tuning anything.

The rule extensions (`RuleMonitor(stuck_s=60, jump_w_s=300, jump_slack=2.0)`) were chosen on A12 (docs/rule_extensions_evaluation.md),
where the level-jump rule has one attack to be judged on (#11) and the "all 11 attacks" result is selected on the test day.
SWaT 2015 is a different plant state, a different year and has several attacks on the analysers (AIT202, AIT402, AIT502, AIT504), so
the settings are applied here **as they are**: the 2015 normal data is the training set, its last 12 hours calibrate the rules
(the setup of the main experiments), and the 4-day attack file is the test.

    python scripts/eval_jump_2015.py <List_of_attacks_Final.xlsx>

Rules only (no model), event level: an attack counts as detected if an alarm starts in [start, end + 5 min]. Writes
outputs/jump_2015/{per_attack.csv,summary.csv,rows_by_tag.csv}.
"""
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import openpyxl  # noqa: E402
import pandas as pd  # noqa: E402

from swatad import config as C  # noqa: E402
from swatad.evaluate import alarm_segments  # noqa: E402
from swatad.pipeline import make_setup, valid_mask  # noqa: E402
from swatad.rules import RuleMonitor  # noqa: E402

TOL = pd.Timedelta(seconds=C.EVENT_TOLERANCE_S)
TAG = re.compile(r"\b(DPIT|DIT|LIT|FIT|AIT|PIT|MV|UV|P)\s*[-‐‑]?\s*(\d{3})\b", re.I)

# --- attack list ------------------------------------------------------------------------------
rows = list(openpyxl.load_workbook(sys.argv[1], read_only=True, data_only=True).active.iter_rows(values_only=True))[1:]
attacks = {}
for r in rows:
    if r[0] and str(r[0]).strip().isdigit() and r[4]:
        t0 = datetime.fromisoformat(str(r[1]))
        if t0 < datetime(2015, 12, 27):                      # attacks 37-41 are dated 2015-01-02 in the list (typo for 2016)
            t0 = t0.replace(year=2016)
        h, m, s = (int(x) for x in str(r[2]).split(":"))
        t1 = t0.replace(hour=h, minute=m, second=s)
        if t1 < t0:
            t1 += timedelta(days=1)
        tags = [("DPIT" if p.upper() == "DIT" else p.upper()) + n for p, n in TAG.findall(str(r[3]))]
        attacks[str(r[0]).strip()] = (pd.Timestamp(t0), pd.Timestamp(t1), sorted(set(tags)), str(r[5])[:60])

S = make_setup("s2015")
v = valid_mask(S.train)
train, test = S.train[v], S.test
VARIANTS = {"published rules": {},
            "+ level jump (300 s, 2.0)": {"jump_w_s": 300, "jump_slack": 2.0},
            "+ stuck (60 s) + level jump": {"stuck_s": 60, "jump_w_s": 300, "jump_slack": 2.0}}

(Path(C.OUT_DIR) / "jump_2015").mkdir(parents=True, exist_ok=True)
per_attack, summary = [], []
for name, kw in VARIANTS.items():
    rm = RuleMonitor(**kw).fit(train).calibrate(S.calib_df[S.calib_mask])
    alarm, hits = rm.alarm(test)
    segs = alarm_segments(alarm, test.index)
    in_attack = np.zeros(len(segs), bool)
    for i, sg in enumerate(segs.itertuples()):
        in_attack[i] = any(a0 <= sg.end and a1 + TOL >= sg.start for a0, a1, _, _ in attacks.values())
    det = {}
    for aid, (a0, a1, tags, _) in attacks.items():
        on = segs[(segs.start >= a0) & (segs.start <= a1 + TOL)]
        det[aid] = len(on) > 0
    ait = [aid for aid, (_, _, tags, _) in attacks.items() if any(t.startswith("AIT") for t in tags)]
    jump_cols = list(rm._jump_limits())
    jump_alarm = np.zeros(len(test), bool)
    if jump_cols:                                         # raw jump hits of the monitored analysers
        jump_alarm = hits[jump_cols].values.any(1)
    jsegs = alarm_segments(jump_alarm, test.index) if jump_alarm.any() else segs.iloc[0:0]
    jfa = int(sum(not any(a0 <= sg.end and a1 + TOL >= sg.start for a0, a1, _, _ in attacks.values())
                  for sg in jsegs.itertuples()))
    if jump_cols and name == "+ level jump (300 s, 2.0)":            # which analysers raise the jump alarms outside the attacks
        outside = np.ones(len(test), bool)
        for a0, a1, _, _ in attacks.values():
            outside &= ~((test.index >= a0) & (test.index <= a1 + TOL))
        by_tag = pd.Series({c: int((hits[c].values & outside).sum()) for c in jump_cols}).sort_values(ascending=False)
        by_tag.rename("jump hit rows outside the attacks").to_csv(Path(C.OUT_DIR) / "jump_2015" / "rows_by_tag.csv")
        print("jump hit rows outside the attacks, by analyser:", by_tag.to_dict())
    summary.append({"rules": name, "attacks detected": f"{sum(det.values())} / {len(det)}",
                    "analyser attacks detected": f"{sum(det[a] for a in ait)} / {len(ait)}",
                    "false-alarm events (4 days)": int((~in_attack).sum()), "alarm events": len(segs),
                    "analysers monitored by the jump rule": len(jump_cols),
                    "jump-rule false-alarm events": jfa, "jump hit rows": int(jump_alarm.sum()),
                    "disabled at calibration": ",".join(rm.disabled) or "-"})
    for aid in attacks:
        a0, a1, tags, text = attacks[aid]
        per_attack.append({"rules": name, "attack": aid, "targets": ",".join(tags), "action": text, "detected": det[aid],
                           "by_jump_rule": bool(jump_cols) and bool(
                               jump_alarm[(test.index >= a0) & (test.index <= a1 + TOL)].any())})

out = C.OUT_DIR / "jump_2015"
out.mkdir(exist_ok=True)
pa, sm = pd.DataFrame(per_attack), pd.DataFrame(summary)
pa.to_csv(out / "per_attack.csv", index=False)
sm.to_csv(out / "summary.csv", index=False)
print(sm.to_string(index=False))
print("\nattacks on the analysers (detected by the jump rule alone = 'by_jump_rule'):")
ait_rows = pa[pa.targets.str.contains("AIT")]
print(ait_rows[ait_rows.rules != "published rules"].pivot(index=["attack", "targets"], columns="rules",
                                                         values=["detected", "by_jump_rule"]).to_string())
