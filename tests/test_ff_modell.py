"""Fama-French-Regression je Aktie, DCF, Testportfolios, Insider-Kennzahlen und Gradient Boosting (aktien_signal)."""
import io
import sys
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import aktien_signal as asig  # noqa: E402
import ff_modell as fm  # noqa: E402


def _faktoren(n=120, seed=1):
    rng = np.random.default_rng(seed)
    idx = pd.period_range("2010-01", periods=n, freq="M")
    f = pd.DataFrame(rng.normal(0.005, 0.03, (n, 5)), index=idx, columns=fm.FAKTOREN)
    f["RF"] = 0.002
    return f


def test_lesen_french_csv():
    text = ("This file was created\n\n,Mkt-RF,SMB,HML,RMW,CMA,RF\n196307,   -0.39,   -0.48,   -0.84,    0.64,   -1.15,    0.27\n"
            "196308,    5.07,   -0.80,    1.03,    0.40,   -0.40,    0.25\n\n  Annual Factors: January-December\n"
            ",Mkt-RF,SMB,HML,RMW,CMA,RF\n1964,  10.0, 1, 1, 1, 1, 3\n")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x.csv", text)
    f = fm._lesen(buf.getvalue())
    assert list(f.index.astype(str)) == ["1963-07", "1963-08"]
    assert f.loc["1963-08", "Mkt-RF"] == pytest.approx(0.0507)
    assert f.loc["1963-07", "RF"] == pytest.approx(0.0027)


def test_regression_wie_statsmodels_und_zerlegung():
    import statsmodels.api as sm
    f = _faktoren()
    rng = np.random.default_rng(2)
    b = np.array([1.2, 0.5, -0.3, 0.2, 0.1])
    r = f["RF"] + 0.001 + f[fm.FAKTOREN].to_numpy() @ b + rng.normal(0, 0.02, len(f))
    r.iloc[[5, 70, 101]] = np.nan                              # Luecken zaehlen nicht
    reg = fm.regression(r, f)
    e = f.index[-1]
    w = pd.concat([r.rename("r"), f], axis=1).loc[e - 59:e].dropna()
    for name, fk in fm.MODELLE.items():
        m = sm.OLS(w["r"] - w["RF"], sm.add_constant(w[fk])).fit()
        assert reg.at[e, f"r2_{name}"] == pytest.approx(m.rsquared, abs=1e-9)
        assert reg.at[e, f"r2a_{name}"] == pytest.approx(m.rsquared_adj, abs=1e-9)
    assert reg.at[e, "alpha"] == pytest.approx(m.params["const"], abs=1e-10)
    assert reg.at[e, "alpha_t"] == pytest.approx(m.tvalues["const"], abs=1e-6)
    assert reg.at[e, "n"] == 58
    # mittlere Ueberrendite = Alpha + Summe(Beta x mittlerer Faktor) im selben Fenster
    summe = reg.at[e, "alpha"] + sum(reg.at[e, f"b_{k}"] * reg.at[e, f"mittel_{k}"] for k in fm.FAKTOREN)
    assert summe == pytest.approx(reg.at[e, "mittel_y"], abs=1e-12)
    # zu wenige Monate -> leer
    assert np.isnan(reg["r2_ff5"].iloc[20])


def test_regression_nur_vergangenheit():
    f = _faktoren()
    r = f["RF"] + f["Mkt-RF"] * 1.1 + np.random.default_rng(3).normal(0, 0.01, len(f))
    a = fm.regression(r, f)
    r2 = r.copy()
    r2.iloc[100:] = r2.iloc[100:] * 5                         # spaetere Renditen aendern
    b = fm.regression(r2, f)
    pd.testing.assert_frame_equal(a.iloc[:100], b.iloc[:100])


def test_eigenkapitalkosten_und_grenzen():
    f = _faktoren()
    reg = pd.DataFrame({f"b_{k}": [0.0] * len(f) for k in fm.FAKTOREN}, index=f.index)
    reg["b_Mkt-RF"] = 1.0
    ke = fm.eigenkapitalkosten(reg, f)
    erw = f["RF"] * 12 + f["Mkt-RF"].expanding().mean() * 12
    assert ke.iloc[-1] == pytest.approx(min(max(erw.iloc[-1], fm.KE_MIN), fm.KE_MAX))
    reg["b_Mkt-RF"] = 50.0
    assert fm.eigenkapitalkosten(reg, f).max() == fm.KE_MAX


