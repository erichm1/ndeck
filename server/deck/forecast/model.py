"""One model per stock and horizon: the chance that the close is higher after 1 week, 1 month, 3 months.

A gradient-boosted tree model (gbm.py, numpy only: fast on a laptop's CPU, fine with missing values,
like reports before a company listed). It is tested walk-forward, the only
honest way for prices: train on the past, test on the next stretch it never saw, slide forward, five
times. Between the two stretches a gap as long as the horizon keeps the answers from leaking.

What the panel shows comes from that test, not from the training data:
- hit rate: how often the model's side (up or down) was right,
- base rate: how often simply saying "up" (or "down", whichever was more common before) was right,
- AUC: 0.5 is a coin flip, 1.0 never wrong; markets rarely give more than 0.55.
The chance shown is pulled toward the base rate by how weak the skill is: a model with no skill says
what history says, nothing more.
"""
import numpy as np
from .features import HORIZONS
from .gbm import Booster, auc as auc_of

SPLITS = 5
MIN_ROWS = 400                 # labelled rows needed to train at all
ROUNDS = 150                   # boosting rounds (the tests use fewer)


def _clf():
    return Booster(rounds=ROUNDS, lr=0.05, depth=2, min_leaf=40, l2=1.0)


def _folds(n, gap, splits=SPLITS):
    """(train end, test start, test end) of each walk-forward step over n rows."""
    test = n // (splits + 2)
    for k in range(splits):
        te_end = n - (splits - 1 - k) * test
        te_start = te_end - test
        tr_end = te_start - gap
        if tr_end >= MIN_ROWS // 2:
            yield tr_end, te_start, te_end


def skill_of(auc, edge):
    if auc is None or auc < 0.53 or edge < 0.01:
        return "none"
    return "weak" if auc < 0.58 else "some"


def work(n, horizon_days):
    """The rows a fit of n labelled rows learns from, every walk-forward step and the final model: what
    the training's time grows with (engine.py times it on this PC to say how long a build has left)."""
    if n < MIN_ROWS:
        return 0
    return sum(tr_end for tr_end, _, _ in _folds(n, horizon_days)) + n


def fit(X, y, horizon_days, names, tick=None):
    """Walk-forward test, then a final model on every labelled row. None when there is too little data.
    tick(rows) is called after each model is fitted, with the rows it learned from."""
    tick = tick or (lambda rows: None)
    known = ~np.isnan(y)
    rows = np.flatnonzero(known)                   # where each labelled row sits in X
    Xl, yl = X[known], y[known].astype(int)
    if len(yl) < MIN_ROWS or len(set(yl)) < 2:
        return None
    oos_p, oos_y, oos_i, base_hits, last = [], [], [], 0, None
    for tr_end, te_start, te_end in _folds(len(yl), horizon_days):
        ytr = yl[:tr_end]
        if len(set(ytr)) < 2:
            tick(tr_end)
            continue
        m = _clf().fit(Xl[:tr_end], ytr)
        tick(tr_end)
        p = m.predict_proba(Xl[te_start:te_end])
        yt = yl[te_start:te_end]
        majority = 1 if ytr.mean() >= 0.5 else 0
        base_hits += int((yt == majority).sum())
        oos_p.append(p)
        oos_y.append(yt)
        oos_i.append(rows[te_start:te_end])
        last = (m, Xl[te_start:te_end], yt)
    if not oos_p:
        return None
    p, yt = np.concatenate(oos_p), np.concatenate(oos_y)
    hit = float(((p >= 0.5).astype(int) == yt).mean())
    base = base_hits / len(yt)
    auc = auc_of(yt, p)
    drivers = []
    if last is not None:
        drivers = importance(*last, names)
    final = _clf().fit(Xl, yl)
    tick(len(yl))
    base_up = float(yl.mean())
    return {"model": final, "hit": round(hit, 4), "base": round(base, 4), "auc": round(auc, 4) if auc else None,
            "edge": round(hit - base, 4), "tested": int(len(yt)), "base_up": round(base_up, 4),
            "skill": skill_of(auc, hit - base), "drivers": drivers,
            # the walk-forward test's own answers, on rows it never learned from (learn.py calibrates and replays them)
            "oos": {"i": np.concatenate(oos_i), "p": p, "y": yt}}


def importance(m, Xt, yt, names, repeats=3, top=8):
    """What moved the answers most: how much the AUC drops when one feature is shuffled (on the last
    test stretch, never on the rows the model learned from)."""
    ref = auc_of(yt, m.predict_proba(Xt))
    if ref is None:
        return []
    rng = np.random.default_rng(7)
    drop = np.zeros(Xt.shape[1])
    for j in range(Xt.shape[1]):
        if np.isnan(Xt[:, j]).all():
            continue
        for _ in range(repeats):
            Xs = Xt.copy()
            Xs[:, j] = rng.permutation(Xs[:, j])
            drop[j] += (ref - auc_of(yt, m.predict_proba(Xs))) / repeats
    order = np.argsort(-drop)[:top]
    return [{"f": names[i], "w": round(float(drop[i]), 4)} for i in order if drop[i] > 0]


def shown_chance(p_model, base_up, auc):
    """The chance shown: the model's, pulled toward history's own rate as far as the skill is weak."""
    w = 0.0 if auc is None else min(1.0, max(0.0, (auc - 0.5) / 0.1))
    return base_up + w * (p_model - base_up)


def predict(fitted, x_now, cal=None):
    """The chance now: through the calibration when it beat the raw chance on days it never saw (learn.py),
    else the model's pulled toward history's rate as far as its skill is weak."""
    from .learn import calibrated
    p = float(fitted["model"].predict_proba(x_now.reshape(1, -1))[0])
    shown = calibrated(cal, p) if cal and cal.get("use") else shown_chance(p, fitted["base_up"], fitted["auc"])
    return {"p_model": round(p, 4), "p_up": round(shown, 4), "calibrated": bool(cal and cal.get("use"))}


def fit_all(X, y_by_h, names):
    return {h: fit(X, y_by_h[h], n, names) for h, n in HORIZONS.items()}
