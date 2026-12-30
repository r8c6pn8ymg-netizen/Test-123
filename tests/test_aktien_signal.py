"""Selbsttests fuer die Kauf-/Verkaufs-Einordnung (makro_ml/aktien_signal.py): zeitpunktgenaue Daten (kein Blick in
die Zukunft), Rechenweg der Rueckblick-Portfolios und Kennzahlen, Richtung der Standardschwellen. Nur synthetische
Daten, kein Netz."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import aktien_signal as a  # noqa: E402


def _firma(t="AAA", n=60, m0="2015-01", px=None, extra=None):
    px = px if px is not None else [10.0 * (1.01 ** i) for i in range(n)]
    m = {"pe": {"m0": m0, "v": [20.0] * n}, "dy": {"m0": m0, "v": [2.4] * n},
         "roe": {"d": ["2015-12-31", "2016-12-31", "2017-12-31", "2018-12-31"], "v": [10.0, 12.0, 14.0, 16.0]},
         "shares": {"d": ["2014-12-31", "2015-12-31", "2016-12-31", "2017-12-31", "2018-12-31"], "v": [100.0, 98, 96, 94, 92]}}
    m.update(extra or {})
    return {"t": t, "x": ["SPX"], "m": m, "fv": {"px": {"m0": m0, "v": px}, "gz": {"m0": m0, "v": [p * 2 for p in px]}}}


def test_jahreszahlen_erst_nach_verzug_bekannt():
    s = a._bekannt_ab({"d": ["2020-12-31", "2021-12-31"], "v": [1.0, 2.0]})
    assert list(s.index.astype(str)) == ["2021-04", "2022-04"]          # 4 Monate nach Periodenende
    p = a.firma_panel(_firma())
    roe = p["roe"]
    assert np.isnan(roe[pd.Period("2016-03", "M")])                    # Jahr 2015 noch nicht veroeffentlicht
    assert roe[pd.Period("2016-04", "M")] == 10.0 and roe[pd.Period("2017-03", "M")] == 10.0
    assert roe[pd.Period("2017-04", "M")] == 12.0


def test_kein_blick_in_die_zukunft():
    """Spaetere Kurse und Berichte duerfen keinen frueheren Kennzahlwert aendern; nur die Rendite des Monats nutzt den
    Kurs des Folgemonats."""
    base = _firma()
    p1 = a.firma_panel(base)
    px2 = list(base["fv"]["px"]["v"])
    px2[40:] = [x * 3 for x in px2[40:]]
    alt = _firma(px=px2, extra={"roe": {"d": ["2015-12-31", "2016-12-31", "2017-12-31", "2018-12-31"], "v": [10.0, 12.0, 14.0, 99.0]}})
    p2 = a.firma_panel(alt)
    cut = p1.index[39]
    spalten = [c for c in p1.columns if c not in ("ret", "ret12", "px", "fv_gz", "mcap")]
    pd.testing.assert_frame_equal(p1.loc[:cut, spalten], p2.loc[:cut, spalten])
    # Monatsrendite = Kurs Folgemonat / Kurs - 1 + Dividendenrendite / 12
    assert p1["ret"].iloc[0] == pytest.approx(0.01 + 2.4 / 1200)
    assert np.isnan(p1["ret"].iloc[-1])                                  # letzter Monat: Zukunft unbekannt
    # Momentum: 12 Monate bis Vormonat (der laufende Monat zaehlt nicht)
    assert p1["mom"].iloc[13] == pytest.approx((1.01 ** 11 - 1) * 100)
    # Aktienrueckkauf: Abnahme der Aktienzahl, erst 4 Monate nach Jahresende
    assert p1["buyback"][pd.Period("2016-04", "M")] == pytest.approx(2.0)


def test_datenfehler_werden_nicht_gewertet():
    f = _firma(extra={"dy": {"m0": "2015-01", "v": [2.0] * 30 + [1.9e7] + [2.0] * 29},
                      "pe": {"m0": "2015-01", "v": [20.0] * 30 + [0.0] + [20.0] * 29}})
    p = a.firma_panel(f)
    assert np.isnan(p["dy"].iloc[30]) and np.isnan(p["ey"].iloc[30])  # Dividendenrendite 19 Mio. %, KGV 0
    assert p["dy"].iloc[29] == 2.0 and p["ey"].iloc[29] == pytest.approx(5.0)
    # KUV und KBV unter 1 sind normal (Handel, Banken) und bleiben; erst unter 0,1 gilt es als Datenfehler
    g = a.firma_panel(_firma(extra={"ps": {"m0": "2015-01", "v": [0.4] * 59 + [0.002]}, "pb": {"m0": "2015-01", "v": [0.8] * 60}}))
    assert g["sy"].iloc[0] == pytest.approx(250.0) and g["by"].iloc[0] == pytest.approx(125.0) and np.isnan(g["sy"].iloc[59])


def _panel(n_firmen=120, n_monate=40, seed=1, signal=1.0):
    rng = np.random.default_rng(seed)
    rows = []
    for mo in pd.period_range("2012-01", periods=n_monate, freq="M"):
        sc = rng.normal(size=n_firmen)
        ret = signal * 0.01 * sc + rng.normal(scale=0.001, size=n_firmen)
        for i in range(n_firmen):
            rows.append({"monat": mo, "t": f"F{i}", "ey": sc[i], "ret": ret[i]})
    return pd.DataFrame(rows)


def test_portfolio_rechnung_und_kosten():
    p = _panel()
    rk = a.raenge(p, ["ey"])
    assert rk["ey"].between(0, 1).all()
    pf = a.portfolio(p, rk["ey"])
    assert len(pf) == 40 and (pf["ls"] > 0).all()                       # Kennzahl sagt die Rendite voraus -> Gewinn
    # Kosten: Kauf- und Verkaufsseite je 2 x 0,1 % x Umschlag, Leihgebuehr 1 %/12
    g = p[p["monat"] == p["monat"].min()].assign(s=rk["ey"]).sort_values("s")
    k = int(len(g) * a.ANTEIL)
    roh = g.tail(k)["ret"].mean() - g.head(k)["ret"].mean()
    assert pf["ls"].iloc[0] == pytest.approx(roh - 4 * a.KOSTEN_SEITE - a.LEIHE_JAHR / 12)
    # zu wenige Firmen -> Monat zaehlt nicht
    assert a.portfolio(p[p["t"].isin([f"F{i}" for i in range(50)])], rk["ey"]).empty


def test_kennzahlen_mathematik():
    r = pd.Series([0.01] * 24 + [-0.01] * 24)
    k = a.kennzahlen(r)
    assert k["n"] == 48
    assert k["rendite_pa"] == pytest.approx(((1.01 ** 24 * 0.99 ** 24) ** (12 / 48) - 1) * 100, abs=0.01)
    assert k["sharpe"] == pytest.approx(0.0, abs=1e-9)
    assert k["max_dd"] == pytest.approx((0.99 ** 24 - 1) * 100, abs=0.1)
    assert a.kennzahlen(pd.Series([0.01] * 10)) == {"n": 10}


def test_gruppenwert_und_mindestabdeckung():
    rk = pd.DataFrame({"ey": [0.9, 0.1, np.nan], "roe": [0.7, 0.3, np.nan], "mom": [0.5, np.nan, 0.8]})
    s = a.gruppen_score(rk, ["Bewertung", "Qualität", "Kursverlauf"])
    assert s[0] == pytest.approx((0.9 + 0.7 + 0.5) / 3)
    assert s[1] == pytest.approx((0.1 + 0.3) / 2)                       # 2 von 3 Gruppen (>= 60 %) reichen
    assert np.isnan(s[2])                                                # nur 1 von 3 Gruppen -> kein Wert


def test_standardschwellen_richtung():
    rows = []
    for mo in pd.period_range("2015-01", periods=2, freq="M"):
        for i in range(120):
            rows.append({"monat": mo, "t": f"F{i}", "ret": 0.0, "fscore": 9 if i < 10 else 1 if i < 20 else 5,
                         "zscore": 3.5 if i < 10 else 1.0, "mscore": -3.0 if i < 10 else -1.0,
                         "fv_gz": -50.0 if i < 10 else 80.0 if i < 20 else 0.0})
    p = pd.DataFrame(rows)
    p.loc[p["t"].isin([f"F{i}" for i in range(10)]), "ret"] = 0.05     # die "guten" Firmen steigen
    for r in a.REGELN:
        pf = a.regel_portfolio(p, r)
        assert len(pf) == 2 and pf["nk"].iloc[0] == 10, r
        assert pf["long"].iloc[0] > pf["markt"].iloc[0], r              # Kaufseite = die guten Firmen


# ------------------------------------------------------------------ Wertschoepfung und Substanz (EVA, MVA, Tobins Q)
def _wert_firma(s="Industrials", pb=2.5):
    d = ["2015-12-31", "2016-12-31", "2017-12-31", "2018-12-31"]
    j = lambda v: {"d": d, "v": [v] * 4}  # noqa: E731
    m = {"eq": j(20.0), "debt": j(10.0), "cash": j(2.0), "liab": j(30.0), "assets": j(50.0), "nopat": j(5.0),
         "ic": j(28.0), "roic": j(5 / 28 * 100), "tax_r": j(20.0), "int": j(0.5), "bv_ps": j(20.0), "tbv_ps": j(12.0),
         "ncav_ps": j(-4.0), "shares": j(1.0), "pb": {"m0": "2015-01", "v": [pb] * 60}}
    return {"t": "WWW", "s": s, "m": m}


def _wert_monate(px=50.0, ke=10.0):
    idx = pd.period_range("2015-01", periods=60, freq="M")
    return pd.DataFrame({"px": px, "ff_er": ke}, index=idx)


def test_eva_mva_tobins_q_rechenweg():
    y = a.wert_jahre(_wert_firma(), _wert_monate())
    r = y.loc[pd.Timestamp("2017-12-31")]
    # WACC = E/(E+D) ke + D/(E+D) kd (1-t) = (50*10 % + 10*5 % * 0,8) / 60 = 9 %
    assert r["mcap"] == pytest.approx(50.0) and r["wacc"] == pytest.approx(9.0)
    assert r["eva"] == pytest.approx(5 - 0.09 * 28)                    # NOPAT - WACC x investiertes Kapital Vorjahr
    assert r["eva_sp"] == pytest.approx(5 / 28 * 100 - 9)
    assert r["mva"] == pytest.approx(30.0) and r["q"] == pytest.approx((50 + 30) / 50)
    assert r["kd_ok"] == 1.0
    assert np.isnan(y.loc[pd.Timestamp("2015-12-31"), "eva"])          # kein Vorjahreskapital
    # Kein Zinsaufwand -> Ersatz-Fremdkapitalkosten 5 %, gekennzeichnet
    f = _wert_firma()
    f["m"]["int"] = {"d": ["2015-12-31"], "v": [0.0]}
    r2 = a.wert_jahre(f, _wert_monate()).loc[pd.Timestamp("2017-12-31")]
    assert r2["kd_ok"] == 0.0 and r2["wacc"] == pytest.approx(9.0)


def test_wert_waehrungsprobe_und_finanzfirmen():
    y = a.wert_jahre(_wert_firma(pb=10.0), _wert_monate())             # KBV passt nicht zu Kurs x Aktien / EK
    assert y[["wacc", "mva", "q", "eva"]].isna().all().all()
    y = a.wert_jahre(_wert_firma(s="Financials"), _wert_monate())
    assert y[["eva", "eva_sp", "wacc", "ncav_ps"]].isna().all().all()
    assert y["mva"].notna().all() and y["q"].notna().all()


def test_wert_spalten_ohne_blick_in_die_zukunft():
    f, d = _wert_firma(), _wert_monate()
    f["m"]["tbv_ps"] = {"d": ["2015-12-31", "2016-12-31", "2017-12-31", "2018-12-31"], "v": [10.0, 11.0, 12.0, 13.0]}
    a._wert_spalten(d, f)
    assert np.isnan(d.loc[pd.Period("2016-03", "M"), "tbv_y"])             # Jahr 2015 erst ab 04/2016 bekannt
    assert d.loc[pd.Period("2016-04", "M"), "tbv_y"] == pytest.approx(10 / 50 * 100)
    assert d.loc[pd.Period("2017-03", "M"), "tbv_y"] == pytest.approx(10 / 50 * 100)
    assert d.loc[pd.Period("2017-04", "M"), "tbv_y"] == pytest.approx(11 / 50 * 100)
    assert d.loc[pd.Period("2017-04", "M"), "tq"] == pytest.approx(1.6)
    vorher = d.loc[:pd.Period("2019-03", "M"), list(a.WERT_FAKTOREN)].copy()
    f2, d2 = _wert_firma(), _wert_monate()
    f2["m"]["tbv_ps"] = dict(f["m"]["tbv_ps"])
    f2["m"]["tbv_ps"]["v"] = [10.0, 11.0, 12.0, 99.0]                       # spaeteres Jahr geaendert
    f2["m"]["eq"] = {"d": f["m"]["eq"]["d"], "v": [20.0, 20.0, 20.0, 25.0]}
    d2.loc[pd.Period("2019-01", "M"):, "px"] = 80.0                          # spaetere Kurse geaendert
    a._wert_spalten(d2, f2)
    pd.testing.assert_frame_equal(vorher.loc[:pd.Period("2018-12", "M")],
                                  d2.loc[:pd.Period("2018-12", "M"), list(a.WERT_FAKTOREN)])


def test_bilanzqualitaet_zeitpunktgenau_und_rangfolge_nach_regel():
    f = _firma(extra={"acc": {"d": ["2016-03-31", "2016-06-30"], "v": [5.0, -2.0]},
                      "dscore": {"d": ["2016-03-31"], "v": [1.4]}})
    p = a.firma_panel(f)
    assert np.isnan(p.loc[pd.Period("2016-06", "M"), "acc"])           # Quartal bis Maerz erst ab Juli bekannt
    assert p.loc[pd.Period("2016-07", "M"), "acc"] == 5.0 and p.loc[pd.Period("2016-10", "M"), "acc"] == -2.0
    assert p.loc[pd.Period("2016-07", "M"), "dscore"] == 1.4
    # In der Rangfolge genau dann, wenn die feste Regel es entschieden hat; Richtung: niedrig = besser
    assert ("acc" in a.FAKTOREN) == a.BETRUG_IN_RANGFOLGE and ("dscore" in a.FAKTOREN) == a.BETRUG_IN_RANGFOLGE
    assert a.ALLE_FAKTOREN["acc"][1] == -1 and a.ALLE_FAKTOREN["dscore"][1] == -1
    rk = pd.DataFrame({"acc": [0.9, 0.1], "dscore": [0.8, 0.2], "fscore": [0.5, 0.5]})
    mit = a.gruppen_score(rk, ["Bilanz-Scores"], {**a.FAKTOREN, **a.BETRUG_FAKTOREN})
    assert mit.iloc[0] > mit.iloc[1]


# ------------------------------------------------------------------ Momentum Europa (seit 30.12.2026)
def _mom_panel(n_firmen=120, n_monate=40, seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n_firmen):
        px = 10 * np.cumprod(1 + rng.normal(0.005, 0.06, n_monate))
        for j, m in enumerate(pd.period_range("2010-01", periods=n_monate, freq="M")):
            rows.append({"monat": m, "t": f"F{i:03d}", "px": px[j]})
    p = pd.DataFrame(rows)
    p["ret"] = p.groupby("t")["px"].shift(-1) / p["px"] - 1
    p["mom"] = p.groupby("t")["px"].shift(1) / p.groupby("t")["px"].shift(12) * 100 - 100
    return p


def test_kohorten_portfolio_gegen_handrechnung():
    p = _mom_panel()
    s = p["mom"]
    pf = a.kohorten_portfolio(p, s, halten=3, anteil=0.10, kosten=0.0, leihe=0.0)
    # Handrechnung ohne Kosten: Mittel der Kohorten-Renditen der letzten 3 Monate (jede Kohorte gleich gewichtet)
    koh = {}
    for m, g in p.dropna(subset=["mom"]).groupby("monat"):
        k = max(5, int(len(g) * 0.10))
        koh[m] = list(g.sort_values("mom").tail(k)["t"])
    mon = sorted(koh)
    for i, m in enumerate(mon[2:-1], start=2):
        rr = p[p.monat == m].set_index("t")["ret"]
        w = {}
        for c in (koh[mon[i - 2]], koh[mon[i - 1]], koh[m]):
            for t in c:
                w[t] = w.get(t, 0) + 1 / (3 * len(c))
        erwartet = sum(v * rr[t] for t, v in w.items())
        assert pf.loc[m, "long"] == pytest.approx(erwartet, abs=1e-12)
        assert pf.loc[m, "markt"] == pytest.approx(rr.mean(), abs=1e-12)


def test_kohorten_portfolio_kosten_auf_gewichtswechsel():
    p = _mom_panel()
    ohne = a.kohorten_portfolio(p, p["mom"], 3, 0.10, 0.0, 0.0)
    mit = a.kohorten_portfolio(p, p["mom"], 3, 0.10, 0.005, 0.03)
    diff = (ohne["long"] - mit["long"]).dropna()                      # letzter Monat: Folgemonat noch offen
    assert diff.iloc[0] == pytest.approx(2 * 0.005)                   # erster Monat: alles neu gekauft
    assert (diff.iloc[1:] <= 2 * 0.005 + 1e-12).all() and (diff.iloc[1:] >= 0).all()
    assert (mit["turn"].iloc[1:] < 1).all()                            # ueberlappende Kohorten: Teilumschichtung


def test_mom_filter_nur_vergangenheit_und_regeln():
    p = _mom_panel(n_firmen=3, n_monate=30)
    p.loc[p.t == "F001", "px"] = 0.5                                  # Pennystock
    ok = a.mom_filter(p)
    assert not ok[p.t == "F001"].any()
    assert not ok[(p.t == "F000") & (p.monat < pd.Period("2010-10", "M"))].any()   # weniger als 10 Monatsrenditen
    # Zukunft aendern darf die Entscheidung in der Vergangenheit nicht aendern
    q = p.copy()
    q.loc[(q.t == "F002") & (q.monat >= pd.Period("2011-12", "M")), "px"] *= 50
    vor = p.monat < pd.Period("2011-12", "M")
    assert (a.mom_filter(q)[vor] == ok[vor]).all()


def test_momentum_eu_kaufliste_und_ausgabe():
    p = _mom_panel(n_firmen=150, n_monate=60)
    p["monat"] = p["monat"] + (pd.Period("2004-01", "M") - pd.Period("2010-01", "M"))
    firmen, aus = a.momentum_eu(p)
    assert aus is not None and aus["regel"]["halten"] == 3
    assert "2004–2014" in aus["test"] and aus["test"]["2004–2014"]["kauf_minus_markt"]["n"] > 24
    letzte = p[p.monat == p.monat.max()]
    besten = set(letzte.sort_values("mom").tail(15)["t"])
    assert all(firmen[t]["mo_k"] >= 1 for t in besten if t in firmen)          # bestes Zehntel jetzt -> in der Kaufliste
    assert all(0 <= v["mo_k"] <= 3 and 0 < v["mo"] <= 100 for v in firmen.values())
