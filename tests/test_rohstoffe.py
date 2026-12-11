"""Reiter "Rohstoffe" (makro_ml/rohstoffe.py): Rechenwege gegen Handrechnungen und unabhaengige Referenzen.

Nur synthetische Daten, kein Netzabruf. Geprueft wird vor allem, dass keine Zukunftsdaten entstehen (Wochenwerte mit
echtem Datum), die Rangangabe "hoeher als X %" stimmt, die CFTC-Kennzahlen richtig gebildet und die ETF-Tonnen mit dem
Preis AM oder VOR dem Stichtag berechnet werden.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "makro_ml"))
import rohstoffe as R  # noqa: E402


def test_weekly_last_echtes_datum_keine_zukunft():
    idx = pd.bdate_range("2026-11-30", "2026-12-09")          # Mo 30.11. bis Mi 09.12.
    s = pd.Series(np.arange(len(idx), dtype=float), index=idx)
    w = R.weekly_last(s)
    assert list(w.index) == [pd.Timestamp("2026-12-04"), pd.Timestamp("2026-12-09")]   # Fr und der letzte echte Tag
    assert list(w.values) == [4.0, 7.0]
    assert w.index.max() <= s.index.max()


def test_weekly_last_luecken_und_leer():
    s = pd.Series([1.0, np.nan, 3.0], index=pd.to_datetime(["2026-01-05", "2026-01-06", "2026-01-13"]))
    w = R.weekly_last(s)
    assert list(w.values) == [1.0, 3.0]
    assert R.weekly_last(pd.Series(dtype=float)).empty


@pytest.mark.parametrize("vals", [[1, 2, 3, 4, 5], [5, 4, 3, 2, 1], [3, 1, 3, 2, 3], list(np.random.default_rng(1).normal(size=200))])
def test_pct_rank_gegen_scipy(vals):
    s = pd.Series(vals, dtype=float)
    ref = stats.percentileofscore(vals, vals[-1], kind="weak")
    assert R.pct_rank(s) == pytest.approx(ref)


def test_pct_rank_zu_kurz():
    assert R.pct_rank(pd.Series([1.0])) is None


def test_cot_measures_handrechnung():
    df = pd.DataFrame({"oi": [1000.0], "mm_l": [300.0], "mm_s": [100.0], "pm_l": [50.0], "pm_s": [400.0],
                       "sw_l": [80.0], "sw_s": [230.0]})
    m = R.cot_measures(df).iloc[0]
    assert m["mm_net"] == pytest.approx(20.0)        # (300-100)/1000
    assert m["mm_short"] == pytest.approx(10.0)      # 100/1000
    assert m["comm_net"] == pytest.approx(-50.0)     # (50+80-400-230)/1000


def test_dist_ma_und_drawdown():
    px = pd.Series(np.r_[np.full(199, 100.0), 110.0])
    d = R.dist_ma(px, 200)
    assert d.iloc[:-1].isna().all()
    assert d.iloc[-1] == pytest.approx((110 / (100 * 199 / 200 + 110 / 200) - 1) * 100)
    dd = R.drawdown(pd.Series([100.0, 120.0, 90.0, 130.0]))
    assert list(dd.round(6)) == [0.0, 0.0, -25.0, 0.0]


def test_etf_tonnes_preis_am_oder_vor_stichtag():
    facts = {"facts": {"us-gaap": {"InvestmentOwnedAtFairValue": {"units": {"USD": [
        {"end": "2026-03-31", "val": 2 * R.OZ_PER_T * 3000, "form": "10-Q"},
        {"end": "2026-06-30", "val": 1 * R.OZ_PER_T * 4000, "form": "10-Q"},
        {"start": "2026-01-01", "end": "2026-06-30", "val": 1.0, "form": "10-Q"},   # Zeitraum, kein Stichtag
        {"end": "2026-09-30", "val": 5.0, "form": "8-K"}]}}}}}                     # kein 10-Q/10-K
    px = pd.Series([3000.0, 9999.0, 4000.0, 9999.0],
                   index=pd.to_datetime(["2026-03-31", "2026-04-01", "2026-06-29", "2026-07-01"]))
    t = R.etf_tonnes(facts, px)
    assert list(t.index) == [pd.Timestamp("2026-03-31"), pd.Timestamp("2026-06-30")]
    assert t.iloc[0] == pytest.approx(2.0)
    assert t.iloc[1] == pytest.approx(1.0)        # 30.06. ist kein Kurstag -> Kurs vom 29.06., nie der vom 01.07.


def test_main_schreibt_gueltiges_json(tmp_path, monkeypatch):
    d = pd.date_range("2020-01-03", periods=60, freq="W-FRI")
    ser = pd.Series(np.linspace(1, 2, 60), index=d)
    data = {k: ({"GOLD": ser, "SILVER": ser * 2} if R.CHARTS[k].get("metal") else {"X": ser}) for k in R.ORDER}
    data["gsr"] = {"GSR": ser * 80}
    monkeypatch.setattr(R, "load", lambda refresh: (data, []))
    monkeypatch.setattr(R, "OUT", tmp_path)
    assert R.main(False) == 0
    o = json.loads((tmp_path / "rohstoffe.json").read_text(encoding="utf-8"))
    assert set(o["charts"]) == set(R.ORDER)
    assert "kein Signal" in o["hinweis"]
    p = o["charts"]["preis"]
    assert p["series"]["GOLD"]["d"][-1] == d[-1].strftime("%Y-%m-%d")
    assert p["now"]["GOLD"]["rank"] == pytest.approx(100.0)
    assert o["charts"]["gsr"]["refs"][0]["v"] == pytest.approx(round(float((ser * 80).mean()), 1))
    ids = {i["id"] for i in o["items"]}
    assert {"GOLD", "SILVER", "GSR"} <= ids


def test_main_zu_viele_luecken_meldet_fehler(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "load", lambda refresh: ({k: {} for k in R.ORDER}, ["alles"]))
    monkeypatch.setattr(R, "OUT", tmp_path)
    assert R.main(False) == 1


def test_allzeithoch_beschriftung():
    px = pd.Series([100.0, 120.0, 5318.4, 3734.2], index=pd.to_datetime(["2000-01-03", "2010-05-04", "2026-01-29", "2026-12-11"]))
    a = R.ath_info(px)
    assert (a["hoch"], a["hoch_d"], a["preis"], a["preis_d"]) == (5318.4, "2026-01-29", 3734.2, "2026-12-11")
    assert R.drawdown(px).iloc[-1] == pytest.approx((3734.2 / 5318.4 - 1) * 100)      # passt zur 0-Linie
    lab, extra = R.ath_texts({"GOLD": a, "SILVER": dict(a, hoch=115.081, preis=43.44)})
    assert lab == "0 % = neues Allzeithoch · Gold 5.318 $ am 29.01.2026 · Silber 115,08 $ am 29.01.2026"
    assert extra["GOLD"] == "Allzeithoch 5.318 $ am 29.01.2026, aktuell 3.734 $ (11.12.2026)"
