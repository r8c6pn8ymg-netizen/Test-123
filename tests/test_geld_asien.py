"""Geldmenge Japan/China (geld_asien.py): Tabellen der PBoC lesen und M1 über die Neuabgrenzung 2025 verketten."""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))

import geld_asien as ga  # noqa: E402


def _tab(year, m2, m1, m0, note=""):
    kopf = "".join(f"<td>{year}.{m:02d}</td>" for m in range(1, 13))
    def zeile(lab, vals):
        return "<tr><td></td><td>" + lab + "</td>" + "".join(f"<td>{v}</td>" for v in vals) + "</tr>"
    return (f"<table><tr><td>货币供应量</td></tr><tr><td>项目 Item</td>{kopf}</tr>"
            + zeile("货币和准货币（M2）", m2) + "<tr><td>Money &amp; Quasi-money</td></tr>"
            + zeile("货币（M1）", m1) + zeile("流通中货币（M0）", m0) + note + "</table>").encode("gb18030")


def test_pbc_tabelle_und_m1_verkettung():
    # 2023: alte Abgrenzung; 2024 alte Stände (sollen für M1 NICHT verwendet werden); 2025: neue Abgrenzung mit
    # Fußnote (vergleichbare Stände/Raten 2024), Dezember noch leer
    t23 = _tab(2023, [1] * 12, [100.0] * 12, [10.0] * 12)
    t24 = _tab(2024, [1] * 12, [90.0] * 12, [11.0] * 12)
    note = ("<tr><td>注：中国人民银行自统计2025年1月份数据起，启用新修订的狭义货币（M1）统计口径。</td></tr>"
            "<tr>" + "".join(f"<td>2024.{m:02d}</td>" for m in range(1, 13)) + "</tr>"
            "<tr><td>余额（亿元）</td>" + "<td>200</td>" * 12 + "</tr>"
            "<tr><td>同比增速</td>" + "<td>3.3%</td>" * 11 + "<td>1.2%</td></tr>")
    t25 = _tab(2025, [1] * 12, ["1,010.0"] * 11 + [""], [12.1] * 11 + [""], note)
    p23, p24, p25 = (ga.parse_tabelle(t) for t in (t23, t24, t25))
    assert p23["M1"]["2023-01"] == 100.0 and len(p23["M0"]) == 12 and "m1_vgl" not in p23
    assert len(p25["M1"]) == 11 and p25["M1"]["2025-11"] == 1010.0 and "2025-12" not in p25["M1"]
    assert p25["m1_vgl"]["2024-12"] == 200 and p25["m1_vgl_rate"]["2024-12"] == 1.2
    # 2022 als Basis für 2023
    t22 = _tab(2022, [1] * 12, [80.0] * 12, [8.0] * 12)
    store = {"jahre": {str(y): ga.parse_tabelle(t) for y, t in ((2022, t22), (2023, t23), (2024, t24), (2025, t25))}}
    old_ab, ga.M1_AB = ga.M1_AB, "2023-01-01"
    try:
        s = ga.pbc_series(store)
    finally:
        ga.M1_AB = old_ab
    m1, m0 = s["M1"], s["M0"]
    assert m1["2023-06-01"] == pytest.approx(25.0)                      # 100 / 80 - 1, alte Abgrenzung
    assert m1["2024-06-01"] == 3.3 and m1["2024-12-01"] == 1.2           # amtliche vergleichbare Raten aus der Fußnote
    assert m1["2025-03-01"] == pytest.approx(405.0)                      # 1010 / 200 (vergleichbar) - 1, nicht / 90
    assert m1.index[-1] == pd.Timestamp("2025-11-01") and m1.attrs["luecken"]
    assert m0["2025-01-01"] == pytest.approx(10.0) and m0["2024-01-01"] == pytest.approx(10.0)
    assert m0.index[0] == pd.Timestamp("2023-01-01")


def test_pbc_ohne_fussnote_kein_m1():
    """Fehlt die Fußnote zur neuen Abgrenzung, wird M1 nicht über den Bruch hinweg gerechnet (Fehler statt Sprung)."""
    store = {"jahre": {"2024": ga.parse_tabelle(_tab(2024, [1] * 12, [90.0] * 12, [11.0] * 12)),
                       "2025": ga.parse_tabelle(_tab(2025, [1] * 12, [180.0] * 12, [12.0] * 12))}}
    with pytest.raises(ValueError):
        ga.pbc_series(store)