def test_dcf():
    # ohne Wachstumsangabe: 2,5 % ueber alle Jahre = Gordon-Formel
    assert fm.dcf_wert(5, float("nan"), 0.09) == pytest.approx(5 * 1.025 / (0.09 - 0.025))
    v = fm.dcf_wert_vec(np.array([5.0, -1.0, 5.0, 3.0]), np.array([0.08, 0.1, 0.5, 0.0]), np.array([0.09, 0.1, 0.09, 0.02]))
    assert v[0] == pytest.approx(fm.dcf_wert(5, 0.08, 0.09))
    assert np.isnan(v[1]) and np.isnan(v[3])                  # negativer FCF bzw. Kosten unter ewigem Wachstum
    assert v[2] == pytest.approx(fm.dcf_wert(5, fm.G_MAX, 0.09))   # Wachstum begrenzt


def test_grs_und_modelltest():
    f = _faktoren(240)
    rng = np.random.default_rng(4)
    ports = pd.DataFrame({f"p{i}": f["RF"] + f["Mkt-RF"] * (0.8 + i / 20) + rng.normal(0, 0.01, len(f)) for i in range(6)}, index=f.index)
    t = fm.modelltest(ports, f)
    assert t["portfolios"] == 6 and t["monate"] == 240
    assert t["capm"]["r2"] > 0.8 and t["capm"]["grs_p"] > 0.01     # Alphas sind wahr null
    ports["p0"] += 0.01                                             # 12 % Alpha p. a. -> GRS lehnt ab
    assert fm.modelltest(ports, f)["capm"]["grs_p"] < 0.001


def test_region():
    assert fm.region("AAPL", True)[0] == "us"
    assert fm.region("SAP.DE", False)[:2] == ("europa", "EUR")
    assert fm.region("7203.T", False)[0] == "japan"
    assert fm.region("0700.HK", False)[0] == "asien"
    assert fm.region("PKO.WA", False) is None                       # kein Wechselkurs


def test_insider_spalten(monkeypatch):
    idx = pd.period_range("2006-01", periods=12, freq="M")
    g = pd.DataFrame({"wert_P": [0.0] * 12, "wert_S": [0.0] * 12, "n_P": [0.0] * 12, "n_S": [0.0] * 12}, index=idx)
    g.loc[pd.Period("2006-08", "M"), ["wert_P", "n_P"]] = [2e6, 2]
    g.loc[pd.Period("2006-09", "M"), ["wert_S", "n_S"]] = [1e6, 1]
    monkeypatch.setattr(asig, "_INS", {"t": {"XYZ": g}, "uni": {"XYZ", "NULL"}, "ab": idx[0]})
    d = pd.DataFrame({"mcap": [1.0] * 12}, index=idx)               # 1 Mrd.
    asig._insider_spalten(d, {"t": "XYZ"})
    assert np.isnan(d.loc["2006-05", "ins_netto"])                   # erst nach 6 Monaten Daten
    assert d.loc["2006-08", "ins_netto"] == pytest.approx(2e6 / 1e9 * 1e4)
    assert d.loc["2006-09", "ins_netto"] == pytest.approx(1e6 / 1e9 * 1e4)
    assert d.loc["2006-09", "ins_saldo"] == 1
    d2 = pd.DataFrame({"mcap": [1.0] * 12}, index=idx)
    asig._insider_spalten(d2, {"t": "NULL"})                         # im Universum ohne Geschaeft -> 0
    assert d2.loc["2006-12", "ins_netto"] == 0
    d3 = pd.DataFrame({"mcap": [1.0] * 12}, index=idx)
    asig._insider_spalten(d3, {"t": "SAP.DE"})                       # keine US-Firma -> leer
    assert d3["ins_netto"].isna().all()


