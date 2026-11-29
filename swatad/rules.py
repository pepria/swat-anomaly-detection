"""Transparent rule layer that complements the ML models.

Two rules, both learnt from the normal training data:

1. ``unseen_state``  – a discrete column (pump / valve status, alarm, PLC state)
   takes a value never observed in training. This covers backup pumps and
   valves that are constant in normal operation but are switched by attacks
   (A12 #3, #7, #8). The EDA showed these columns must not simply be dropped.
2. ``out_of_range``  – a continuous sensor leaves the training range widened by
   a margin (fraction of the range). Water-quality analysers (AIT*) drift from
   week to week and are excluded from this rule.

``calibrate()`` disables any tag whose rule already fires on the (normal)
calibration window: this is how drifted tags are found at deployment time
(A11 -> A12: FIT501/503/504, FIT101 ...). Disabled tags are kept in
``self.disabled`` and reported.

3. ``stuck`` (optional, off by default) – a continuous sensor keeps exactly the
   same value for longer than ``stuck_s`` seconds *and* longer than any flat run
   seen for that tag in training. Plausible frozen values are invisible to every
   ML model (see RESULTS.md section 3); this rule is the targeted fix. It is
   disabled by default so the published numbers stay reproducible; enable it with
   ``RuleMonitor(stuck_s=120)``. ``stuck_quantile`` takes the limit from a quantile of
   the flat-run lengths instead of the longest run (1.0 = longest run, the default).
4. ``level_jump`` (optional, off by default) – for the water-quality analysers
   (AIT*), which drift slowly from week to week and are therefore excluded from the
   range rule and from the models: the value is compared with its own median over
   the previous ``jump_w_s`` seconds (a moving baseline, i.e. detrending), and the
   rule fires when the difference is larger than ``jump_slack`` times the largest
   difference seen in training. A slow drift moves the baseline with it; a sudden
   spoofed step (A12 #11, AIT402) does not. Enable it with ``RuleMonitor(jump_w_s=600)``.

Rule hits are reported per tag so they can be passed to the explanation layer.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .data import feature_cols
from .features import is_discrete, tag_kind


@dataclass
class RuleMonitor:
    margin: float = 0.20
    max_calib_rate: float = 0.001
    seen: dict = field(default_factory=dict)
    disabled: list = field(default_factory=list)
    lo: dict = field(default_factory=dict)
    hi: dict = field(default_factory=dict)
    stuck_s: int | None = None
    stuck_slack: float = 1.2
    stuck_max_s: int = 3600
    stuck_limit: dict = field(default_factory=dict)
    stuck_quantile: float = 1.0
    jump_w_s: int | None = None
    jump_slack: float = 1.5
    jump_limit: dict = field(default_factory=dict)

    def fit(self, train: pd.DataFrame) -> "RuleMonitor":
        for c in feature_cols(train):
            s = train[c]
            if is_discrete(c):
                self.seen[c] = set(np.unique(s.values).tolist())
            elif not c.split(".")[0].startswith("AIT"):
                lo, hi = float(s.quantile(0.0)), float(s.quantile(1.0))
                pad = max(self.margin * (hi - lo), 0.05 * abs(hi), 1e-3)
                self.lo[c], self.hi[c] = lo - pad, hi + pad
                if self.stuck_s:
                    runs = run_lengths(s.values)
                    runs = runs[runs > 1]
                    longest = float(np.quantile(runs, self.stuck_quantile)) if len(runs) else 0.0
                    limit = max(self.stuck_s, int(np.ceil(self.stuck_slack * longest)))
                    # a tag that is naturally flat for very long cannot be checked this way
                    if limit <= self.stuck_max_s:
                        self.stuck_limit[c] = limit
            elif self.jump_w_s:
                d = np.abs(level_jump(s, self.jump_w_s))
                d = d[np.isfinite(d)]
                if len(d):
                    # floor: a tag that never moves in training must still change by a visible amount
                    self.jump_limit[c] = max(self.jump_slack * float(d.max()), 0.01 * abs(float(s.median())), 1e-3)
        return self

    def calibrate(self, calib: pd.DataFrame) -> "RuleMonitor":
        rate = self.hits(calib).mean()
        self.disabled = sorted(rate[rate > self.max_calib_rate].index)
        for c in self.disabled:
            self.seen.pop(c, None)
            self.lo.pop(c, None)
            self.hi.pop(c, None)
            self._stuck_limits().pop(c, None)
            self._jump_limits().pop(c, None)
        return self

    def to_dict(self) -> dict:
        """JSON-serialisable state (the run state is stored as JSON, not pickle)."""
        return {"margin": self.margin, "max_calib_rate": self.max_calib_rate,
                "seen": {c: sorted(float(x) for x in v) for c, v in self.seen.items()},
                "disabled": list(self.disabled), "lo": {c: float(x) for c, x in self.lo.items()},
                "hi": {c: float(x) for c, x in self.hi.items()}, "stuck_s": self.stuck_s,
                "stuck_slack": self.stuck_slack, "stuck_max_s": self.stuck_max_s,
                "stuck_limit": {c: int(x) for c, x in self._stuck_limits().items()},
                "stuck_quantile": self.stuck_quantile, "jump_w_s": self.jump_w_s, "jump_slack": self.jump_slack,
                "jump_limit": {c: float(x) for c, x in self._jump_limits().items()}}

    @classmethod
    def from_dict(cls, d: dict) -> "RuleMonitor":
        rm = cls(margin=d["margin"], max_calib_rate=d["max_calib_rate"], stuck_s=d.get("stuck_s"),
                 stuck_slack=d.get("stuck_slack", 1.2), stuck_max_s=d.get("stuck_max_s", 3600),
                 stuck_quantile=d.get("stuck_quantile", 1.0), jump_w_s=d.get("jump_w_s"),
                 jump_slack=d.get("jump_slack", 1.5))
        rm.seen = {c: set(v) for c, v in d["seen"].items()}
        rm.disabled, rm.lo, rm.hi = list(d["disabled"]), dict(d["lo"]), dict(d["hi"])
        rm.stuck_limit = dict(d.get("stuck_limit", {}))
        rm.jump_limit = dict(d.get("jump_limit", {}))
        return rm

    def hits(self, df: pd.DataFrame) -> pd.DataFrame:
        """Boolean DataFrame (time x tag): True where a rule fires for that tag."""
        out = {}
        for c, seen in self.seen.items():
            if c in df:
                out[c] = ~df[c].isin(seen).values
        for c in self.lo:
            if c in df:
                v = df[c].values
                out[c] = (v < self.lo[c]) | (v > self.hi[c])
        for c, limit in self._stuck_limits().items():
            if c in df:
                gap = df["_gap"].values if "_gap" in df else None
                st = self._stuck(df[c].values, limit, gap)
                out[c] = out[c] | st if c in out else st
        for c, limit in self._jump_limits().items():
            if c in df:
                out[c] = np.nan_to_num(np.abs(self._jump(df, c)), nan=0.0) > limit
        return pd.DataFrame(out, index=df.index)

    def _jump(self, df: pd.DataFrame, c: str) -> np.ndarray:
        """Difference between the value and its moving baseline. Gap rows (forward-filled) are
        left out of the baseline and never reported."""
        s = df[c]
        if "_gap" in df and df["_gap"].values.any():
            keep = df["_gap"].values == 0
            out = np.full(len(s), np.nan)
            out[keep] = level_jump(s[keep], self.jump_w_s)
            return out
        return level_jump(s, self.jump_w_s)

    def _jump_limits(self) -> dict:
        if not hasattr(self, "jump_limit"):
            self.jump_limit = {}
        return self.jump_limit

    def _stuck_limits(self) -> dict:
        # monitors pickled before the stuck rule existed have no such attribute
        if not hasattr(self, "stuck_limit"):
            self.stuck_limit = {}
        return self.stuck_limit

    @staticmethod
    def _stuck(v: np.ndarray, limit: int, gap: np.ndarray | None = None) -> np.ndarray:
        """True from the moment a flat run exceeds ``limit`` samples until it ends.

        Rows flagged as a communication gap (``_gap == 1``) are forward-filled by the loader and
        look frozen, although the training data (which excludes them) never contained such a run.
        The count *pauses* over them: they are dropped before the run lengths are computed, so
        they neither add to a run nor end it, and they are never reported. (Resetting the count at
        a gap would let a frozen sensor escape by short, repeated dropouts of the link.)"""
        if gap is None or not np.any(gap):
            return flat_run_length(v) > limit
        keep = ~np.asarray(gap).astype(bool)
        run = np.zeros(len(v), dtype=int)
        run[keep] = flat_run_length(np.asarray(v)[keep])
        return run > limit

    def alarm(self, df: pd.DataFrame, ack_s: int = 600) -> tuple[np.ndarray, pd.DataFrame]:
        """Rule alarm with operator acknowledgement.

        A tag that keeps violating its rule raises an alarm only for ``ack_s``
        seconds after the violation starts (as if an operator acknowledged it);
        a *new* tag, or the same tag after it returned to normal, alarms again.
        Returns (alarm [T] bool, raw hits DataFrame).
        """
        h = self.hits(df)
        H = h.values.astype(int)
        latched = np.zeros_like(H, dtype=bool)
        for j in range(H.shape[1]):
            col = H[:, j]
            if not col.any():
                continue
            onset = np.flatnonzero(np.diff(np.r_[0, col]) == 1)
            for o in onset:
                end = o
                while end < len(col) and col[end] and end - o < ack_s:
                    end += 1
                latched[o:end, j] = True
        return latched.any(1), h

    def describe_hit(self, c: str, values: np.ndarray) -> dict:
        if c in self.seen:
            return {"rule": "unseen_state", "tag": c, "kind": tag_kind(c),
                    "normal_values": sorted(self.seen[c]),
                    "observed_values": sorted(set(np.unique(values).tolist()) - self.seen[c])}
        vmin, vmax = float(np.min(values)), float(np.max(values))
        if c in self._jump_limits():
            return {"rule": "level_jump", "tag": c, "kind": tag_kind(c),
                    "baseline_window_s": self.jump_w_s, "limit": round(self.jump_limit[c], 3),
                    "observed_min": round(vmin, 3), "observed_max": round(vmax, 3)}
        if c in self._stuck_limits() and self.lo[c] <= vmin and vmax <= self.hi[c]:
            return {"rule": "stuck", "tag": c, "kind": tag_kind(c),
                    "frozen_value": round(vmin, 3), "limit_s": self.stuck_limit[c]}
        return {"rule": "out_of_range", "tag": c, "kind": tag_kind(c),
                "normal_range": [round(self.lo[c], 3), round(self.hi[c], 3)],
                "observed_min": round(float(np.min(values)), 3),
                "observed_max": round(float(np.max(values)), 3)}


def flat_run_length(v: np.ndarray) -> np.ndarray:
    """For each sample, how many consecutive samples (including it) had exactly this value."""
    v = np.asarray(v)
    if len(v) == 0:
        return np.zeros(0, dtype=int)
    new = np.r_[True, v[1:] != v[:-1]]
    starts = np.flatnonzero(new)
    run_start = starts[np.cumsum(new) - 1]
    return np.arange(len(v)) - run_start + 1


def run_lengths(v: np.ndarray) -> np.ndarray:
    """Lengths of the maximal runs of exactly equal consecutive values."""
    v = np.asarray(v)
    if len(v) == 0:
        return np.zeros(0, dtype=int)
    starts = np.flatnonzero(np.r_[True, v[1:] != v[:-1]])
    return np.diff(np.r_[starts, len(v)])


def level_jump(s: pd.Series, w_s: int, min_frac: float = 0.5) -> np.ndarray:
    """Value minus its median over the previous ``w_s`` seconds (the current sample excluded).

    The baseline is computed separately for each contiguous piece of the recording (a break
    in time longer than ``w_s`` or a step backwards, e.g. between two concatenated recordings),
    so the step between two recordings is not reported. NaN where the baseline has fewer than
    ``min_frac * w_s`` samples (start of a piece)."""
    idx = pd.DatetimeIndex(s.index)
    v = s.to_numpy(dtype="float64")
    out = np.full(len(v), np.nan)
    if len(v) == 0:
        return out
    dt = np.diff(idx.asi8) / 1e9
    cuts = np.r_[0, np.flatnonzero((dt <= 0) | (dt > w_s)) + 1, len(v)]
    for a, b in zip(cuts[:-1], cuts[1:]):
        piece = pd.Series(v[a:b], index=idx[a:b])
        base = piece.rolling(f"{int(w_s)}s", closed="left", min_periods=max(1, int(min_frac * w_s))).median()
        out[a:b] = v[a:b] - base.to_numpy()
    return out
