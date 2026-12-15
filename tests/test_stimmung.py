"""Block "Marktstimmung USA" (stimmung.py): Rechenwege gegen Handrechnung."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import stimmung as st  # noqa: E402


def _finra(vals, start="2024-01-01"):
    idx = pd.date_range(start, periods=len(vals), freq="MS")
    return pd.DataFrame({"debit": vals, "free_cash": [10.0] * len(vals), "free_margin": [5.0] * len(vals)}, index=idx)


def test_margin_finra_bip_vorjahr_netto():
    fin = _finra([1000.0 + 100 * i for i in range(14)])                       # Mio. $, Jan 2024 .. Feb 2025
    gdp = pd.Series([100.0, 200.0, 300.0, 400.0, 500.0], index=pd.date_range("2024-01-01", periods=5, freq="QS"))
    r = st.margin_measures(fin, None, gdp)
    assert r["margin"]["FINRA"].iloc[0] == 1.0                                # Mrd. $
    assert r["margin_bip"]["FINRA"].loc["2024-02-01"] == pytest.approx(100 * 1.1 / 100)   # Q1-BIP
    assert r["margin_bip"]["FINRA"].loc["2024-05-01"] == pytest.approx(100 * 1.4 / 200)   # Q2-BIP
    assert r["margin_bip"]["FINRA"].loc["2025-02-01"] == pytest.approx(100 * 2.3 / 500)   # Q1 2025
    assert list(r["margin_yoy"]["FINRA"].index) == list(pd.to_datetime(["2025-01-01", "2025-02-01"]))
    assert r["margin_yoy"]["FINRA"].iloc[0] == pytest.approx(100 * (2.2 / 1.0 - 1))
    assert r["margin_net"]["NET"].iloc[0] == pytest.approx((1000 - 15) / 1000)


def test_bip_fehlt_letztes_quartal_letzter_wert():
    gdp = pd.Series([100.0], index=pd.to_datetime(["2024-01-01"]))
    m = st.gdp_monthly(gdp, pd.to_datetime(["2024-03-01", "2024-08-01"]))
    assert list(m.values) == [100.0, 100.0]


def test_margin_z1_nur_gleiches_quartal():
    z = pd.Series([1000.0, 2000.0], index=pd.to_datetime(["2025-01-01", "2025-04-01"]))
    g = pd.Series([10.0], index=pd.to_datetime(["2025-01-01"]))
    r = st.margin_measures(None, z, g)
    assert list(r["margin_bip"]["Z1"].index) == [pd.Timestamp("2025-01-01")] and r["margin"]["Z1"].iloc[1] == 2.0
    assert r["margin_bip"]["Z1"].iloc[0] == pytest.approx(10.0)


def test_boersen_summen():
    c = {"2025-01-15": {"NYSE": 1e9, "ARCA": 2e9, "AMEX": 1e9, "NNM": 3e9, "SC": 1e9, "OTC": 9e9}}
    e = st.exchange_short(["2025-01-15", "2025-01-31"], c)
    assert list(e.index) == [pd.Timestamp("2025-01-15")]
    assert e.loc["2025-01-15", "NYSEG"] == 4.0 and e.loc["2025-01-15", "NASDAQ"] == 4.0   # OTC zaehlt nicht


def test_short_median_je_stichtag_und_mindestzahl():
    firms = [{"d": ["2025-01-15", "2025-01-31"], "v": [1.0, 2.0]},
             {"d": ["2025-01-15", "2025-01-31"], "v": [3.0, None]},
             {"d": ["2025-01-15"], "v": [50.0]}]
    a = st.short_aggregate(firms, min_firms=2)
    assert list(a.index) == [pd.Timestamp("2025-01-15")]          # 31.01. hat nur eine Firma mit Wert
    assert a.loc["2025-01-15", "MED"] == 3.0 and a.loc["2025-01-15", "n"] == 3
    assert st.short_aggregate([], 1).empty


def test_tff_kennzahlen():
    df = pd.DataFrame({"oi": [1000.0, 1000.0], "lev_l": [100.0, 50.0], "lev_s": [400.0, 0.0],
                       "am_l": [600.0, 600.0], "am_s": [100.0, 100.0]})
    t = st.tff_measures(df)
    assert t["lev_ratio"].iloc[0] == 0.25 and pd.isna(t["lev_ratio"].iloc[1])   # kein Short -> kein Verhaeltnis
    assert t["lev_net"].iloc[0] == -30.0 and t["am_net"].iloc[0] == 50.0


def test_main_schreibt_json(tmp_path, monkeypatch):
    idx = pd.date_range("2010-01-01", periods=60, freq="QS")
    monkeypatch.setattr(st, "OUT", tmp_path)
    monkeypatch.setattr(st.ds, "fred", lambda sid, refresh=False: pd.Series(range(1000, 1060), index=idx, dtype=float))
    monkeypatch.setattr(st, "finra_margin", lambda refresh: _finra([1000.0 + i for i in range(40)], "2020-01-01"))
    monkeypatch.setattr(st, "firm_short_series", lambda: [{"d": ["2025-01-15"], "v": [2.0]}] * 400)
    monkeypatch.setattr(st, "finra_totals", lambda d, r: {"NYSE": 2e9, "NNM": 3e9})
    w = pd.date_range("2010-01-05", periods=30, freq="W-TUE")
    monkeypatch.setattr(st, "tff", lambda code, refresh: pd.DataFrame(
        {"oi": 1000.0, "lev_l": 100.0, "lev_s": 200.0, "am_l": 500.0, "am_s": 100.0}, index=w))
    assert st.main(refresh=False) == 0
    import json
    d = json.loads((tmp_path / "stimmung.json").read_text(encoding="utf-8"))
    assert list(d["charts"]) == st.ORDER and d["missing"] == [] and "kein Signal" in d["hinweis"]
    assert set(d["charts"]["margin"]["series"]) == {"FINRA", "Z1"}
    assert d["charts"]["short_exch"]["now"]["NASDAQ"]["v"] == 3.0
    assert set(d["charts"]["lev_ratio"]["series"]) == {"ES", "NQ"} and d["charts"]["short"]["now"]["MED"]["v"] == 2.0
