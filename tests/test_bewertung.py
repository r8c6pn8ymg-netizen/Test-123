"""Diskontierungsmodelle (makro_ml/bewertung.py) und ihre Eingaben (aktien_signal.bewertung_eingaben).
Sollwerte von Hand nachgerechnet."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import aktien_signal as asig  # noqa: E402
import bewertung as bw  # noqa: E402


def test_gordon_und_ewige_rente():
    assert bw.mehrphasen(100, 10, 2, 0, 0, 2) == pytest.approx(100 * 1.02 / 0.08)
    # Handout-Beispiel APV: 20 Mio. ewig ohne Wachstum, 10 % -> 200 Mio.
    assert bw.mehrphasen(20, 10, 0, 0, 0, 0) == pytest.approx(200.0)
    assert bw.mehrphasen(100, 2, 3, 0, 0, 3) is None          # r <= g: nicht definiert


def test_zwei_und_dreiphasig_wie_einzeln_abgezinst():
    cf, r, g1, ge = 10.0, 9.0, 15.0, 2.0
    w, c = 0.0, cf
    for j in range(1, 6):
        c *= 1.15
        w += c / 1.09 ** j
    zwei = w + c * 1.02 / 0.07 / 1.09 ** 5
    assert bw.mehrphasen(cf, r, g1, 5, 0, ge) == pytest.approx(zwei)
    w, c = 0.0, cf
    for j in range(1, 11):
        g = 0.15 if j <= 5 else 0.15 + (0.02 - 0.15) * (j - 5) / 5
        c *= 1 + g
        w += c / 1.09 ** j
    drei = w + c * 1.02 / 0.07 / 1.09 ** 10
    assert bw.mehrphasen(cf, r, g1, 5, 5, ge) == pytest.approx(drei)


def test_planung_reife_quote():
    # NOPAT 10, Quote 40 %, WACC 9 %, 5 Jahre 15 %, 5 Jahre Uebergang auf 2 %: Quote naehert sich 2/9
    p = bw.planung(10.0, 40.0, 9.0, 15.0, 5, 5, 2.0)
    rT = 2 / 9 * 100
    assert p["rr_T"] == pytest.approx(rT)
    assert p["rows"][4]["rr"] == pytest.approx(40.0) and p["rows"][9]["rr"] == pytest.approx(rT)
    nop, w = 10.0, 0.0
    for j in range(1, 11):
        g = 0.15 if j <= 5 else 0.15 + (0.02 - 0.15) * (j - 5) / 5
        q = 0.40 if j <= 5 else 0.40 + (rT / 100 - 0.40) * (j - 5) / 5
        nop *= 1 + g
        w += nop * (1 - q) / 1.09 ** j
    tv = nop * 1.02 * (1 - rT / 100) / 0.07
    assert p["tv"] == pytest.approx(tv)
    assert p["ev"] == pytest.approx(w + tv / 1.09 ** 10)
    assert sum(r["pv"] for r in p["rows"]) + p["tv_pv"] == pytest.approx(p["ev"])
    # Reife: Rendite neuer Investitionen = WACC -> ewige Rente = NOPAT im Folgejahr / WACC (Wachstum ohne Wert)
    assert p["tv"] == pytest.approx(nop * 1.02 / 0.09)
    assert bw.wert_ev("ein", 10.0, 40.0, 9.0, 15.0, 2.0) == pytest.approx(6 * 1.02 / 0.07)


def test_beta_hamada_und_ff():
    bu = bw.beta_unlevered(1.2, 50, 100, 20)
    assert bu == pytest.approx(1.2 / 1.4)
    assert bw.beta_relevered(bu, 50, 100, 20) == pytest.approx(1.2)
    b = {"Mkt-RF": 1.1, "SMB": 0.2, "HML": -0.5, "RMW": 0.3, "CMA": 0.0}
    k, sonst, teile = bw.ke_ff(4.0, 5.0, b, [7, 2, 4, 3, 3], anteil=1.0)          # ohne t-Werte: alle, volle Praemie
    assert sonst == pytest.approx(0.2 * 2 - 0.5 * 4 + 0.3 * 3)
    assert k == pytest.approx(4 + 1.1 * 5 + sonst)
    # Standard: nur |t| >= 2 und halbe Praemie; Markt zaehlt immer voll
    t = {"Mkt-RF": 9.0, "SMB": 0.5, "HML": -2.5, "RMW": 1.9, "CMA": 3.0}
    k, sonst, teile = bw.ke_ff(4.0, 5.0, b, [7, 2, 4, 3, 3], t)
    assert teile["SMB"] is None and teile["RMW"] is None
    assert teile["HML"] == pytest.approx(-0.5 * 4 * 0.5) and sonst == pytest.approx(-1.0)
    assert k == pytest.approx(4 + 5.5 - 1.0)
    assert bw.ke_ff(4.0, 5.0, None, [7, 2, 4, 3, 3]) == (None, None, {})


def test_marktpraemie_invers():
    erp = bw.marktpraemie(4.0, 8.0, 4.5)
    r = erp + 4.5
    assert bw.mehrphasen(0.04, r, 8.0, 1, 9, 2.5) == pytest.approx(1.0, abs=1e-6)
    assert bw.marktpraemie(-1.0, 8.0, 4.5) is None


def test_h_modell():
    assert bw.h_modell(1, 10, 8, 3, 5) == pytest.approx(1.03 / 0.07 + 5 * 0.05 / 0.07)
    assert bw.h_modell(1, 10, 3, 3, 5) == pytest.approx(bw.mehrphasen(1, 10, 3, 0, 0, 3))


def test_residualgewinn():
    assert bw.residualgewinn(50, 10, 10, 0.5) == pytest.approx(50)       # Rendite = Kapitalkosten: Wert = Buchwert
    assert bw.residualgewinn(50, 25, 10, 0.5) > 50
    assert bw.residualgewinn(50, 5, 10, 0.5) < 50
    assert bw.residualgewinn(-1, 25, 10, 0.5) is None


def test_wacc_und_rating():
    assert bw.wacc(900, 100, 10, 5, 20) == pytest.approx(9.4)
    assert bw.wacc(900, None, 10, 5, 20) == pytest.approx(10.0)
    assert bw.rating(9, True) == ("AAA", 0.75)
    assert bw.rating(3.1, True) == ("A-", 1.70)
    assert bw.rating(3.1, False) == ("BB", 3.65)
    assert bw.rating(0.1, True) == ("D", 20.0)


def test_bruecke_und_invers():
    B = {"px": 50.0, "sh": 2.0, "debt": 30.0, "cash": 10.0, "sec": 5.0, "nci": 1.0, "pref": 0.0}
    assert bw.je_aktie(116.0, B) == pytest.approx((116 - 30 + 10 + 5 - 1) / 2)
    B.update(lease=4.0, pens=2.0, tax=25.0)
    assert bw.je_aktie(116.0, B) == pytest.approx((116 - 30 - 4 - 1.5 + 10 + 5 - 1) / 2)
    assert bw.je_aktie(116.0, B, False) == pytest.approx((116 - 30 + 10 + 5 - 1) / 2)
    ev = bw.wert_ev("drei", 6.0, 30.0, 9.0, 12.0, 2.5)
    B["px"] = bw.je_aktie(ev, B)
    assert bw.invers_g(B["px"], B, 6.0, 30.0, 9.0, 2.5) == pytest.approx(12.0, abs=1e-6)
    assert bw.invers_r(B["px"], B, 6.0, 30.0, 12.0, 2.5) == pytest.approx(9.0, abs=1e-6)


def test_modelle_gesamt():
    B = {"px": 100.0, "sh": 1.0, "debt": 20.0, "cash": 5.0, "sec": 0.0, "nci": 0.0, "pref": 0.0, "ebit": 10.0,
         "int": 1.0, "kd_ist": 5.0, "tax": 20.0, "nopat": 8.0, "rr": 37.5, "g1": 12.0, "rf": 4.0, "beta_roh": 1.3,
         "g_div": 6.0, "dps": 2.0, "payout": 40.0, "roe": 15.0, "bv": 40.0, "pe": 20.0, "fpe": 16.0, "fin": False,
         "erp": 5.0, "erp_markt": "SPX", "ff_b": {"Mkt-RF": 1.1, "SMB": 0.0, "HML": 0.0, "RMW": 0.0, "CMA": 0.0},
         "ff_lam": [7, 2, 4, 3, 3], "lease": 10.0, "pens": 5.0}
    r = bw.modelle(B)
    assert r["mrp"] == 5.0 and r["erp_quelle"] == "SPX"
    assert r["ke"]["ff"] == pytest.approx(4 + 1.1 * 5)
    assert r["beta_quelle"] == "aktie" and r["beta"] == pytest.approx(2 / 3 * 1.3 + 1 / 3, abs=1e-3)
    assert r["ke"]["capm"] == pytest.approx(4 + r["beta"] * 5, abs=0.01)
    D = 20 + 10 + 5 * 0.8
    assert r["debt_mit"] == pytest.approx(D)
    assert r["wacc"]["ff"] == pytest.approx((100 * r["ke"]["ff"] + D * 5 * 0.8) / (100 + D), abs=0.01)
    assert r["lease_zins"] == pytest.approx(10 * 0.05 * 0.8)
    assert r["fcff0"] == pytest.approx((8 + 0.4) * 0.625, abs=1e-4)
    assert r["phase"] == "dreiphasig"
    assert r["fcff"]["ff"]["drei"] > r["fcff"]["ff"]["ein"]
    assert r["fcff"]["ff"]["drei"] == pytest.approx(bw.je_aktie(bw.wert_ev("drei", 8.4, 37.5, r["wacc"]["ff"], 12.0, 2.5), B),
                                                    rel=0.002)   # WACC im Ergebnis auf 2 Stellen gerundet
    assert bw.modelle({**B, "erp": 15.0})["mrp"] == bw.MRP          # unplausible Praemie -> Ersatzwert
    assert bw.modelle({**B, "beta_branche": 0.9})["ke"]["capm"] == pytest.approx(4 + 0.9 * 5)
    assert r["g_dps"] == pytest.approx(6.0)
    assert r["ddm"]["ff"]["zwei"] == pytest.approx(bw.mehrphasen(2.0, r["ke"]["ff"], 6.0, 10, 0, 2.5), rel=1e-3)
    assert bw.modelle({**B, "g_div": 40.0})["g_dps"] == bw.G_DIV_SPANNE[1]
    assert r["kgv"]["eps_g"] == pytest.approx(25.0)
    assert r["rating"] == "AAA"                       # Zinsdeckung 10
    fin = bw.modelle({**B, "fin": True})
    assert fin["fcff"]["ff"] is None and fin["ddm"]["ff"] is not None   # Banken: kein FCFF, aber Dividenden
    assert bw.modelle({**B, "dps": 0.0})["ddm"]["ff"] is None
    assert bw.phase(2.0) == "einphasig" and bw.phase(6.0) == "zweiphasig"


def test_eingaben_reinvestition_und_wachstum():
    d = ["2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31"]
    s = lambda v: {"d": d, "v": v}  # noqa: E731
    m = {"nopat": s([8, 10, 10, 10]), "fcff": s([None, 6, 6, 6]), "rev": s([100, 110, 121, 133.1]),
         "roic": s([20, 20, 20, 20]), "shares": s([1, 1, 1, 1]), "debt": s([10, 10, 10, 10]), "int": s([.5] * 4),
         "tax_r": s([20] * 4), "ebit": s([12] * 4)}
    m["fcff"]["v"] = [v if v is not None else float("nan") for v in m["fcff"]["v"]]
    x = {"t": "TEST", "m": m}
    row = pd.Series({"px": 100.0, "ff_beta": 1.0, "ff_er": 9.0, "sek": "Industrials"})
    y = pd.DataFrame({"passt": [1.0]}, index=[pd.Timestamp("2025-12-31")])
    asig._RF["DGS10"] = (4.0, "2026-12-28", "DGS10")
    B = asig.bewertung_eingaben(x, row, y)
    assert B["rr"] == pytest.approx(40.0)
    assert B["fcff0"] == pytest.approx(6.0)
    assert B["g_rev"] == pytest.approx(10.0)
    assert B["g_fund"] == pytest.approx(8.0)          # 40 % x 20 %
    assert B["g1"] == pytest.approx(9.0)
    assert B["kd_ist"] == pytest.approx(5.0)
    assert asig.bewertung_eingaben(x, row, y.assign(passt=0.0)) is None
    m["dps"] = s([1.0, 1.1, 1.21, 1.331])
    assert asig.bewertung_eingaben(x, row, y)["g_div"] == pytest.approx(10.0, abs=0.05)
    bank = {"t": "BANK", "m": {"bv_ps": s([40, 42, 44, 46]), "roe": s([12] * 4), "shares": s([1] * 4)}}
    Bb = asig.bewertung_eingaben(bank, pd.concat([row.drop("sek"), pd.Series({"sek": "Financials"})]), y)
    assert Bb["fin"] and Bb["fcff0"] is None and Bb["bv"] == 46   # Waehrung passt nicht


def test_damodaran_land_und_jahre(monkeypatch):
    asig._DAMO.clear()
    asig._DAMO.update(erp_us=4.0, monat="2026-12-01", crp={"United States": 0.23, "Germany": 0.0, "Japan": 0.91}, stand_land="x")
    assert asig.land_fuer("SAP.DE") == "Germany" and asig.land_fuer("AAPL") == "United States" and asig.land_fuer("7203.T") == "Japan"
    # 12-Monats-Gewinn bis 30.9.2026, Geschaeftsjahr bis 30.9.2026 -> erwartetes KGV fuer 2028: 2 Jahre
    x = {"fy": "2026-09-30", "meta": {"pe": {"d": "2026-09-30"}}}
    assert asig._jahre_bis_fpe(x) == pytest.approx(2.0, abs=0.01)
    assert asig._jahre_bis_fpe({"fy": "2026-09-30", "meta": {"pe": {"d": "2027-06-30"}}}) == pytest.approx(1.25, abs=0.01)
    assert asig._jahre_bis_fpe({"fy": "2026-09-30"}) is None
    asig._DAMO.clear()
