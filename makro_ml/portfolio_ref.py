"""Unabhaengige Gegenrechnung zu makro_ml/portfolio.js (Reiter "Portfolio-Zusammensetzung").

EHSH-Modell nach Hens & Schenk-Hoppe (2026), Gl. (16)-(25), in der Form von ehsh_simulation.py (numpy, lineare Algebra),
Gewichte nach Paper S. 11 (lambda* ~ Eigenkapitalrendite x Marktkapitalisierung), Rueckblick mit Monatskursen.
Bewusst getrennt geschrieben (Monatsrechnung ueber Monatsnummern statt Zeichenketten), damit Fehler nicht doppelt auftreten.
"""
from __future__ import annotations

import math

import numpy as np


def _num(x) -> bool:
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def norm(v):
    p = np.array([x if _num(x) and x > 0 else 0.0 for x in v], float)
    s = p.sum()
    return p / s if s > 0 else None


def _no_pay(f) -> bool:
    """Krypto und Rohstoffe: keine Zahlungen, kein Boersenwert -> lambda* 0, kein Marktgewicht."""
    return bool(f.get("kind")) and f["kind"] != "aktie"


def weights(firms: list[dict], own=None) -> dict:
    k = len(firms)
    ow = norm(own if own is not None and len(own) == k else [1.0] * k)
    gew = [0.0 if _no_pay(f) else f["roe"] / 100 * f["mcap"] if _num(f.get("roe")) and _num(f.get("mcap")) else None for f in firms]
    div = [0.0 if _no_pay(f) else f["dy"] / 100 * f["mcap"] if _num(f.get("dy")) and _num(f.get("mcap")) else None for f in firms]
    return {"own": ow, "eq": np.full(k, 1 / k), "mkt": norm([f.get("mcap") for f in firms]), "gew": norm(gew), "div": norm(div)}


def active_share(a, b) -> float:
    return float(0.5 * np.abs(np.asarray(a) - np.asarray(b)).sum())


def ehsh(D, strategies, lambda0=0.05):
    """Wie ehsh_simulation.run: strategies = Liste von ("fixed", w) | ("market", None) | ("momentum", None)."""
    D = np.asarray(D, float)
    T, K = D.shape
    n = len(strategies)
    w = np.ones(n) / n
    prices: list[np.ndarray] = []

    def lam():
        rows = []
        for kind, x in strategies:
            if kind == "fixed":
                v = np.asarray(x, float)
            elif kind == "market":
                v = prices[-1] if prices else np.ones(K) / K
            elif kind == "momentum":
                if len(prices) < 2:
                    v = np.ones(K) / K
                else:
                    g = np.clip(prices[-1] / prices[-2], 1e-6, None)
                    v = prices[-1] * g ** 5
            else:
                raise ValueError(kind)
            rows.append(v)
        L = np.clip(np.array(rows, float), 1e-12, None)
        return (1 - lambda0) * L / L.sum(axis=1, keepdims=True)

    L = lam()
    q = L.T @ w
    prices.append(q.copy())
    rel = [w / w.sum()]
    for t in range(T):
        theta = L * w[:, None] / q[None, :]
        Ln = lam()
        a = theta @ D[t]
        B = theta @ Ln.T
        w = np.linalg.solve(np.eye(n) - B, a)
        q = Ln.T @ w
        prices.append(q.copy())
        L = Ln
        rel.append(w / w.sum())
    return np.array(rel), np.array(prices)


# ---------------------------------------------------------------- Rueckblick
def _mi(m: str) -> int:          # 'YYYY-MM' -> fortlaufende Monatsnummer
    return int(m[:4]) * 12 + int(m[5:7]) - 1


def _ms(i: int) -> str:
    return f"{i // 12}-{i % 12 + 1:02d}"


def _series(s) -> dict[int, float]:
    if not s or not s.get("m0"):
        return {}
    b = _mi(s["m0"])
    return {b + i: float(x) for i, x in enumerate(s["v"]) if _num(x)}


def _usable(s, mi: int, lag: int):
    best = None
    if not s or not s.get("d"):
        return None
    for d, v in zip(s["d"], s["v"]):
        if d and _num(v) and _mi(d[:7]) + lag <= mi:
            best = v
    return best


def _has_usable(s, mi, lag) -> bool:
    return _usable(s, mi, lag) is not None


def _div_volume(f, mi, lag, n_years=3):
    ni, po = f.get("ni"), f.get("payout")
    if not ni or not ni.get("d"):
        return None
    vals = []
    pmap = dict(zip(po["d"], po["v"])) if po and po.get("d") else None
    for d, v in zip(ni["d"], ni["v"]):
        if not d or not _num(v) or _mi(d[:7]) + lag > mi:
            continue
        if pmap is None:
            vals.append(0.0)
        elif _num(pmap.get(d)):
            vals.append(max(v, 0.0) * pmap[d] / 100)
        elif d < po["d"][0]:
            vals.append(0.0)
    if not vals:
        return None
    last = vals[-n_years:]
    return sum(last) / len(last)


