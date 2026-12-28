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
    assert 0 < bw.tv_anteil(cf, r, g1, 5, 5, ge) < 100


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
    ev = bw.mehrphasen(4.0, 9.0, 12.0, 5, 5, 2.5)
    B["px"] = bw.je_aktie(ev, B)
    assert bw.invers_g(B["px"], B, 4.0, 9.0, 2.5) == pytest.approx(12.0, abs=1e-6)
    assert bw.invers_r(B["px"], B, 4.0, 12.0, 2.5) == pytest.approx(9.0, abs=1e-6)


def test_modelle_gesamt():
    B = {"px": 100.0, "sh": 1.0, "debt": 20.0, "cash": 5.0, "sec": 0.0, "nci": 0.0, "pref": 0.0, "ebit": 10.0,
         "int": 1.0, "kd_ist": 5.0, "tax": 20.0, "fcff0": 5.0, "g1": 12.0, "rf": 4.0, "beta_roh": 1.3, "g_div": 6.0, "ke_ff": 9.0,
         "dps": 2.0, "payout": 40.0, "roe": 15.0, "bv": 40.0, "pe": 20.0, "fpe": 16.0, "fin": False}
    r = bw.modelle(B)
    assert r["beta"] == pytest.approx(2 / 3 * 1.3 + 1 / 3, abs=1e-3)
    assert r["ke"]["capm"] == pytest.approx(4 + r["beta"] * bw.MRP, abs=0.01)
    assert r["ke_roh"] == pytest.approx(4 + 1.3 * bw.MRP)
    assert r["wacc"]["capm"] == pytest.approx((100 * r["ke"]["capm"] + 20 * 5 * 0.8) / 120, abs=0.01)
    assert r["phase"] == "dreiphasig"
    assert r["fcff"]["capm"]["drei"] > r["fcff"]["capm"]["ein"]
    assert r["g_dps"] == pytest.approx(6.0)
    assert r["ddm"]["capm"]["zwei"] == pytest.approx(bw.mehrphasen(2.0, r["ke"]["capm"], 6.0, 10, 0, 2.5), rel=1e-3)
    assert bw.modelle({**B, "g_div": 40.0})["g_dps"] == bw.G_DIV_SPANNE[1]
    assert r["ddm"]["capm"]["gordon"] == pytest.approx(2 * 1.025 / ((r["ke"]["capm"] - 2.5) / 100), rel=1e-3)
    assert r["kgv"]["eps_g"] == pytest.approx(25.0)
    assert r["rating"] == "AAA"                       # Zinsdeckung 10
    fin = bw.modelle({**B, "fin": True})
    assert fin["fcff"]["capm"] is None and fin["ddm"]["capm"] is not None   # Banken: kein FCFF, aber Dividenden
    assert bw.modelle({**B, "dps": 0.0})["ddm"]["capm"] is None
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
