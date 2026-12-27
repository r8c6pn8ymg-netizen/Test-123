"""Dienstleistungspreise, Arbeitsmarkt, Löhne (makro_daten.load_arbeit) und China-CPI-Mitteilung (nbs_monat)."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import makro_daten as md  # noqa: E402
import nbs_monat as nm  # noqa: E402

CPI = ("<html><body><p>2026年11月份居民消费价格同比上涨0.6%</p><p>2026年11月份，全国居民消费价格同比上涨0.6%。"
       "其中，城市上涨0.7%，农村上涨0.6%；食品价格下降3.7%，非食品价格上涨1.6%；消费品价格上涨0.4%，"
       "服务价格上涨1.0%。1—11月平均，全国居民消费价格比上年同期上涨0.9%。11月份，全国居民消费价格环比下降0.2%。"
       "其中，…服务价格下降0.1%。</p></body></html>")


def test_cpi_mitteilung_dienstleistungen():
    r = nm.parse_cpi(CPI, "https://www.stats.gov.cn/sj/zxfb/202612/t20261209_1966050.html")
    assert r == {"ref": "2026-11", "released": "2026-12-09", "svc": 1.0}      # Vorjahr, nicht Vormonat (−0,1)
    neg = CPI.replace("服务价格上涨1.0%", "服务价格下降0.3%")
    assert nm.parse_cpi(neg, "")["svc"] == -0.3
    assert nm.parse_cpi("<p>2026年11月份工业生产者出厂价格同比上涨5.3%</p>") is None
    assert nm.parse_release(CPI) is None                       # kein Monatsbericht der Volkswirtschaft
    lst = '<a href="./202612/t20261209_1966050.html">2026年11月份居民消费价格同比上涨0.6%</a>'
    assert list(nm.parse_list(lst)) == ["https://www.stats.gov.cn/sj/zxfb/202612/t20261209_1966050.html"]


def test_reihe_svc_aus_cpi_mitteilungen():
    v = nm.VERSION
    st = {"a": dict(ref="2026-10", released="2026-11-10", svc=0.8, v=v),
          "b": dict(ref="2026-11", released="2026-12-09", svc=1.0, v=v),
          "c": dict(ref="2026-11", released="2026-12-15", prod=5.0, unr=5.1, core=1.2, retail=1.0, v=v)}
    s = nm.series(st)
    assert s["svc"].to_dict() == {pd.Timestamp("2026-10-01"): 0.8, pd.Timestamp("2026-11-01"): 1.0}
    assert s["prod"].iloc[-1] == 5.0                          # Monatsbericht unberührt


def test_neue_stellen_je_monat():
    m = pd.Series([100.0, 103, 101, 110], index=pd.date_range("2026-01-01", periods=4, freq="MS"))
    assert md.per_month(m).tolist() == [3.0, -2.0, 9.0]
    q = pd.Series([1000.0, 1030, 1021], index=pd.to_datetime(["2026-01-01", "2026-04-01", "2026-07-01"]))
    assert md.per_month(q).round(6).tolist() == [10.0, -3.0]   # Quartal: Veränderung ÷ 3 = je Monat
    # erst Quartals-, dann 30 Monatswerte: nur der Monatsteil zählt (kein Sprung am Übergang)
    qm = pd.concat([pd.Series([1.0, 2.0], index=pd.to_datetime(["2020-01-01", "2020-04-01"])),
                    pd.Series(range(30), index=pd.date_range("2020-07-01", periods=30, freq="MS"), dtype=float)])
    r = md.per_month(qm)
    assert r.index[0] == pd.Timestamp("2020-08-01") and (r == 1.0).all()


def test_schweiz_meldepflicht_bruch_leer():
    idx = pd.date_range("2017-01-01", "2022-12-01", freq="MS")
    g = md.ohne_bruch(pd.Series(1.0, index=idx), *md.CH_MELDEPFLICHT)
    assert g["2018-06-01"] == 1.0 and pd.isna(g["2018-07-01"]) and pd.isna(g["2020-12-01"]) and g["2021-01-01"] == 1.0


def test_zwei_jahre_hoch():
    idx = pd.date_range("2025-11-01", periods=14, freq="MS")
    us = pd.Series([4.0] * 6 + [4.5] + [4.2] * 7, index=idx)
    ez = pd.Series([2.0] * 13 + [2.3], index=idx)
    gb = pd.Series([4.0] * 12 + [4.681, 4.678], index=idx)
    t = md.zwei_jahre_hoch({"USD_2": us, "EUR_2": ez, "GBP_2": gb, "JPY_2": us.iloc[:5]},
                           {"USD": "USA", "EUR": "Euroraum", "GBP": "GB"})
    assert "GB 4,68 % (12/2026): am 12-Monats-Hoch" in t
    assert "USA 4,20 % (12/2026): 0,30 Pp unter dem Hoch von 4,50 % (05/2026)" in t
    assert "Euroraum 2,30 % (12/2026): neues 12-Monats-Hoch" in t
    assert "JPY" not in t and "Japan" not in t                 # zu kurze Reihe: kein Eintrag


def test_neue_grafiken_reihenfolge_und_luecken():
    o = md.ORDER
    assert o[o.index("core") + 1] == "svc" and o[o.index("unr") + 1:o.index("unr") + 4] == ["jobs", "neu", "wage"]
    assert len(o) == len(set(o)) and set(o) == set(md.CHARTS)
    for k in ("svc", "jobs", "neu", "wage"):
        assert md.CHARTS[k]["source"] and md.CHARTS[k]["explain"]
    assert ("svc", "JPY") not in md.GAPS and ("jobs", "CNY") in md.GAPS and ("wage", "neg") in md.GAPS


def test_estat_liste_und_dateien(tmp_path, monkeypatch):
    page = ('<td>表番号</td><td>3</td><td>財・サービス分類指数 前年同月比（1971年1月～最新月）</td><td>調査年月</td>'
            '<a href="/stat-search/file-download?statInfId=000040482956&amp;fileKind=1">CSV</a>'
            '<td>表番号</td><td>6</td><td>有効求人数（実数、季節調整値）</td><td>調査年月</td>'
            '<a href="/stat-search/file-download?statInfId=000040554880&amp;fileKind=0">EXCEL</a>')
    links = md.estat_links(page)
    assert links["有効求人数（実数、季節調整値）"].endswith("statInfId=000040554880&fileKind=0")
    csv = ("類・品目,総合,サービス\n類・品目符号(Group/Item code),0201,0220\n197001,,\n"
           "202610,2.3,1.4\n202611,2.5,-0.2\n").encode("cp932")
    monkeypatch.setattr(md, "estat_file", lambda *a, **k: csv)
    s = md.estat_cpi_services(False)
    assert s.to_dict() == {pd.Timestamp("2026-10-01"): 1.4, pd.Timestamp("2026-11-01"): -0.2}
