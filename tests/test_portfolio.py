"""Tests fuer den Reiter "Portfolio-Zusammensetzung": makro_ml/portfolio.js gegen die unabhaengige Gegenrechnung
makro_ml/portfolio_ref.py, Handrechnungen, Eigenschaften des EHSH-Modells (Hens & Schenk-Hoppe 2026) und
Look-ahead-Kontrolle des Rueckblicks. Offline (synthetische Daten; echte Firmendaten nur, wenn output/ vorhanden). Braucht Node.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "makro_ml"))
import portfolio_ref as PR  # noqa: E402

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="Node.js fehlt")


def js(op, **kw):
    out = subprocess.run([NODE, str(ROOT / "tests" / "run_portfolio.js")], input=json.dumps({"op": op, **kw}),
                         capture_output=True, text=True, check=True, timeout=300)
    return json.loads(out.stdout)


# ---------------------------------------------------------------- Gewichte
FIRMS = [{"t": "A", "mcap": 1000, "roe": 30, "dy": 0.5}, {"t": "B", "mcap": 500, "roe": -5, "dy": 3.0},
         {"t": "C", "mcap": 200, "roe": 150, "dy": None}, {"t": "D.DE", "mcap": 50, "roe": None, "dy": 0.0}]


def test_weights_gegen_python_und_hand():
    j = js("weights", firms=FIRMS, own=[2, 1, 1, 0])
    p = PR.weights(FIRMS, [2, 1, 1, 0])
    for k in ("own", "eq", "mkt", "gew", "div"):
        assert np.allclose(j[k], p[k], atol=1e-12), k
    # Hand: GPO-Regel ROE x Marktkap.: A 300, C 300, B Verlust -> 0, D ohne ROE -> 0
    assert np.allclose(j["gew"], [0.5, 0, 0.5, 0])
    assert np.allclose(j["div"], [5 / 20, 15 / 20, 0, 0])
    assert np.allclose(j["own"], [0.5, 0.25, 0.25, 0])
    f = j["flags"]
    assert f["gewNeg"] == ["B"] and f["gewNA"] == ["D.DE"] and f["roeHigh"] == ["C"] and f["divNA"] == ["C"] and f["div0"] == ["D.DE"]


def test_statistik_gegen_numpy():
    rng = np.random.default_rng(3)
    a = rng.dirichlet(np.ones(8))
    b = rng.dirichlet(np.ones(8))
    j = js("stats", a=a.tolist(), b=b.tolist(), keys=list("xxyyzzzw"),
           t=[["7203.T", []], ["SAP", ["DAX", "SX5E"]], ["AAPL", ["SPX"]], ["0700.HK", []], ["AIR.PA", []], ["BRK.B", ["SPX"]]])
    assert j["as"] == pytest.approx(0.5 * np.abs(a - b).sum(), abs=1e-12)
    assert j["corr"] == pytest.approx(np.corrcoef(a, b)[0, 1], abs=1e-12)
    assert j["hhi"] == pytest.approx((a ** 2).sum(), abs=1e-12)
    assert j["effN"] == pytest.approx(1 / (a ** 2).sum(), abs=1e-9)
    assert j["country"] == ["Japan", "Deutschland", "USA", "Hongkong", "Frankreich", "USA"]
    g = {x["k"]: x["w"] for x in j["groups"]}
    assert g["z"] == pytest.approx(a[4:7].sum()) and sum(g.values()) == pytest.approx(1)


def test_pruefungen_kennzahlen():
    w = [0.4, 0.3, 0.2, 0.1]
    c = js("stats", a=w, b=w, keys=list("abcd"), t=[],
           c={"w": w, "sectors": ["IT", "IT", "Energy", "Health"], "countries": ["USA", "USA", "USA", "Japan"],
              "lam": [0.1, 0.2, 0.3, 0.4], "mkt": [0.4, 0.3, 0.2, 0.1], "ret12": [0.5, 0.2, -0.1, -0.3]})["checks"]
    assert c["K"] == 4 and c["nSec"] == 3 and c["nCty"] == 2
    assert c["sec"][0] == {"k": "IT", "w": pytest.approx(0.7)}
    assert c["maxW"] == pytest.approx(0.4) and c["big5"] == pytest.approx(1.0)
    assert c["asLam"] == pytest.approx(0.4) and c["asMkt"] == pytest.approx(0)
    assert c["cMom"] > 0.9   # Uebergewicht genau bei den Gewinnern der letzten 12 Monate -> prozyklisch


# ---------------------------------------------------------------- EHSH-Modell
def _strats(K, rng):
    lam = rng.dirichlet(np.ones(K))
    return lam, [("fixed", lam.tolist()), ("fixed", [1 / K] * K), ("fixed", rng.dirichlet(np.ones(K)).tolist()), ("market", None), ("momentum", None)]


def test_ehsh_gegen_numpy():
    rng = np.random.default_rng(7)
    K, T = 6, 120
    D = rng.uniform(0.5, 2.0, K) * rng.lognormal(0, 0.35, (T, K))
    _, S = _strats(K, rng)
    j = js("ehsh", D=D.tolist(), S=[{"type": k, "w": w} for k, w in S], lambda0=0.05)
    rel, q = PR.ehsh(D, S, 0.05)
    assert np.allclose(j["rel"], rel, rtol=1e-9, atol=1e-12)
    assert np.allclose(j["prices"], q, rtol=1e-9, atol=1e-12)


def test_ehsh_handrechnung_ein_anleger():
    # 1 Strategie, 1 Aktie: w = D + (1 - l0) w  ->  w = D / l0, Preis q = (1 - l0) D / l0
    j = js("ehsh", D=[[2.0]] * 5, S=[{"type": "fixed", "w": [1.0]}], lambda0=0.05)
    assert np.allclose(j["prices"][1:], [[0.95 * 2 / 0.05]] * 5)
    assert np.allclose(j["rel"], [[1.0]] * 6)


def test_ehsh_marktidentitaet():
    # Gl. (8)/(19): Preisanteile = vermoegensgewichtetes Mittel der Strategien (nur feste Strategien, damit lambda bekannt)
    rng = np.random.default_rng(11)
    K, T = 5, 40
    D = rng.lognormal(0, 0.3, (T, K))
    L = [rng.dirichlet(np.ones(K)) for _ in range(4)]
    j = js("ehsh", D=D.tolist(), S=[{"type": "fixed", "w": x.tolist()} for x in L], lambda0=0.05)
    rel, q = np.array(j["rel"]), np.array(j["prices"])
    assert np.allclose(q / q.sum(axis=1, keepdims=True), rel @ np.array(L), atol=1e-12)


def test_ehsh_lambda_stern_setzt_sich_durch():
    # Kernaussage des Papers (Abb. 2): bei unabhaengig gezogenen Dividenden gewinnt lambda* = E[relative Dividenden] langfristig
    rng = np.random.default_rng(5)
    K, T = 6, 400
    mean = rng.uniform(0.5, 2.0, K)
    D = mean * rng.lognormal(0, 0.35, (T, K))
    lam = (D / D.sum(axis=1, keepdims=True)).mean(axis=0)
    S = [("fixed", lam.tolist()), ("fixed", [1 / K] * K), ("market", None), ("momentum", None), ("fixed", rng.dirichlet(np.ones(K)).tolist())]
    rel = np.array(js("ehsh", D=D.tolist(), S=[{"type": k, "w": w} for k, w in S], lambda0=0.05)["rel"])
    assert rel[-1].argmax() == 0 and rel[-1][0] > rel[100][0] > rel[0][0]   # fuehrt und waechst weiter
    assert np.allclose(rel.sum(axis=1), 1)


def test_simulation_reproduzierbar_und_aus_historie():
    hist = [[1.0, 2.0, 0.5], [1.2, 1.8, 0.0], [0.9, 2.5, 0.7], [1.1, 2.2, 0.4], [1.0, 2.1, 0.6]]
    o = {"mode": "joint", "hist": hist, "T": 60, "runs": 10, "seed": 3, "fixed": [{"id": "own", "w": [0.6, 0.2, 0.2]}]}
    a, b = js("simulate", o=o), js("simulate", o=o)
    assert a == b                                       # gleicher Startwert -> gleiches Ergebnis
    c = js("simulate", o={**o, "seed": 4})
    assert a["mean"] != c["mean"]
    rows = np.array(hist)
    assert np.allclose(a["expRel"], (rows / rows.sum(axis=1, keepdims=True)).mean(axis=0))
    m = np.array(a["mean"])
    assert m.shape == (61, 4) and np.allclose(m.sum(axis=1), 1) and sum(a["wins"]) == 10
    assert a["ids"] == ["lam", "own", "mkt", "mom"]
    ind = js("simulate", o={"mode": "indep", "perFirm": [[1.0, 1.2], [2.0], [0.0, 0.5]], "T": 20, "runs": 3, "seed": 1})
    assert np.allclose(ind["expRel"], np.array([1.1, 2.0, 0.25]) / 3.35)
    assert "error" in js("simulate", o={"mode": "joint", "hist": [[0, 0], [0, 0]], "T": 5, "runs": 1})


# ---------------------------------------------------------------- Rueckblick
def _firm(t, rng, m0="2010-01", n=180, fy_month=12, years=range(2009, 2025), payout=True, dy=True, mcap=100.0):
    px = (50 * np.exp(np.cumsum(rng.normal(0.006, 0.06, n)))).round(4).tolist()
    d = [f"{y}-{fy_month:02d}-28" for y in years]
    f = {"t": t, "px": {"m0": m0, "v": px}, "mcap": mcap, "pxNow": px[-1],
         "ni": {"d": d, "v": rng.uniform(-1, 10, len(d)).round(3).tolist()},
         "roe": {"d": d, "v": rng.uniform(-5, 40, len(d)).round(2).tolist()},
         "shares": {"d": d, "v": rng.uniform(0.5, 2, len(d)).round(3).tolist()}}
    if payout:
        f["payout"] = {"d": d, "v": rng.uniform(10, 60, len(d)).round(2).tolist()}
    if dy:
        f["dy"] = {"m0": m0, "v": [None if i % 17 == 0 else round(float(x), 3) for i, x in enumerate(rng.uniform(0, 4, n))]}
    return f


def _cmp(j, p):
    assert j["start"] == p["start"] and j["end"] == p["end"] and j["months"] == p["months"]
    for sid, r in p["res"].items():
        if r is None:
            assert j["res"][sid] is None
            continue
        m = j["res"][sid]["metrics"]
        assert np.allclose(j["res"][sid]["V"], r["V"], rtol=1e-10), sid
        for k in ("cagr", "vol", "sharpe", "mdd"):
            assert m[k] == pytest.approx(r[k], rel=1e-9, abs=1e-12), (sid, k)


def test_rueckblick_gegen_python():
    rng = np.random.default_rng(21)
    F = [_firm("A", rng), _firm("B", rng, m0="2011-07", n=160, fy_month=3, payout=False),
         _firm("C", rng, fy_month=9, dy=False), _firm("D", rng, n=170)]
    for res, cost in ((0.0, 0.0), (0.2, 10.0)):
        o = {"firms": F, "own": [3, 1, 1, 1], "reserve": res, "costBp": cost, "rebMonth": 5, "lag": 4}
        j = js("backtest", o=o)
        p = PR.backtest(F, own=[3, 1, 1, 1], reserve=res, cost_bp=cost)
        _cmp(j, p)


def test_rueckblick_handrechnung():
    # konstante Kurse, keine Dividende: nur die Kosten des ersten Kaufs (10 bp auf 80 % Aktien) mindern den Wert
    d = [f"{y}-12-31" for y in range(2000, 2010)]
    F = [{"t": t, "px": {"m0": "2005-01", "v": [10.0] * 36}, "ni": {"d": d, "v": [1.0] * 10}, "roe": {"d": d, "v": [10.0] * 10},
          "shares": {"d": d, "v": [1.0] * 10}} for t in "AB"]
    j = js("backtest", o={"firms": F, "reserve": 0.2, "costBp": 10, "rebMonth": 5})
    assert j["start"] == "2005-05"
    v = j["res"]["own"]["V"]
    assert v[0] == pytest.approx(100 - 80 * 0.001) and v[-1] == pytest.approx(v[0])
    assert j["res"]["div"] is None                     # keine Ausschuettungsquote -> keine Dividende -> nicht anwendbar


def test_rueckblick_ohne_blick_in_die_zukunft():
    rng = np.random.default_rng(8)
    F = [_firm("A", rng), _firm("B", rng), _firm("C", rng)]
    o = {"firms": F, "reserve": 0.0, "costBp": 5, "rebMonth": 5, "lag": 4}
    base = js("backtest", o=o)
    # 1) Jahreszahlen zum Stichtag 2024-12 sind erst ab 2025-04 nutzbar; Kurse enden 2024-12 -> Aenderung ohne Wirkung
    G = json.loads(json.dumps(F))
    for f in G:
        for k in ("roe", "ni", "shares"):
            f[k]["v"][-1] *= 7
    assert js("backtest", o={**o, "firms": G}) == base
    # 2) spaetere Kurse aendern die Werte vorher nicht
    H = json.loads(json.dumps(F))
    for f in H:
        f["px"]["v"][150:] = [x * 3 for x in f["px"]["v"][150:]]
    h = js("backtest", o={**o, "firms": H})
    i = base["months"].index("2022-06")   # Monat 150 ab 2010-01 = 2022-07
    assert base["res"]["div"] is not None
    for sid in ("own", "gew", "mkt", "div"):
        assert np.allclose(h["res"][sid]["V"][: i + 1], base["res"][sid]["V"][: i + 1])
    # 3) Gegenprobe: eine nutzbare Zahl veraendert die GPO-Gewichte sehr wohl
    J = json.loads(json.dumps(F))
    J[0]["roe"]["v"][5] = 400.0
    assert js("backtest", o={**o, "firms": J})["res"]["gew"]["V"] != base["res"]["gew"]["V"]


def test_echte_firmen_gegen_python():
    out = ROOT / "makro_ml" / "output"
    if not (out / "firmen_index.json").exists():
        pytest.skip("output/ fehlt")
    idx = {f["t"]: f for f in json.loads((out / "firmen_index.json").read_text())["firms"]}
    F = []
    for t in ("AAPL", "SAP", "7203.T", "0700.HK"):
        if t not in idx:
            continue
        r = next(x for x in json.loads((out / "firmen" / f"{idx[t]['c']}.json").read_text())["firms"] if x["t"] == t)
        F.append({"t": t, "px": r["fv"]["px"], "dy": r["m"].get("dy"), "mcap": r["mcap"], "pxNow": r["px"],
                  **{k: r["m"].get(k) for k in ("roe", "ni", "payout", "shares")}})
    if len(F) < 2:
        pytest.skip("Firmen fehlen")
    j = js("backtest", o={"firms": F, "reserve": 0.2, "costBp": 10, "rebMonth": 5, "lag": 4})
    _cmp(j, PR.backtest(F, reserve=0.2, cost_bp=10))


# ---------------------------------------------------------------- Rendite und Risiko
def test_rendite_risiko_gegen_numpy():
    rng = np.random.default_rng(31)
    F = [_firm("A", rng), _firm("B", rng, m0="2012-03", n=150), _firm("C", rng, dy=False)]
    w = [0.5, 0.3, 0.2]
    j = js("risk", o={"firms": F, "nMax": 60, "weights": {"own": w}})["rr"]
    assert len(j["months"]) == 60 and j["months"][-1] == "2024-08"   # Ende der kuerzesten Reihe (B)
    R = []
    for f in F:
        px = PR._series(f["px"])
        dy = PR._series(f.get("dy"))
        mi = [PR._mi(m) for m in j["months"]]
        R.append(np.array([px[m] / px[m - 1] - 1 + dy.get(m - 1, 0.0) / 1200 for m in mi]))
    for k, r in enumerate(R):
        g = j["firms"][k]
        assert g["vol"] == pytest.approx(r.std(ddof=1) * np.sqrt(12), rel=1e-10)
        assert g["cagr"] == pytest.approx(np.prod(1 + r) ** (12 / len(r)) - 1, rel=1e-10)
        v = np.cumprod(1 + r)
        assert g["mdd"] == pytest.approx((v / np.maximum.accumulate(np.maximum(v, 1)) - 1).min(), abs=1e-12)
    rp = sum(wk * r for wk, r in zip(w, R))
    assert j["port"]["own"]["vol"] == pytest.approx(rp.std(ddof=1) * np.sqrt(12), rel=1e-10)
    # Streuung senkt das Risiko: Portfolio-Schwankung hoechstens das gewichtete Mittel der Einzelschwankungen
    assert j["port"]["own"]["vol"] <= sum(wk * g["vol"] for wk, g in zip(w, j["firms"])) + 1e-12


def test_histogramm_und_normalverteilung():
    from scipy import stats as st
    rng = np.random.default_rng(4)
    r = rng.standard_t(4, 400) * 0.04
    F = [_firm("A", rng), _firm("B", rng)]
    out = js("risk", o={"firms": F}, r=r.tolist(), bins=20, z=[-2, -1, 0, 0.5, 1.96])
    h = out["hist"]
    assert sum(b["c"] for b in h["bins"]) == 400
    assert h["tail"] == int((r < r.mean() - 2 * r.std(ddof=1)).sum())
    assert h["tailExp"] == pytest.approx(400 * st.norm.cdf(-2), abs=1e-4)
    assert h["skew"] == pytest.approx(st.skew(r), rel=1e-9)
    assert h["exkurt"] == pytest.approx(st.kurtosis(r), rel=1e-9)
    assert np.allclose(out["cdf"], st.norm.cdf([-2, -1, 0, 0.5, 1.96]), atol=2e-7)


# ---------------------------------------------------------------- Krypto und Rohstoffe (keine Zahlungen)
def test_gewichte_mit_krypto_und_rohstoffen():
    F = FIRMS[:2] + [{"t": "BTC-USD", "kind": "krypto", "mcap": None, "roe": None, "dy": 0},
                     {"t": "GC=F", "kind": "rohstoff", "mcap": None, "roe": None, "dy": 0}]
    j = js("weights", firms=F, own=[1, 1, 1, 1])
    p = PR.weights(F, [1, 1, 1, 1])
    for k in ("own", "eq", "mkt", "gew", "div"):
        assert np.allclose(j[k], p[k], atol=1e-12), k
    # Hand: lambda* und Markt nur aus den Aktien; Krypto und Gold 0 % (keine Zahlungen, kein Boersenwert)
    assert np.allclose(j["gew"], [1, 0, 0, 0]) and np.allclose(j["div"], [5 / 20, 15 / 20, 0, 0])
    assert np.allclose(j["mkt"], [2 / 3, 1 / 3, 0, 0])
    f = j["flags"]
    assert f["noPay"] == ["BTC-USD", "GC=F"] and f["mktNA"] == [] and f["gewNA"] == [] and f["divNA"] == []


def test_rueckblick_mit_krypto_gegen_python():
    rng = np.random.default_rng(33)
    A, B = _firm("A", rng, m0="2014-01", n=130), _firm("B", rng, m0="2014-01", n=130, fy_month=3)
    px = (300 * np.exp(np.cumsum(rng.normal(0.02, 0.2, 100)))).round(4).tolist()
    K = {"t": "BTC-USD", "kind": "krypto", "px": {"m0": "2016-03", "v": px}, "mcap": None, "pxNow": px[-1]}
    F = [A, B, K]
    o = {"firms": F, "own": [1, 1, 2], "reserve": 0.2, "costBp": 10, "rebMonth": 5, "lag": 4}
    j = js("backtest", o=o)
    _cmp(j, PR.backtest(F, own=[1, 1, 2], reserve=0.2, cost_bp=10))
    # Start begrenzt durch den Kursbeginn der Krypto (kein Jahresbericht noetig), nicht durch fehlende Berichte
    assert j["start"] == "2016-05" and j["flags"]["lim"] == ["BTC-USD"]
    assert "BTC-USD" not in j["flags"]["mktApprox"] and "BTC-USD" not in j["flags"]["gewZero"]


# ---------------------------------------------------------------- Markowitz, Kapitalmarktlinie, Wertpapierlinie
def _rmat(k=5, t=120, seed=11):
    rng = np.random.default_rng(seed)
    f = rng.normal(0.006, 0.04, t)                               # gemeinsamer Marktfaktor
    R = np.array([0.002 + 0.001 * i + (0.6 + 0.2 * i) * f + rng.normal(0, 0.03 + 0.01 * i, t) for i in range(k)])
    return R, f


def test_simplex_projektion_und_mvp_gegen_scipy():
    j = js("mv", op2="proj", v=[0.5, 0.8, -0.2])
    assert j == pytest.approx([0.35, 0.65, 0.0])
    R, _ = _rmat()
    j = js("mv", op2="mvp", R=R.tolist())
    w = np.array(j)
    assert w.min() >= 0 and w.sum() == pytest.approx(1, abs=1e-12)
    S = np.cov(R, ddof=1)
    ref = PR.mvp(R)
    assert w @ S @ w == pytest.approx(ref @ S @ ref, rel=1e-6)      # gleiche minimale Varianz
    assert np.abs(w - ref).max() < 2e-3


def test_tangentialportfolio_gegen_scipy():
    R, _ = _rmat(seed=5)
    rf = 0.002
    w = np.array(js("mv", op2="tan", R=R.tolist(), rf=rf))
    ref = PR.tangency(R, rf)
    mu, S = R.mean(axis=1), np.cov(R, ddof=1)
    sh = lambda x: (x @ mu - rf) / np.sqrt(x @ S @ x)          # noqa: E731
    assert w.min() >= 0 and w.sum() == pytest.approx(1, abs=1e-12)
    assert sh(w) >= sh(ref) - 1e-6                              # mindestens so gut wie scipy
    assert sh(w) >= sh(np.full(len(mu), 1 / len(mu)))          # besser als 1/N in der Stichprobe
    # alle Werte unter dem Zins: Minimum-Varianz
    w2 = np.array(js("mv", op2="tan", R=(R - 0.05).tolist(), rf=rf))
    assert np.abs(w2 - PR.mvp(R)).max() < 2e-3


def test_effizienzlinie_monoton_und_mit_mvp_tangente():
    R, _ = _rmat(k=6, seed=8)
    j = js("mv", op2="frontier", R=R.tolist(), rf=0.002)
    vol = [p["vol"] for p in j["pts"]]
    assert vol == sorted(vol) and len(j["pts"]) >= 10
    assert j["mvp"]["vol"] == pytest.approx(min(vol), rel=1e-6)
    # kein Punkt der Linie hat eine hoehere Sharpe Ratio (Monatsmittel, rf 0,2 %) als die Tangente
    sh = lambda p: (p["mean"] - 0.002) / p["sd"]                # noqa: E731
    assert sh(j["tan"]) >= max(sh(p) for p in j["pts"]) - 1e-6


def test_wertpapierlinie_gegen_numpy():
    R, f = _rmat(k=4, seed=3)
    rf = np.full(R.shape[1], 0.0025)
    rf[::7] = 0.002
    j = js("mv", op2="sml", R=R.tolist(), mkt=f.tolist(), rf=rf.tolist())
    ref = PR.sml(R, f, rf)
    assert j["n"] == R.shape[1] and j["mktEx"] == pytest.approx(ref["mktEx"]) and j["rf"] == pytest.approx(ref["rf"])
    for a, b in zip(j["items"], ref["items"]):
        for k in ("beta", "betaSe", "alpha", "alphaT", "ex"):
            assert a[k] == pytest.approx(b[k], rel=1e-9, abs=1e-12)
    # Zerlegung: Ueberrendite = Alpha + Beta x Marktueberrendite
    for a in j["items"]:
        assert a["ex"] == pytest.approx(a["alpha"] + a["beta"] * j["mktEx"], abs=1e-12)
    m = js("mv", op2="sml", R=[f.tolist()], mkt=f.tolist(), rf=rf.tolist())["items"][0]
    assert m["beta"] == pytest.approx(1) and m["alpha"] == pytest.approx(0, abs=1e-12)


def test_risikoloser_zins_nur_aus_dem_vormonat():
    t = ["2020-01-03", "2020-01-31", "2020-02-14", "2020-03-31", "2020-05-01"]
    y = [1.2, 1.5, 1.8, 0.1, 0.2]
    j = js("mv", op2="rf", t=t, y=y, months=["2020-01", "2020-02", "2020-03", "2020-04", "2020-05", "2020-06"])
    assert j[0] is None                                          # Dezember 2019 unbekannt
    assert j[1:] == pytest.approx([1.5 / 1200, 1.8 / 1200, 0.1 / 1200, 0.1 / 1200, 0.2 / 1200])


def test_markowitz_rueckblick_ohne_blick_in_die_zukunft():
    R, _ = _rmat(k=4, t=132, seed=9)
    rf = [0.002] * R.shape[1]
    own = [0.25] * 4
    a = js("mv", op2="bt", R=R.tolist(), rf=rf, own=own)
    R2 = R.copy()
    R2[:, 120:] = R2[:, 120:] * -3                               # ab Monat 120 alles anders
    b = js("mv", op2="bt", R=R2.tolist(), rf=rf, own=own)
    assert a["n"] == 72 and a["win"] == 60
    # die Monate 60..119 (Test) duerfen sich nicht aendern
    for k in ("mvp", "tan", "eq", "own"):
        assert a["series"][k][:60] == pytest.approx(b["series"][k][:60], abs=1e-12)
    # 1/N und eigene gleiche Gewichte sind dieselbe Strategie
    assert a["res"]["eq"]["cagr"] == pytest.approx(a["res"]["own"]["cagr"])
    # Handrechnung 1/N ohne Kosten: monatlich zurueckgesetzt = Mittel der Renditen
    c = js("mv", op2="bt", R=R.tolist(), rf=rf, own=own, cost=0)
    assert c["series"]["eq"] == pytest.approx(R[:, 60:].mean(axis=0).tolist(), abs=1e-12)
