import numpy as np

from swatad.rules import RuleMonitor, flat_run_length
from tests.conftest import make_recording


def test_flat_run_length():
    assert flat_run_length(np.array([1, 1, 2, 2, 2, 1])).tolist() == [1, 2, 1, 2, 3, 1]
    assert flat_run_length(np.array([])).size == 0


def test_unseen_state_and_out_of_range(recording):
    rules = RuleMonitor().fit(recording)
    test = make_recording(seed=1)
    test.iloc[1000:1100, test.columns.get_loc("P102.Status")] = 2.0   # standby pump starts
    test.iloc[2000:2050, test.columns.get_loc("LIT101.Pv")] = 2000.0  # spoofed level
    h = rules.hits(test)
    assert h["P102.Status"].iloc[1000:1100].all() and not h["P102.Status"].iloc[:1000].any()
    assert h["LIT101.Pv"].iloc[2000:2050].all()
    assert "AIT201.Pv" not in h.columns                               # analysers excluded
    alarm, _ = rules.alarm(test)
    assert alarm[1000] and alarm[2000] and not alarm[:1000].any()
    d = rules.describe_hit("P102.Status", test["P102.Status"].values[1000:1100])
    assert d["rule"] == "unseen_state" and d["observed_values"] == [2.0]


def test_alarm_is_acknowledged_after_ack_s(recording):
    rules = RuleMonitor().fit(recording)
    test = make_recording(seed=1)
    test.iloc[100:3000, test.columns.get_loc("P102.Status")] = 2.0
    alarm, hits = rules.alarm(test, ack_s=600)
    assert hits["P102.Status"].iloc[100:3000].all()
    assert alarm[100:700].all() and not alarm[700:3000].any()


def test_calibration_disables_drifted_tags(recording):
    rules = RuleMonitor().fit(recording)
    calib = make_recording(seed=2)
    calib["FIT101.Pv"] += 10.0          # drifted flow meter at deployment time
    rules.calibrate(calib)
    assert "FIT101.Pv" in rules.disabled
    assert "FIT101.Pv" not in rules.hits(calib).columns


def test_stuck_rule_is_off_by_default_and_detects_frozen_sensor(recording):
    test = make_recording(seed=1)
    v = float(test["LIT101.Pv"].iloc[1500])
    test.iloc[1500:1800, test.columns.get_loc("LIT101.Pv")] = v        # plausible frozen value
    assert not RuleMonitor().fit(recording).hits(test)["LIT101.Pv"].any()

    rules = RuleMonitor(stuck_s=60).fit(recording)
    h = rules.hits(test)["LIT101.Pv"]
    assert h.iloc[1500 + 61:1800].all()
    assert not h.iloc[:1500].any() and not h.iloc[1800:].any()
    d = rules.describe_hit("LIT101.Pv", test["LIT101.Pv"].values[1561:1800])
    assert d["rule"] == "stuck" and d["frozen_value"] == round(v, 3)
    # the constant standby pump status is not a "stuck sensor"
    assert "P102.Status" not in rules.stuck_limit


def test_stored_run_state_loads_from_json_and_still_works():
    from pathlib import Path
    from swatad.persist import load_run_state
    fs, rules = load_run_state(Path(__file__).resolve().parents[1] / "outputs/runs/a12_A11-A10_noAIT")
    assert len(fs.cols) > 10 and len(fs.mean) == len(fs.cols)
    if hasattr(rules, "stuck_limit"):
        del rules.stuck_limit              # an older monitor without the stuck rule
    df = make_recording()
    df["LIT101.Pv"] = 2000.0
    assert rules.hits(df)["LIT101.Pv"].all()

