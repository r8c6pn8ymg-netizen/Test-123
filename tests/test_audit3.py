"""Audit 3: Projekttests fuer Auswahl, Urteile, Kosten, Kennzeichnung und Vorwaertsprotokoll
(Vorab-Registrierung makro_ml/research/VORAB_REGISTRIERUNG_modellauswahl.md, Commit 7e59694).

Referenzen sind unabhaengige Implementierungen (statsmodels, scipy) und Handrechnungen - nicht die Projektfunktionen.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats
from statsmodels.stats.contingency_tables import mcnemar
from statsmodels.stats.multitest import multipletests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "makro_ml"))
import auswahl as A  # noqa: E402


def _woche(start="2005-01-07", end="2026-11-27"):
    return pd.date_range(start, end, freq="W-FRI").values.astype("datetime64[D]")


# ------------------------------------------------------------------ Teilstichprobe (R-Teilstichprobe, T8)
@pytest.mark.parametrize("h,s", [(10, 2), (35, 5), (300, 43), (7, 1), (14, 2), (15, 3)])
def test_schritt_ohne_ueberlappung(h, s):
    assert A.schritt(h) == s and 7 * s >= h and 7 * (s - 1) < h   # kleinste Schrittweite ohne Ueberlappung


def test_teilstichprobe_fest_ab_erster_prognose_und_ohne_ueberlappung():
    d = _woche()
    y = np.ones(len(d)); p = np.full(len(d), 0.6); n = np.zeros(len(d))
    for h in (10, 35, 300):
        r = A.bewerte(d, p, y, n, h, "auswahl")
        assert r["start"] == "2008-01-04"                                  # erste Prognose des Auswahlzeitraums
        elig = d[(d >= np.datetime64("2008-01-04")) & (d + np.timedelta64(h, "D") < np.datetime64("2022-01-01"))]
        assert r["n"] == len(elig[::A.schritt(h)])                         # jede s-te Prognose
        assert r["alle_n"] == len(elig)


# ------------------------------------------------------------------ T2: Auswahl sieht Ergebnisse ab 2022 nicht
def test_auswahl_unabhaengig_von_ergebnissen_ab_2022():
    rng = np.random.default_rng(1)
    d = _woche()
    p = rng.random(len(d)); y = (rng.random(len(d)) > 0.5).astype(float); n = (rng.random(len(d)) > 0.5).astype(float)
    for h in (10, 60, 300):
        a = A.bewerte(d, p, y, n, h, "auswahl")
        y2, n2, p2 = y.copy(), n.copy(), p.copy()
        spaet = d + np.timedelta64(h, "D") >= np.datetime64("2022-01-01")
        y2[spaet] = 1 - y2[spaet]; n2[spaet] = rng.random(spaet.sum()) > 0.5; p2[spaet] = rng.random(spaet.sum())
        b = A.bewerte(d, p2, y2, n2, h, "auswahl")
        assert a == b
        # Gegenprobe: der Nachtest sieht diese Faelle sehr wohl
        assert A.bewerte(d, p, y, n, h, "nachtest") != A.bewerte(d, p2, y2, n2, h, "nachtest")


def test_nachtest_fenster_grenzen():
    d = _woche()
    r = A.bewerte(d, np.full(len(d), .6), np.ones(len(d)), np.zeros(len(d)), 10, "nachtest")
    erste = d[d + np.timedelta64(10, "D") >= np.datetime64("2022-01-01")][0]
    assert r["start"] == str(erste)
    letzte = d[(d + np.timedelta64(10, "D")) <= np.datetime64("2026-11-28")][-1]
    assert r["alle_n"] == int(((d >= erste) & (d <= letzte)).sum())


# ------------------------------------------------------------------ Tests A/B und Doppelbedingung (R-Binom, R-McNemar, R-IU)
def test_test_a_gegen_scipy_und_hand():
    assert A.p_binom_groesser(9, 12) == pytest.approx(stats.binomtest(9, 12, 0.5, alternative="greater").pvalue, abs=1e-12)
    assert A.p_binom_groesser(3, 3) == pytest.approx(1 / 8, abs=1e-12)          # Hand: P(X >= 3 | n = 3) = 1/8
    assert A.p_binom_groesser(0, 0) == 1.0


def test_test_b_ist_einseitiger_exakter_mcnemar():
    # Hand: 10 Fenster, Modell trifft 8, naive 4; nur Modell (b) = 5, nur naiv (c) = 1
    pred = np.array([1, 1, 1, 1, 1, 1, 1, 1, 0, 0]); y = np.array([1, 1, 1, 1, 1, 1, 1, 1, 1, 1])
    naive = np.array([1, 1, 0, 0, 0, 0, 0, 1, 1, 0])
    r = A.doppeltest(pred, naive, y)
    assert (r["b"], r["c"], r["k"], r["n"]) == (5, 1, 8, 10)
    ref_zwei = mcnemar(np.array([[3, 5], [1, 1]]), exact=True).pvalue              # [[beide, nur Modell], [nur naiv, keiner]]
    assert ref_zwei == pytest.approx(stats.binomtest(5, 6, 0.5).pvalue, abs=1e-12)
    assert r["p_b"] == pytest.approx(stats.binomtest(5, 6, 0.5, alternative="greater").pvalue, abs=1e-12)
    assert r["p_b"] == pytest.approx(7 / 64, abs=1e-12)                             # Hand: (6 + 1) / 2^6
    assert r["p"] == max(r["p_a"], r["p_b"])


def test_doppelbedingung_nur_wenn_beide_erfuellt():
    y = np.ones(60)
    nur_a = A.doppeltest(np.ones(60), np.ones(60), y)              # trifft immer, die naive Regel aber auch
    nur_b = A.doppeltest(np.r_[np.ones(25), np.zeros(35)], np.zeros(60), y)  # besser als naiv, aber unter 50 %
    beide = A.doppeltest(np.ones(60), np.zeros(60), y)
    assert nur_a["p_a"] < 1e-6 and nur_a["p_b"] == 1.0 and nur_a["p"] == 1.0
    assert nur_b["p_b"] < 1e-6 and nur_b["p_a"] > 0.5 and nur_b["p"] > 0.5
    assert beide["p"] < 1e-6
    sel = A.auswahl([dict(asset="X", basis=k, h=10, **v) for k, v in (("A", nur_a), ("B", nur_b), ("AB", beide))])
    assert [m["basis"] for m in sel["belastbar"]] == ["AB"]


# ------------------------------------------------------------------ Mehrfachtests (R-BY, R-BH, R-Holm)
P6 = np.array([0.001, 0.008, 0.039, 0.041, 0.042, 0.06])


def test_by_bh_holm_gegen_statsmodels_und_hand():
    rej, adj = A.by(P6, 0.10)
    r2 = multipletests(P6, 0.10, method="fdr_by")
    assert (rej == r2[0]).all() and np.allclose(adj, r2[1], atol=1e-12)
    c = sum(1 / i for i in range(1, 7))                       # Hand: Schwellen k * q / (m * c)
    assert rej.sum() == max(k for k in range(1, 7) if np.sort(P6)[k - 1] <= k * 0.10 / (6 * c)) == 2
    rej, adj = A.bh(P6, 0.10)
    r2 = multipletests(P6, 0.10, method="fdr_bh")
    assert (rej == r2[0]).all() and np.allclose(adj, r2[1], atol=1e-12) and rej.sum() == 6
    p4 = np.array([0.01, 0.04, 0.03, 0.005])
    assert np.allclose(A.holm(p4), multipletests(p4, 0.05, method="holm")[1], atol=1e-12)
    assert np.allclose(A.holm(p4), [0.03, 0.06, 0.06, 0.02])   # Hand: 4*0,005; 3*0,01; max(2*0,03, ..); max(0,04, ..)
    rng = np.random.default_rng(3)
    for _ in range(50):
        p = rng.random(40) ** 3
        for f, m in ((A.by, "fdr_by"), (A.bh, "fdr_bh")):
            assert np.allclose(f(p, 0.1)[1], multipletests(p, 0.1, method=m)[1], atol=1e-12)
        assert np.allclose(A.holm(p), multipletests(p, 0.05, method="holm")[1], atol=1e-12)


# ------------------------------------------------------------------ T4/T5: Rauschen vs. echtes Signal
def _sim(signal: float, n_mod: int, seed: int):
    rng = np.random.default_rng(seed)
    d = _woche()
    out = []
    for i in range(n_mod):
        y = (rng.random(len(d)) > 0.5).astype(float)
        naive = np.ones(len(d))
        p = np.where(rng.random(len(d)) < 0.5 + signal, y, 1 - y) * 0.2 + 0.4   # trifft mit Wahrscheinlichkeit 0,5 + signal
        out.append(dict(asset="X", basis=f"B{i}", h=10, **A.bewerte(d, p, y, naive, 10, "auswahl")))
    return A.auswahl(out)


def test_reines_rauschen_liefert_kein_belastbares_signal():
    assert len(_sim(0.0, 200, 11)["belastbar"]) == 0


def test_echtes_signal_wird_erkannt():
    sel = _sim(0.15, 20, 12)
    assert len(sel["belastbar"]) >= 18


# ------------------------------------------------------------------ Nachtest-Urteil
def test_nachtest_bonferroni_je_waehrung_und_holm():
    u = A.nachtest_urteil({"EUR": [0.001, 0.2], "JPY": [0.04], "GBP": []})
    assert "GBP" not in u
    assert u["EUR"]["p_w"] == pytest.approx(0.002) and u["JPY"]["p_w"] == pytest.approx(0.04)
    assert u["EUR"]["p_holm"] == pytest.approx(0.004) and u["JPY"]["p_holm"] == pytest.approx(0.04)
    assert u["EUR"]["urteil"].startswith("im Nachtest signifikant") and "nicht unabhängig" in u["EUR"]["urteil"]
    assert A.nachtest_urteil({"EUR": [0.03, 0.04]})["EUR"]["urteil"] == "nicht statistisch nachgewiesen"


# ------------------------------------------------------------------ Vorwaertsprotokoll (R-Protokoll)
def test_vorwaerts_nur_anhaengen_und_manipulation_erkannt():
    kurse = {"EUR": pd.Series([1.0, 1.1, 1.2], index=pd.to_datetime(["2026-12-04", "2026-12-11", "2026-12-18"]))}
    prog = [dict(asset="EUR", basis="CPI-Diff", h=10, prob_raw=0.6, prob=0.51, pred="Neutral", naive=0.0,
                 d="2026-12-04", px=1.0)]
    log = A.anhaengen([], A.vorwaerts_neue([], pd.Timestamp("2026-12-04"), prog, kurse, start=True))
    assert [e["art"] for e in log] == ["start", "prognose"] and A.kette_pruefen(log)[0]
    # noch einmal am selben Freitag -> keine doppelte Prognose
    assert A.vorwaerts_neue(log, pd.Timestamp("2026-12-04"), prog, kurse) == []
    log2 = A.anhaengen(log, A.vorwaerts_neue(log, pd.Timestamp("2026-12-16"), prog, kurse))
    erg = [e for e in log2 if e["art"] == "ergebnis"]
    assert len(erg) == 1 and erg[0]["y"] == 1.0 and erg[0]["treffer"] == 1.0 and erg[0]["treffer_naiv"] == 0.0
    assert log2[:len(log)] == log                                     # alte Eintraege unveraendert
    falsch = json.loads(json.dumps(log2)); falsch[1]["prob"] = 0.9   # rueckwirkend geaendert
    assert not A.kette_pruefen(falsch)[0]
    with pytest.raises(ValueError):
        A.anhaengen(falsch, [])
    with pytest.raises(ValueError):                                  # abgeschnitten (fehlende Eintraege)
        A.anhaengen(log2[:2], [], anker_alt=A.anker(log2))
    leer = A.vorwaerts_neue([], pd.Timestamp("2026-12-04"), [], kurse)
    assert leer == [dict(art="keine", tag="2026-12-04", text="0 belastbare Modelle")]


def test_vorwaerts_auswertung_erst_ab_30_fenstern_und_zusammenfassung():
    tage = pd.date_range("2026-12-04", periods=900, freq="D")
    rng = np.random.default_rng(7)
    kurse = {"EUR": pd.Series(np.cumprod(1 + rng.normal(0, 0.01, len(tage))), index=tage)}
    start = pd.Timestamp("2026-12-03")                               # Donnerstag: Start ohne Freitagseintrag
    log, gesehen = A.anhaengen([], A.vorwaerts_neue([], start, [], kurse, start=True)), []
    for fr in [d for d in tage if d.weekday() == 4][:70]:
        prog = [dict(asset="EUR", basis="CPI-Diff", h=10, prob_raw=0.6, prob=0.53, pred="Bullish", naive=0.0,
                     d=str(fr.date()), px=float(kurse["EUR"][fr]))]
        alt = list(log)
        log = A.anhaengen(log, A.vorwaerts_neue(log, fr, prog, kurse), A.anker(log))
        assert log[:len(alt)] == alt and A.kette_pruefen(log)[0]       # nur angehaengt, Kette intakt
        gesehen += A.vorwaerts_auswertung(log)["modelle"]          # leer, bis das erste Ergebnis feststeht
    fenster = [m["fenster"] for m in gesehen]
    assert fenster == sorted(fenster) and fenster[-1] >= 30
    for m in gesehen:                                               # vor 30 Fenstern keine Aussage, danach Doppeltest + BY
        if m["fenster"] < 30:
            assert m["status"] == "läuft – noch keine Aussage" and "p" not in m
        else:
            assert "p" in m and "p_by" in m and m["status"] in ("belastbar", "nicht statistisch nachgewiesen")
            assert m["p"] == max(m["p_a"], m["p_b"]) and m["n"] == m["fenster"]
    z = A.vorwaerts_auswertung(log)
    assert z["mindestfenster"] == 30 and z["kette"] == "ok" and z["eintraege"] == len(log) and z["start"] == "2026-12-03"
    assert z["prognosen"] == 70 and z["freitage"] == 70 and z["letzter_hash"] == log[-1]["hash"] and len(z["letzte"]) == 8
    falsch = json.loads(json.dumps(log)); falsch[3]["px"] = 9.9
    assert A.vorwaerts_auswertung(falsch)["kette"] != "ok"          # Manipulation wird angezeigt
    leer = A.vorwaerts_auswertung(A.anhaengen([], A.vorwaerts_neue([], tage[0], [], kurse, start=True)))
    assert leer["modelle"] == [] and leer["eintraege"] == 2 and leer["kette"] == "ok"          # Freitag: start + "keine"
    assert [e["art"] for e in leer["letzte"]] == ["start", "keine"] and leer["freitage"] == 1 and leer["prognosen"] == 0


# ------------------------------------------------------------------ Ensemble mit Kosten (R-Kosten, R-NW)
def test_ensemble_kosten_handrechnung_und_newey_west():
    import pipeline as P
    import statsmodels.api as sm
    idx = pd.date_range("2020-01-03", periods=80, freq="W-FRI")
    rng = np.random.default_rng(5)
    hst = pd.Series(np.where(np.arange(80) % 10 < 6, 0.7, 0.3), index=idx)   # Positionswechsel alle paar Wochen
    price = pd.Series(np.cumprod(1 + rng.normal(0, 0.01, 80)), index=idx)
    g = P.ensemble_backtest([("A", hst)], price, cost_bp=0)
    n = P.ensemble_backtest([("A", hst)], price, cost_bp=5)
    pos = np.sign(hst - 0.5)
    ret = (price.shift(-1) / price - 1)
    turn = pos.diff().abs(); turn.iloc[0] = 1.0
    net = (pos * ret - turn * 5e-4).dropna()
    gross = (pos * ret).dropna()
    ann = lambda r: round(r.mean() * 52 * 100, 1)  # noqa: E731
    assert n["periods"]["2018–2021"]["ret"] == ann(net[net.index < "2022"])       # Handrechnung netto
    assert g["periods"]["2018–2021"] == g["gross"]["2018–2021"]                    # 0 Bp = brutto
    assert n["gross"]["2018–2021"] == g["periods"]["2018–2021"]
    assert n["periods"]["2018–2021"]["ret"] <= n["gross"]["2018–2021"]["ret"]
    r = net[net.index < "2022"]
    t_ref = sm.OLS(r.values, np.ones(len(r))).fit(cov_type="HAC", cov_kwds={"maxlags": 4, "use_correction": False}).tvalues[0]
    assert n["periods"]["2018–2021"]["t_nw"] == pytest.approx(round(float(t_ref), 2), abs=0.011)
    assert gross.index.equals(net.index)


# ------------------------------------------------------------------ Ausgabe der Pipeline (F1, M1, M4) – nach einem Lauf
def _ausgabe(mode):
    f = ROOT / "makro_ml" / "output" / f"data_{mode}.json"
    if not f.exists():
        pytest.skip("Pipeline-Ausgabe fehlt")
    d = json.loads(f.read_text())
    if "auswahl" not in d:
        pytest.skip("Ausgabe vor Audit 3")
    return d


@pytest.mark.parametrize("mode", ["fred", "alfred", "andere"])
def test_ausgabe_etikett_aus_kalibrierter_wahrscheinlichkeit(mode):
    d = _ausgabe(mode)
    rows = d["models"] + [dict(zip(d["forschung"]["felder"], r)) for r in d["forschung"]["rows"]]
    for m in d["models"]:
        want = "Bullish" if m["prob"] >= 0.52 else "Bearish" if m["prob"] <= 0.48 else "Neutral"
        assert m["pred"] == want, m
    assert all(m.get("tier") == "belastbar" for m in d["models"])
    # Ansicht "Alle Kandidaten": auch nicht belastbare Kandidaten tragen das Etikett nach DERSELBEN Regel aus der
    # kalibrierten Wahrscheinlichkeit; die unkalibrierte Roh-Richtung bleibt daneben erhalten
    for r in rows[len(d["models"]):]:
        assert r["dir_raw"] in ("steigt", "fällt")
        want = "Bullish" if r["prob"] >= 0.52 else "Bearish" if r["prob"] <= 0.48 else "Neutral"
        assert r["pred"] == want, r
    assert "p_hh" in d["forschung"]["felder"] and all("p_hh" in m for m in d["models"])     # HH nur als Information


@pytest.mark.parametrize("mode", ["fred", "alfred", "andere"])
def test_ausgabe_alle_kandidaten_vollstaendig_und_unveraendert(mode):
    """Ansicht "Alle Kandidaten": jeder echte Kandidat genau einmal (eingefrorene in models, alle uebrigen in forschung),
    Statistik identisch zur Pruefregel, alle uebrigen nicht belastbar, Zusatzangaben in gueltigen Grenzen."""
    d = _ausgabe(mode)
    F = d["forschung"]
    for f in ("p_a", "p_b", "n_sel", "da_alle", "da1", "da2", "nt_n", "nt_da", "nt_p", "plac_da", "plac_anteil", "plac_n",
              "p_voll", "stufe_alt", "top50"):
        assert f in F["felder"], f
    rows = [dict(zip(F["felder"], r)) for r in F["rows"]]
    keys = [A.schluessel(r) for r in rows] + [A.schluessel(m) for m in d["models"]]
    assert len(keys) == len(set(keys))
    assert len(keys) == sum(c["n"] for c in d["candidates"].values())           # nichts fehlt, nichts doppelt
    for a in d["assets"]:
        assert sum(r["asset"] == a for r in rows) + sum(m["asset"] == a for m in d["models"]) == d["candidates"][a]["n"]
    fr = A.lade_eingefroren(A.DATEI_EINGEFROREN_ANDERE if mode == "andere" else A.DATEI_EINGEFROREN)
    frozen = {A.schluessel(m) for m in fr["belastbar"]} if fr else set()
    assert not ({A.schluessel(r) for r in rows} & frozen)                       # Forschungsliste = nicht belastbar
    for r in rows:
        assert r["p_sel"] == pytest.approx(max(r["p_a"], r["p_b"]), rel=1e-2)   # Doppelbedingung: p = max(p_a, p_b)
        assert r["p_by"] >= r["p_sel"] * (1 - 1e-2) and r["p_by"] <= 1
        assert 0 <= r["plac_anteil"] <= 100 and r["plac_n"] == 12
        assert r["nt_n"] >= 0 and (r["nt_da"] is None) == (r["nt_n"] == 0)
        assert 0 <= r["da1"] <= 100 and 0 <= r["da2"] <= 100
    if d["auswahl"]["n_belastbar"] == 0:                                       # offizielle Auswahl bleibt leer
        assert d["models"] == [] and d["history"] == {}
        assert all(v["backtest"] is None for v in d["validation"].values())
    assert set(d["history_alle"]) == set(d["assets"])
    assert all(v["backtest_alle"] is not None for v in d["validation"].values())


@pytest.mark.parametrize("mode", ["fred", "alfred", "andere"])
def test_ausgabe_top50_wie_frueher(mode):
    """Ansicht "Top 50 je Waehrung": hoechstens 50 je Waehrung, nur Kandidaten mit frueherer Stufe A/B, Rang 1..n
    in der frueheren Reihenfolge (A vor B, dann DA absteigend, dann p), und kein uebergangener Kandidat waere besser."""
    d = _ausgabe(mode)
    F = d["forschung"]
    rows = [dict(zip(F["felder"], r)) for r in F["rows"]]
    key = lambda r: (r["stufe_alt"], -r["da_alle"], r["p_voll"])
    for a in d["assets"]:
        pool = [r for r in rows if r["asset"] == a and r["stufe_alt"]]
        top = sorted([r for r in rows if r["asset"] == a and r["top50"]], key=lambda r: r["top50"])
        assert len(top) == min(50, len(pool))
        assert [r["top50"] for r in top] == list(range(1, len(top) + 1))
        assert all(r["stufe_alt"] in ("A", "B") for r in top)
        assert [key(r) for r in top] == sorted(key(r) for r in top)
        rest = [r for r in pool if not r["top50"]]
        if top and rest:
            assert min(key(r) for r in rest) >= key(top[-1])
    for r in rows:                                   # Stufe nachrechnen (Grenzfaelle durch Rundung ausgenommen)
        if r["stufe_alt"] == "A":
            assert r["da_alle"] >= 52.9 and r["p_voll"] <= 0.05 and r["da_alle"] - r["naive_alle"] >= 1.9
    assert set(d["history_top50"]) <= set(d["assets"])
    assert all(("backtest_top50" in v) for v in d["validation"].values())


@pytest.mark.parametrize("mode", ["fred", "alfred", "andere"])
def test_ausgabe_hauptanzeige_nur_eingefrorene_modelle(mode):
    d = _ausgabe(mode)
    fr = A.lade_eingefroren(A.DATEI_EINGEFROREN_ANDERE if mode == "andere" else A.DATEI_EINGEFROREN)
    keys = {A.schluessel(m) for m in fr["belastbar"]} if fr else set()
    assert {A.schluessel(m) for m in d["models"]} <= keys
    reg = fr["registrierung"] if (mode == "andere" and fr) else A.REG_COMMIT
    assert d["auswahl"]["registrierung"] == reg and d["auswahl"]["korrektur"] == "Benjamini-Yekutieli"
    if fr:
        assert d["auswahl"]["familie_eingefroren"] == fr["familie"]
    for v in d["validation"].values():
        if v["n_modelle"] == 0:
            assert v["urteil"] is None and v["backtest"] is None
    for v in d["realitaet"].values():
        assert v["urteil"] in ("Hinweis: über Zufall (Testannahmen nicht geprüft – kein Nachweis)", "nicht von Zufall unterscheidbar")
        assert (v["p_holm"] < 0.05) == v["urteil"].startswith("Hinweis")


def test_ausgabe_kennzeichnung_datenstand():
    d = _ausgabe("alfred")
    import pipeline as P
    for bid, b in d["bases"].items():
        assert b["vintage"] == ("echtzeit" if bid in P.ALFRED_SERIES else "aktueller Datenstand"), bid
    assert all(b["vintage"] == "aktueller Datenstand" for b in _ausgabe("fred")["bases"].values())


def test_rueckgriff_wird_protokolliert_werte_bleiben(tmp_path, monkeypatch):
    import data_sources as ds
    monkeypatch.setattr(ds, "CACHE", tmp_path)
    (tmp_path / "fred_TEST.csv").write_text("observation_date,TEST\n2026-01-01,1.5\n2026-02-01,2.5\n")
    import os
    import time
    old = time.time() - 3 * 86400
    os.utime(tmp_path / "fred_TEST.csv", (old, old))
    monkeypatch.setattr(ds, "_download", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    ds.FALLBACKS.clear()
    s = ds.fred("TEST", refresh=False)
    assert list(s.values) == [1.5, 2.5]                                  # Wert unveraendert aus dem Cache
    assert "fred_TEST.csv" in ds.FALLBACKS and "nicht erreichbar" in ds.FALLBACKS["fred_TEST.csv"]["grund"]
    ds.FALLBACKS.clear()


def test_vorab_registrierung_unveraendert_seit_commit():
    import subprocess
    r = subprocess.run(["git", "-C", str(ROOT), "diff", "--quiet", A.REG_COMMIT, "--", A.REG_DATEI], capture_output=True)
    if r.returncode not in (0, 1):
        pytest.skip("Git-Historie nicht verfügbar")
    assert r.returncode == 0, "Vorab-Registrierung wurde nach dem Registrierungs-Commit verändert"
    assert math.isclose(A.Q, 0.10) and A.ALPHA == 0.05 and str(A.AUSWAHL_START) == "2008-01-04"


def test_alfred_rueckgriff_nur_fuer_neueste_datenstaende(tmp_path, monkeypatch):
    """Alte, bei ALFRED nicht vorhandene Datenstaende sind kein Rueckgriff (sonst taeglich falscher Hinweis)."""
    import data_sources as ds
    monkeypatch.setattr(ds, "CACHE", tmp_path)
    monkeypatch.setattr(ds.time, "sleep", lambda *_: None)
    have = pd.DataFrame({"2026-10-31": [1.0], "2026-11-26": [1.1]}, index=pd.to_datetime(["2026-09-01"]))
    have.index.name = "observation_date"
    have.to_csv(tmp_path / "alfred_TEST.csv")
    monkeypatch.setattr(ds, "_download", lambda *a, **k: (_ for _ in ()).throw(OSError("kein Datenstand")))
    ds.FALLBACKS.clear()
    ds.alfred_vintages("TEST", [pd.Timestamp("2000-01-31"), pd.Timestamp("2026-10-31"), pd.Timestamp("2026-11-26")])
    assert ds.FALLBACKS == {}                                          # nur ein alter, nie vorhandener Stand fehlt
    ds.alfred_vintages("TEST", [pd.Timestamp("2026-10-31"), pd.Timestamp("2026-11-30")])
    assert "alfred_TEST.csv" in ds.FALLBACKS                           # der neueste Stand fehlt -> Hinweis
    ds.FALLBACKS.clear()


# ------------------------------------------------------------------ R-HH: Hansen-Hodrick nur Zusatzinformation
def test_hansen_hodrick_gegen_statsmodels_und_hand():
    import statsmodels.api as sm
    rng = np.random.default_rng(9)
    for h in (10, 35, 120):
        hit = (rng.random(400) < 0.53).astype(float)
        t, p = A.hansen_hodrick(hit, h)
        L = A.schritt(h) - 1
        r = sm.OLS(hit - 0.5, np.ones(len(hit))).fit(cov_type="HAC", cov_kwds={"maxlags": L, "kernel": "uniform", "use_correction": False})
        assert t == pytest.approx(float(r.tvalues[0]), abs=1e-9)
        assert p == pytest.approx(float(stats.norm.sf(r.tvalues[0])), abs=1e-9)
    # Hand: 5 Werte, h = 10 -> L = 1; Treffer 1,1,0,1,1: Mittel 0,8; c = (.2,.2,-.8,.2,.2)
    t, _ = A.hansen_hodrick(np.array([1, 1, 0, 1, 1.]), 10)
    v = (4 * 0.04 + 0.64) / 5 + 2 * ((0.04 - 0.16 - 0.16 + 0.04) / 5)   # gamma0 + 2*gamma1
    assert t == pytest.approx(0.3 / math.sqrt(v / 5), abs=1e-12)
    assert A.hansen_hodrick(np.array([1.0]), 10) == (None, None)


def test_hansen_hodrick_entscheidet_nicht():
    d = _woche()
    rng = np.random.default_rng(4)
    fam = []
    for i in range(30):
        y = (rng.random(len(d)) > 0.5).astype(float)
        fam.append(dict(asset="X", basis=f"B{i}", h=30, **A.bewerte(d, rng.random(len(d)), y, np.ones(len(d)), 30, "auswahl")))
    a = A.auswahl(fam)
    fam2 = [dict(k, hh_p=0.0, hh_t=99.0) for k in fam]                # HH-Werte beliebig verfaelscht
    b = A.auswahl(fam2)
    assert a["belastbar"] == b["belastbar"] and np.allclose(a["p_by"], b["p_by"])


# ------------------------------------------------------------------ Familie 2 "Andere Modelle" (Registrierung 02.12.2026)
def test_andere_registrierung_unveraendert_seit_einfrieren():
    import hashlib
    fr = A.lade_eingefroren(A.DATEI_EINGEFROREN_ANDERE)
    if not fr:
        pytest.skip("Familie 2 noch nicht eingefroren")
    sha = hashlib.sha256(A.REG_DATEI_ANDERE.read_bytes()).hexdigest()
    assert fr["registrierung"] == "sha256:" + sha, "Vorab-Registrierung der anderen Modelle nach dem Einfrieren geändert"
    assert fr["korrektur"] == "Benjamini-Yekutieli" and math.isclose(fr["q"], A.Q) and fr["test"] == A.TESTNAME


def test_andere_nur_registrierte_basen_und_keine_ueberschneidung():
    import pipeline as P
    d = _ausgabe("andere")
    reg = {b[0] for b in P.ANDERE_US} | {"CLI-US", "RETAIL-Diff", "CCI-Diff", "CLI-Diff"}
    echte = {k for k, v in d["bases"].items() if v["group"] != "Zufall"}
    assert echte <= reg, echte - reg
    haupt = _ausgabe("alfred")
    assert not (echte & set(haupt["bases"])), "Basis doppelt in beiden Familien"
    text = A.REG_DATEI_ANDERE.read_text(encoding="utf-8")
    for b in reg:
        assert f"| {b} |" in text, f"{b} fehlt in der Registrierung"
    for bid, _, sid, _how, lag, _, alf in P.ANDERE_US:   # Frist und Datenstand wie registriert
        zeile = next(z for z in text.splitlines() if z.startswith(f"| {bid} |"))
        assert f"| {lag} |" in zeile and ("ALFRED" in zeile) == alf and sid in zeile
