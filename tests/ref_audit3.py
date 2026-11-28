"""Audit 3: unabhaengige Referenzpruefungen - importiert KEIN Projektmodul (nur numpy, pandas, scipy, statsmodels,
Standardbibliothek). Verglichen wird nur mit Dateien, die das Projekt geschrieben hat (eingefrorene Auswahl, Ausgabe-JSON,
Rohtabelle der Modellrechnung). Aufruf: python3 -m pytest tests/ref_audit3.py -q
Rohtabelle (Pickle mit cal_d, cal_p, cal_y, cal_n je Modell): Umgebungsvariable AUDIT3_ROHTABELLE.
"""
import ast
import json
import math
import os
import pickle
from pathlib import Path

import numpy as np
import pytest
from scipy.stats import binomtest
from statsmodels.stats.contingency_tables import mcnemar
from statsmodels.stats.multitest import multipletests

ROOT = Path(__file__).resolve().parents[1]
ERLAUBT = {"ast", "json", "math", "os", "pickle", "pathlib", "numpy", "pytest", "scipy", "statsmodels"}
START, GRENZE, EINFRIER = np.datetime64("2008-01-04"), np.datetime64("2022-01-01"), np.datetime64("2026-11-28")


def test_keine_projektimporte():
    baum = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    mods = set()
    for n in ast.walk(baum):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            mods.add((n.module or "").split(".")[0])
    assert mods <= ERLAUBT, mods - ERLAUBT


# ------------------------------------------------------------------ eigene Nachrechnung der Pruefregel
def _fenster(d, h, art):
    d = np.asarray(d).astype("datetime64[D]")
    z = d + np.timedelta64(int(h), "D")
    if art == "auswahl":
        return (d >= START) & (z < GRENZE)
    return (z >= GRENZE) & (z <= EINFRIER)


def _p_modell(r, h, art):
    m = _fenster(r["cal_d"], h, art) & ~np.isnan(np.asarray(r["cal_n"], float))
    i = np.flatnonzero(m)[::math.ceil(h / 7)]
    pred = (np.asarray(r["cal_p"])[i] > 0.5)
    y = np.asarray(r["cal_y"])[i] == 1
    nv = np.asarray(r["cal_n"])[i] == 1
    hm, hn = pred == y, nv == y
    pa = binomtest(int(hm.sum()), len(i), 0.5, alternative="greater").pvalue if len(i) else 1.0
    b, c = int((hm & ~hn).sum()), int((~hm & hn).sum())
    if b + c:
        zwei = mcnemar(np.array([[0, b], [c, 0]]), exact=True).pvalue          # exakter McNemar (zweiseitig) als Kontrolle
        einseitig = binomtest(b, b + c, 0.5, alternative="greater").pvalue
        assert zwei == pytest.approx(min(1.0, 2 * min(einseitig, binomtest(b, b + c, 0.5, alternative="less").pvalue)), abs=1e-12)
        pb = einseitig
    else:
        pb = 1.0
    return max(pa, pb)


@pytest.fixture(scope="module")
def roh():
    f = os.environ.get("AUDIT3_ROHTABELLE")
    if not f or not Path(f).exists():
        pytest.skip("Rohtabelle nicht angegeben (AUDIT3_ROHTABELLE)")
    return pickle.loads(Path(f).read_bytes())


@pytest.fixture(scope="module")
def eingefroren():
    f = ROOT / "makro_ml" / "research" / "auswahl_eingefroren.json"
    if not f.exists():
        pytest.skip("Auswahl noch nicht eingefroren")
    return json.loads(f.read_text(encoding="utf-8"))


def test_auswahl_unabhaengig_nachgerechnet(roh, eingefroren):
    keys, ps = [], []
    for (mode, asset, basis, h), r in roh.items():
        if mode != "alfred" or r is None or r["group"] == "Zufall":
            continue
        keys.append((asset, basis, int(h)))
        ps.append(_p_modell(r, h, "auswahl"))
    rej, adj, _, _ = multipletests(np.array(ps), 0.10, method="fdr_by")
    mine = {k for k, x in zip(keys, rej) if x}
    theirs = {(m["asset"], m["basis"], int(m["h"])) for m in eingefroren["belastbar"]}
    assert len(keys) == eingefroren["familie"]
    assert mine == theirs
    for m in eingefroren["belastbar"]:
        i = keys.index((m["asset"], m["basis"], int(m["h"])))
        assert m["p"] == pytest.approx(ps[i], rel=1e-9) and m["p_by"] == pytest.approx(adj[i], rel=1e-9)


