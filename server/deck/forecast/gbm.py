"""Gradient-boosted trees for a yes / no answer, in numpy alone (no compiled library to install).

The same idea as LightGBM or scikit-learn's HistGradientBoosting, kept small: every feature is cut into
32 bins by its quantiles (a missing value gets bin 0, so it always goes to the left side of a split and
the trees learn what "missing" means); each round fits a tree of depth 2 to the log-loss gradient with
a second-order (Newton) step, a minimum of rows per leaf and an L2 penalty; the learning rate is small.
On a few thousand trading days and ~40 features it trains in a second or two on a laptop CPU.

auc(): the area under the ROC curve (0.5 = a coin flip), with ties counted half.
"""
import numpy as np

BINS = 32


def sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -30, 30)))


class Booster:
    def __init__(self, rounds=150, lr=0.05, depth=2, min_leaf=40, l2=1.0, bins=BINS):
        self.rounds, self.lr, self.depth, self.min_leaf, self.l2, self.bins = rounds, lr, depth, min_leaf, l2, bins
        self.edges, self.trees, self.f0 = [], [], 0.0

    # ---- bins ----
    def _fit_bins(self, X):
        self.edges = []
        for j in range(X.shape[1]):
            v = X[:, j]
            v = v[~np.isnan(v)]
            if len(v) == 0:
                self.edges.append(np.array([]))
                continue
            q = np.unique(np.quantile(v, np.linspace(0, 1, self.bins + 1)[1:-1]))
            self.edges.append(q)

    def _codes(self, X):
        out = np.zeros(X.shape, dtype=np.int16)
        for j, e in enumerate(self.edges):
            v = X[:, j]
            ok = ~np.isnan(v)
            out[ok, j] = np.searchsorted(e, v[ok], side="right") + 1
        return out

    # ---- trees ----
    def _leaf(self, g, h):
        return -g.sum() / (h.sum() + self.l2)

    def _grow(self, C, g, h, rows, depth):
        G, H = g[rows].sum(), h[rows].sum()
        if depth == 0 or len(rows) < 2 * self.min_leaf:
            return ("leaf", -G / (H + self.l2))
        best = (0.0, None, None)
        parent = G * G / (H + self.l2)
        nb = self.bins + 2
        gr, hr = g[rows], h[rows]
        for j in range(C.shape[1]):
            c = C[rows, j]
            gb = np.bincount(c, gr, nb)
            hb = np.bincount(c, hr, nb)
            nbn = np.bincount(c, minlength=nb)
            gl, hl, nl = np.cumsum(gb)[:-1], np.cumsum(hb)[:-1], np.cumsum(nbn)[:-1]
            ok = (nl >= self.min_leaf) & (len(rows) - nl >= self.min_leaf)
            if not ok.any():
                continue
            gain = gl ** 2 / (hl + self.l2) + (G - gl) ** 2 / (H - hl + self.l2) - parent
            gain[~ok] = -np.inf
            t = int(np.argmax(gain))
            if gain[t] > best[0]:
                best = (float(gain[t]), j, t)
        if best[1] is None:
            return ("leaf", -G / (H + self.l2))
        _, j, t = best
        left = rows[C[rows, j] <= t]
        right = rows[C[rows, j] > t]
        return ("split", j, t, self._grow(C, g, h, left, depth - 1), self._grow(C, g, h, right, depth - 1))

    def _apply(self, node, C, rows, out):
        if node[0] == "leaf":
            out[rows] += node[1]
            return
        _, j, t, a, b = node
        m = C[rows, j] <= t
        self._apply(a, C, rows[m], out)
        self._apply(b, C, rows[~m], out)

    # ---- public ----
    def fit(self, X, y):
        y = np.asarray(y, dtype=float)
        self._fit_bins(X)
        C = self._codes(X)
        p0 = min(max(y.mean(), 1e-4), 1 - 1e-4)
        self.f0 = float(np.log(p0 / (1 - p0)))
        F = np.full(len(y), self.f0)
        rows = np.arange(len(y))
        self.trees = []
        for _ in range(self.rounds):
            p = sigmoid(F)
            g, h = p - y, np.maximum(p * (1 - p), 1e-6)
            tree = self._grow(C, g, h, rows, self.depth)
            step = np.zeros(len(y))
            self._apply(tree, C, rows, step)
            F += self.lr * step
            self.trees.append(tree)
        return self

    def decision(self, X):
        C = self._codes(X)
        rows = np.arange(len(X))
        F = np.full(len(X), self.f0)
        for tree in self.trees:
            step = np.zeros(len(X))
            self._apply(tree, C, rows, step)
            F += self.lr * step
        return F

    def predict_proba(self, X):
        """The chance of a 1 for each row (a 1-D array)."""
        return sigmoid(self.decision(np.atleast_2d(X)))


def auc(y, p):
    """Area under the ROC curve; None when y holds one class only."""
    y = np.asarray(y).astype(bool)
    npos, nneg = int(y.sum()), int((~y).sum())
    if not npos or not nneg:
        return None
    _, inv, counts = np.unique(p, return_inverse=True, return_counts=True)
    ends = np.cumsum(counts)
    ranks = (ends - (counts - 1) / 2.0)[inv]              # average rank of ties, from 1
    return float((ranks[y].sum() - npos * (npos + 1) / 2) / (npos * nneg))
