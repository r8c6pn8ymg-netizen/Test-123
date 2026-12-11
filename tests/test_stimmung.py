"""Block "Marktstimmung USA" (stimmung.py): Rechenwege gegen Handrechnung."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import stimmung as st  # noqa: E402


def test_margin_mrd_bip_und_vorjahr():
    q = pd.to_datetime(["2024-01-01", "2024-04-01", "2024-07-01", "2024-10-01", "2025-01-01"])
    m = pd.Series([100_000, 110_000, 120_000, 130_000, 150_000.0], index=q)     # Mio. $
    g = pd.Series([20_000, 20_000, 20_000, 20_000, 25_000.0], index=q)         # Mrd. $
    r = st.margin_measures(m, g)
    assert r["margin"].iloc[-1] == 150.0
    assert r["margin_bip"].iloc[0] == pytest.approx(100 * 100 / 20_000)
    assert r["margin_bip"].iloc[-1] == pytest.approx(100 * 150 / 25_000)
    assert list(r["margin_yoy"].index) == [q[-1]] and r["margin_yoy"].iloc[0] == pytest.approx(50.0)


def test_margin_bip_nur_gleiches_quartal():
    m = pd.Series([1000.0, 2000.0], index=pd.to_datetime(["2025-01-01", "2025-04-01"]))
    g = pd.Series([10.0], index=pd.to_datetime(["2025-01-01"]))
    assert list(st.margin_measures(m, g)["margin_bip"].index) == [pd.Timestamp("2025-01-01")]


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
    monkeypatch.setattr(st, "firm_short_series", lambda: [{"d": ["2025-01-15"], "v": [2.0]}] * 400)
    w = pd.date_range("2010-01-05", periods=30, freq="W-TUE")
    monkeypatch.setattr(st, "tff", lambda code, refresh: pd.DataFrame(
        {"oi": 1000.0, "lev_l": 100.0, "lev_s": 200.0, "am_l": 500.0, "am_s": 100.0}, index=w))
    assert st.main(refresh=False) == 0
    import json
    d = json.loads((tmp_path / "stimmung.json").read_text(encoding="utf-8"))
    assert list(d["charts"]) == st.ORDER and d["missing"] == [] and "kein Signal" in d["hinweis"]
    assert set(d["charts"]["lev_ratio"]["series"]) == {"ES", "NQ"} and d["charts"]["short"]["now"]["MED"]["v"] == 2.0