def test_run_lengths_and_stuck_quantile(recording):
    from swatad.rules import run_lengths
    assert run_lengths(np.array([1, 1, 2, 2, 2, 1])).tolist() == [2, 3, 1]
    assert run_lengths(np.array([])).size == 0
    train = recording.copy()
    col = train.columns.get_loc("LIT101.Pv")
    for k in range(10):                       # many short flat runs of 20 s and one long one of 300 s
        train.iloc[100 + 300 * k:120 + 300 * k, col] = float(train.iloc[100 + 300 * k, col])
    train.iloc[3200:3500, col] = float(train.iloc[3200, col])
    assert RuleMonitor(stuck_s=30).fit(train).stuck_limit["LIT101.Pv"] == 360          # 1.2 x the longest run
    assert RuleMonitor(stuck_s=30, stuck_quantile=0.9).fit(train).stuck_limit["LIT101.Pv"] < 100
    # the state round-trips through JSON
    rm = RuleMonitor(stuck_s=30, stuck_quantile=0.9).fit(train)
    assert RuleMonitor.from_dict(rm.to_dict()).stuck_quantile == 0.9


def test_level_jump_rule_ignores_slow_drift_and_catches_a_step(recording):
    train = recording.copy()
    train["AIT201.Pv"] += np.linspace(0, 0.5, len(train)).astype("float32")      # slow analyser drift
    assert "AIT201.Pv" not in RuleMonitor().fit(train).hits(train).columns         # off by default
    rules = RuleMonitor(jump_w_s=300).fit(train)
    assert "AIT201.Pv" in rules.jump_limit
    test = make_recording(seed=1)
    test["AIT201.Pv"] += 3.0 + np.linspace(0, 0.5, len(test)).astype("float32")  # other level, same slow drift
    h = rules.hits(test)["AIT201.Pv"]
    assert not h.any()                                                             # drift alone: no alarm
    test.iloc[2000:2070, test.columns.get_loc("AIT201.Pv")] += 1.0                 # 70 s spoofed step
    h = rules.hits(test)["AIT201.Pv"]
    assert h.iloc[2000:2070].all() and not h.iloc[:2000].any() and not h.iloc[2100:].any()
    d = rules.describe_hit("AIT201.Pv", test["AIT201.Pv"].values[2000:2070])
    assert d["rule"] == "level_jump" and d["baseline_window_s"] == 300
    # a gap (forward-filled values) is never reported
    test2 = make_recording(seed=1)
    test2.iloc[1000:1300, test2.columns.get_loc("_gap")] = 1
    assert not rules.hits(test2)["AIT201.Pv"].iloc[1000:1300].any()
    rm2 = RuleMonitor.from_dict(rules.to_dict())
    assert rm2.jump_limit == rules.jump_limit and rm2.jump_w_s == 300


def test_level_jump_baseline_restarts_between_concatenated_recordings():
    import pandas as pd
    from swatad.rules import level_jump
    a = make_recording(n=1200, start="2026-02-19 10:00:00")
    b = make_recording(n=1200, start="2023-12-01 10:00:00", seed=3)
    b["AIT201.Pv"] += 5.0                                    # different level in the older recording
    d = level_jump(pd.concat([a, b])["AIT201.Pv"], 300)
    assert np.nanmax(np.abs(d)) < 0.1                        # the step between the recordings is not a jump
    assert np.isnan(d[1200])                                 # the baseline restarts


def test_explainer_handles_a_level_jump_hit():
    from swatad.rag.explainer import TemplateBackend, classify
    ev = {"event_id": "E", "start": "2026-03-11 17:00:00", "end": "2026-03-11 17:01:00", "model": "GMM",
          "max_score_ratio": 1.2, "top_contributors": [], "duration_s": 70,
          "rule_hits": [{"rule": "level_jump", "tag": "AIT402.Pv", "kind": "sensor", "baseline_window_s": 600,
                         "limit": 2.1, "observed_min": 140.0, "observed_max": 200.0, "already_active_before": False}]}
    category, reasons = classify(ev)
    assert category == "analyser_step" and "AIT402" in reasons[0]