def backtest(firms, own=None, reserve=0.0, cost_bp=0.0, reb_month=5, lag=4, ids=("own", "eq", "mkt", "gew", "div")):
    K = len(firms)
    PX = [_series(f["px"]) for f in firms]
    DY = [_series(f.get("dy")) for f in firms]
    m0 = max(min(p) for p in PX)
    m1 = min(max(p) for p in PX)
    start = None
    for mi in range(m0, m1 + 1):
        if mi % 12 + 1 != reb_month:
            continue
        if all(mi in PX[k] and (_no_pay(f) or _has_usable(f.get("ni"), mi, lag)) for k, f in enumerate(firms)):
            start = mi
            break
    if start is None:
        raise ValueError("kein Start")
    months = list(range(start, m1 + 1))

    def px(k, mi):
        while mi not in PX[k]:
            mi -= 1
        return PX[k][mi]

    def target(sid, mi):
        if sid == "own":
            return norm(own if own is not None else [1.0] * K)
        if sid == "eq":
            return np.full(K, 1 / K)
        cap = []
        for k, f in enumerate(firms):
            sh = _usable(f.get("shares"), mi, lag)
            if _no_pay(f):
                cap.append(None)
            elif _num(sh) and sh > 0:
                cap.append(sh * px(k, mi))
            elif _num(f.get("mcap")) and _num(f.get("pxNow")) and f["pxNow"] > 0:
                cap.append(f["mcap"] * px(k, mi) / f["pxNow"])
            else:
                cap.append(None)
        if sid == "mkt":
            return norm(cap)
        if sid == "gew":
            out = []
            for k, f in enumerate(firms):
                r = _usable(f.get("roe"), mi, lag)
                out.append(0.0 if _no_pay(f) else r / 100 * cap[k] if _num(r) and _num(cap[k]) else None)
            return norm(out)
        if sid == "div":
            return norm([0.0 if _no_pay(f) else _div_volume(f, mi, lag) for f in firms])
        raise ValueError(sid)

    res = {}
    for sid in ids:
        if target(sid, start) is None:
            res[sid] = None
            continue
        h = np.zeros(K)
        c = 100.0
        V = []
        for i, mi in enumerate(months):
            if i > 0:
                mp = months[i - 1]
                h = np.array([h[k] * (px(k, mi) / px(k, mp) + (DY[k][mp] / 1200 if mp in DY[k] else 0.0)) for k in range(K)])
            if mi % 12 + 1 == reb_month:
                w = target(sid, mi)
                if w is None and sid not in ("div", "gew"):
                    w = np.full(K, 1 / K)
                if w is not None:
                    tot = h.sum() + c
                    nh = tot * (1 - reserve) * w
                    after = tot - np.abs(nh - h).sum() * cost_bp / 1e4
                    h = nh * after / tot
                    c = tot * reserve * after / tot
            V.append(h.sum() + c)
        V = np.array(V)
        r = V[1:] / V[:-1] - 1
        sd = r.std(ddof=1)
        dd = (V / np.maximum.accumulate(V) - 1).min()
        res[sid] = {"V": V, "cagr": (V[-1] / V[0]) ** (12 / len(r)) - 1, "vol": sd * math.sqrt(12),
                    "sharpe": r.mean() * 12 / (sd * math.sqrt(12)) if sd > 0 else None, "mdd": float(dd)}
    return {"start": _ms(start), "end": _ms(m1), "months": [_ms(m) for m in months], "res": res}


# ---------------------------------------------------------------- Markowitz (long-only), Wertpapierlinie
def _opt_simplex(fun, k: int, x0=None):
    """Optimierung ueber {w >= 0, Summe 1} mit scipy SLSQP (unabhaengig vom projizierten Gradienten in portfolio.js)."""
    from scipy.optimize import minimize
    x0 = np.full(k, 1 / k) if x0 is None else x0
    r = minimize(fun, x0, method="SLSQP", bounds=[(0, 1)] * k,
                 constraints=[{"type": "eq", "fun": lambda w: w.sum() - 1}], options={"ftol": 1e-15, "maxiter": 1000})
    return np.clip(r.x, 0, None) / np.clip(r.x, 0, None).sum()


def mvp(R) -> np.ndarray:
    S = np.cov(np.asarray(R), ddof=1)
    return _opt_simplex(lambda w: w @ S @ w * 1e4, S.shape[0])


def tangency(R, rf: float) -> np.ndarray:
    R = np.asarray(R)
    mu, S = R.mean(axis=1), np.cov(R, ddof=1)
    if mu.max() <= rf:
        return mvp(R)
    best = None
    for x0 in [np.full(len(mu), 1 / len(mu)), np.eye(len(mu))[int(mu.argmax())]]:
        w = _opt_simplex(lambda w: -(w @ mu - rf) / np.sqrt(w @ S @ w), len(mu), x0)
        if best is None or (w @ mu - rf) / np.sqrt(w @ S @ w) > (best @ mu - rf) / np.sqrt(best @ S @ best):
            best = w
    return best


def sml(R, mkt, rf) -> dict:
    """Beta, mittlere Ueberrendite p. a., Jensens Alpha p. a. und t-Wert je Wert (OLS mit Achsenabschnitt)."""
    R, mkt, rf = np.asarray(R, float), np.asarray(mkt, float), np.asarray(rf, float)
    x = mkt - rf
    X = np.column_stack([np.ones_like(x), x])
    out = []
    for r in R:
        y = r - rf
        b, *_ = np.linalg.lstsq(X, y, rcond=None)
        res = y - X @ b
        s2 = res @ res / (len(y) - 2)
        se = np.sqrt(s2 * np.linalg.inv(X.T @ X)[0, 0])
        out.append({"beta": b[1], "betaSe": np.sqrt(s2 * np.linalg.inv(X.T @ X)[1, 1]), "alpha": b[0] * 12,
                    "alphaT": b[0] / se, "ex": y.mean() * 12})
    return {"rf": rf.mean() * 12, "mktEx": x.mean() * 12, "items": out}
