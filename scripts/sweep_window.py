"""Sweep the window length of the window models and the length of the calibration window (A12, main
configuration: A11+A10 training, no AIT).

* Window length: WinAE and LSTM-AE with windows of 1, 2, 3, 4 and 5 minutes (samples every 4 s, so
  15 ... 75 samples; 2 minutes = 30 samples is the published setting).
* Calibration window: the threshold is the 99.5 % quantile of the scores on the last 20, 40, 60 or 80
  minutes before 10:30 (60 minutes, 09:30-10:30, is the published setting). Every model is trained once per
  seed and only the threshold changes, so this part is cheap. The point models (IForest, GMM, AE) are
  included at their published settings.

The rule layer is the published one (calibrated on 09:30-10:30) so that only the model changes.
A longer calibration window leaves the evaluation (from 10:30) unchanged.

    python scripts/sweep_window.py [seeds, default 0,1,2] [--no-lstm]

LSTM-AE is the slowest model; --no-lstm skips it. Writes outputs/window_sweep/{detail.csv, summary.csv,
summary.md}. Runtime on 4 cores: roughly 1-2 h with three seeds and LSTM-AE.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from swatad import config as C  # noqa: E402
from swatad.evaluate import full_report, score_ratio, smooth  # noqa: E402
from swatad.features import FeatureSpace  # noqa: E402
from swatad.models import MODELS  # noqa: E402
from swatad.pipeline import make_setup, valid_mask  # noqa: E402
from swatad.rules import RuleMonitor  # noqa: E402

args = sys.argv[1:]
no_lstm = "--no-lstm" in args
args = [a for a in args if a != "--no-lstm"]
SEEDS = [int(x) for x in args[0].split(",")] if args else [0, 1, 2]
EVERY = 4
WIN_MIN = (1, 2, 3, 4, 5)
CALIB_MIN = (20, 40, 60, 80)
Q = 0.995

OUT = C.OUT_DIR / "window_sweep"
OUT.mkdir(parents=True, exist_ok=True)
S = make_setup("a12", "A11+A10")
v = valid_mask(S.train)
fs = FeatureSpace(drop_ait=True).fit(S.train[v])
rules = RuleMonitor().fit(S.train[v]).calibrate(S.calib_df[S.calib_mask])
rule_alarm, _ = rules.alarm(S.test)
Ztr, Zte = fs.transform(S.train), fs.transform(S.test)
y = S.test["_label"].values.astype(int)
em = S.eval_mask
idx = S.test.index[em]
clean = idx < S.events.start.min()
tt = S.test.index
end = tt.normalize()[0] + pd.Timedelta(C.A12_EVAL_FROM)
calib_masks = {m: (tt >= end - pd.Timedelta(minutes=m)) & (tt < end) for m in CALIB_MIN}

configs = [("IForest", {}, None), ("GMM", {}, None), ("AE", {}, None)]
for m in WIN_MIN:
    configs.append(("WinAE", {"win": m * 60 // EVERY, "every": EVERY}, m))
    if not no_lstm:
        configs.append(("LSTM-AE", {"win": m * 60 // EVERY, "every": EVERY}, m))

rows = []
for name, kw, win_min in configs:
    for seed in SEEDS:
        if win_min not in (None, 2) and name == "LSTM-AE" and seed != SEEDS[0]:
            continue                         # LSTM-AE: other window lengths only with the first seed
        t0 = time.time()
        det = MODELS[name](**kw, seed=C.SEED + seed).fit(Ztr, v)
        s = smooth(det.score(Zte)[0], 10 if name in ("IForest", "GMM", "AE") else 5)
        dt = time.time() - t0
        for cm, mask in calib_masks.items():
            if win_min not in (None, 2) and cm != 60:
                continue                     # calibration sweep only at the published window
            thr = float(np.quantile(s[mask], Q))
            for variant, sc, th in (("model", s, thr),
                                    ("model+rules", np.maximum(score_ratio(s, thr), 2.0 * rule_alarm), 1.0)):
                r = full_report(sc[em], y[em], th, idx, S.events)
                r["fpr_clean"] = float((sc[em][clean] > th).mean())
                rows.append({"model": name, "window_min": win_min, "calib_min": cm, "seed": seed,
                             "variant": variant, "train_s": round(dt, 1), **r})
        last = [r for r in rows if r["model"] == name and r["seed"] == seed and r["variant"] == "model"][-1]
        print(f"{name} win={win_min} seed={seed}: AUC {last['auc_roc']:.3f}  "
              f"event recall {last['event_recall']:.2f}  FA {last['false_alarm_events']}  {dt:.0f}s", flush=True)
        pd.DataFrame(rows).to_csv(OUT / "detail.csv", index=False)

res = pd.DataFrame(rows)
res["window_min"] = res["window_min"].fillna(0).astype(int)        # 0 = point model
agg = res.groupby(["model", "window_min", "calib_min", "variant"]).agg(
    n_seeds=("seed", "nunique"), auc_roc=("auc_roc", "mean"), auc_roc_sd=("auc_roc", "std"),
    event_recall=("event_recall", "mean"), event_recall_sd=("event_recall", "std"),
    false_alarm_events=("false_alarm_events", "mean"), fpr_clean=("fpr_clean", "mean"),
    median_delay_s=("median_delay_s", "mean"), event_f1=("event_f1", "mean"), train_s=("train_s", "mean")).reset_index()
agg.to_csv(OUT / "summary.csv", index=False)
win = agg[(agg.calib_min == 60) & (agg.window_min > 0)]
cal = agg[agg.window_min.isin([0, 2])]
md = ["# Window length and calibration window (A12, A11+A10, noAIT)", "",
      f"Seeds {SEEDS}; LSTM-AE windows other than 2 min use the first seed only.", "",
      "## Window length (calibration 60 min)", "", win.round(3).to_markdown(index=False), "",
      "## Calibration window (published window lengths)", "", cal.round(3).to_markdown(index=False)]
(OUT / "summary.md").write_text("\n".join(md) + "\n")
print("\n".join(md))