def test_zufallskontrolle_unabhaengig(roh, eingefroren):
    ps = [_p_modell(r, h, "auswahl") for (mode, _, _, h), r in roh.items()
          if mode == "alfred" and r is not None and r["group"] == "Zufall"]
    rej = multipletests(np.array(ps), 0.10, method="fdr_by")[0]
    assert len(ps) == eingefroren["zufallskontrolle"]["familie"]
    assert int(rej.sum()) == eingefroren["zufallskontrolle"]["belastbar"]


def test_nachtest_unabhaengig(roh, eingefroren):
    f = ROOT / "makro_ml" / "output" / "data_alfred.json"
    if not f.exists():
        pytest.skip("Ausgabe fehlt")
    d = json.loads(f.read_text(encoding="utf-8"))
    for m in d["auswahl"]["nachtest_modelle"]:
        r = roh[("alfred", m["asset"], m["basis"], m["h"])]
        assert m["p"] == pytest.approx(_p_modell(r, m["h"], "nachtest"), rel=1e-9)
    je = {}
    for m in d["auswahl"]["nachtest_modelle"]:
        je.setdefault(m["asset"], []).append(m["p"])
    cur = sorted(je)
    pw = [min(1.0, len(je[c]) * min(je[c])) for c in cur]
    adj = multipletests(np.array(pw), 0.05, method="holm")[1] if pw else []
    for c, a in zip(cur, adj):
        u = d["validation"][c]["urteil"]
        assert u["p_holm"] == pytest.approx(a, rel=1e-9)
        assert u["urteil"].startswith("im Nachtest signifikant") == (a < 0.05)


@pytest.mark.parametrize("mode", ["fred", "alfred"])
def test_etiketten_aus_der_datei_neu_berechnet(mode):
    f = ROOT / "makro_ml" / "output" / f"data_{mode}.json"
    if not f.exists():
        pytest.skip("Ausgabe fehlt")
    d = json.loads(f.read_text(encoding="utf-8"))
    if "auswahl" not in d:
        pytest.skip("Ausgabe vor Audit 3")
    for m in d["models"]:
        assert m["pred"] == ("Bullish" if m["prob"] >= 0.52 else "Bearish" if m["prob"] <= 0.48 else "Neutral")


# ------------------------------------------------------------------ R-Groesse: Fehlerquote unter Abhaengigkeit (fest)
def _lauf(rng, h, drift, run, nw=730):
    om = 0.0065 ** 2 * (1 - 0.08 - 0.90)
    n = nw * 7 + h + 2100
    z = rng.standard_t(5, n) / math.sqrt(5 / 3)
    r = np.empty(n); v = om / 0.02
    for i in range(n):
        if i:
            v = om + 0.08 * r[i - 1] ** 2 + 0.90 * v
        r[i] = math.sqrt(v) * z[i]
    lp = np.concatenate([[0], np.cumsum(r + drift / 252)])
    t = 260 * 7 + np.arange(nw) * 7
    y = lp[t + h] - lp[t] > 0
    sw = rng.random(nw) < 1 / run
    pred = np.empty(nw, bool); pred[0] = rng.random() < .5
    for i in range(1, nw):
        pred[i] = (not pred[i - 1]) if sw[i] else pred[i - 1]
    naive = np.empty(nw, bool)
    for k in range(0, nw, 26):
        past = np.arange(t[k] - 260 * 7, t[k] - h, 7)
        naive[k:k + 26] = np.mean(lp[past + h] - lp[past] > 0) > 0.5
    i = np.arange(0, nw, math.ceil(h / 7))
    hm, hn = (pred == y)[i], (naive == y)[i]
    pa = binomtest(int(hm.sum()), len(i), 0.5, alternative="greater").pvalue
    b, c = int((hm & ~hn).sum()), int((~hm & hn).sum())
    pb = binomtest(b, b + c, 0.5, alternative="greater").pvalue if b + c else 1.0
    return max(pa, pb)


@pytest.mark.parametrize("h", [10, 60, 300])
@pytest.mark.parametrize("drift,run", [(0.0, 40), (0.03, 229)])
def test_fehlerquote_doppelbedingung_unter_abhaengigkeit(h, drift, run):
    rng = np.random.default_rng(20261128 + h)
    ps = np.array([_lauf(rng, h, drift, run) for _ in range(600)])
    assert (ps < 0.05).mean() <= 0.05