def test_ml_ohne_blick_in_die_zukunft(monkeypatch):
    monkeypatch.setattr(asig, "ML_PARAM", {**asig.ML_PARAM, "max_iter": 30, "min_samples_leaf": 20})
    monkeypatch.setattr(asig, "_ML", {})
    rng = np.random.default_rng(5)
    mon = pd.period_range("2010-01", "2016-12", freq="M")
    rows = [{"monat": m, "t": f"T{i}", "a": rng.normal(), "b": rng.normal()} for m in mon for i in range(60)]
    p = pd.DataFrame(rows)
    p["ret"] = 0.01 * p["a"] + rng.normal(0, 0.01, len(p))
    rk = p.groupby("monat")[["a", "b"]].rank(pct=True)
    s1 = asig.ml_score(p, rk, ["a", "b"])
    cut = p["monat"] <= pd.Period("2014-12", "M")
    p2 = p.copy()
    p2.loc[~cut, "ret"] = rng.normal(0, 0.5, (~cut).sum())          # Zukunft komplett anders
    s2 = asig.ml_score(p2, rk, ["a", "b"])
    j = p["monat"].dt.year == 2014
    assert s1[j].notna().all()
    np.testing.assert_allclose(s1[j], s2[j])
    assert s1[p["monat"].dt.year < 2013].isna().all()                # erst ab 3 Jahren Lerndaten
    # Lernt den Zusammenhang: Vorhersage steigt mit a
    assert np.corrcoef(s1[j], p.loc[j, "a"])[0, 1] > 0.5


def test_ff_rang_score_braucht_zwei():
    rk = pd.DataFrame({"fv_dcf": [0.9, np.nan], "ff_er": [0.5, 0.4], "ff_alpha": [0.1, np.nan]})
    s = asig.ff_rang_score(rk)
    assert s.iloc[0] == pytest.approx(0.5) and np.isnan(s.iloc[1])


def test_wertpapierlinie_capm_welt_und_ohne_zukunft(monkeypatch):
    """Rendite = rf + Beta x Marktueberrendite (+ Rauschen): Steigung = Marktpraemie, Abstand nicht deutlich,
    Achsenabschnitt ~ 0; Gruppen steigen mit dem Beta. Rendite des Monats m ist die von m nach m+1 (Faktoren m+1)."""
    rng = np.random.default_rng(2)
    mon = pd.period_range("2005-01", "2016-12", freq="M")
    mkt = pd.Series(rng.normal(0.006, 0.04, len(mon)), index=mon)
    f = pd.DataFrame({"Mkt-RF": mkt, "RF": 0.002}, index=mon)
    monkeypatch.setattr(asig, "ff_faktoren", lambda reg: f)
    rows = []
    for i in range(150):
        b = 0.3 + 1.7 * i / 149
        for j, m in enumerate(mon[:-1]):
            rows.append({"monat": m, "t": f"T{i}", "us": True, "ff_beta": b, "ff_n": 60, "mcap": 1000 - i,
                         "ret": 0.002 + b * mkt.iloc[j + 1] + rng.normal(0, 0.01)})
    p = pd.DataFrame(rows)
    w = asig.wertpapierlinie(p)
    g = w["1990–heute"]
    assert g["von"] == "2005-01" and g["bis"] == "2016-11" and g["monate"] == len(mon) - 1
    assert abs(g["steigung"] - g["markt"]) < 0.3 and abs(g["diff_t"]) < 2 and abs(g["achse"]) < 0.3
    r = [x["rendite"] for x in g["gruppen"]]
    assert r == sorted(r) and all(abs(x["rendite"] - x["capm"]) < 0.5 for x in g["gruppen"])
    # Ohne Blick in die Zukunft: Faktoren nach dem Folgemonat des letzten Panelmonats aendern nichts
    q = p[p["monat"] < mon[-3]]
    w1 = asig.wertpapierlinie(q)
    f2 = f.copy()
    f2.iloc[-2:, 0] = 0.5
    monkeypatch.setattr(asig, "ff_faktoren", lambda reg: f2)
    assert asig.wertpapierlinie(q) == w1
    assert asig.wertpapierlinie(p) != w
