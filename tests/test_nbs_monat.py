"""China-Monatswerte aus den NBS-Pressemitteilungen: Berichtsmonat, Vorzeichen, Mehrmonatswerte bleiben leer."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import nbs_monat as nm  # noqa: E402

KOPF = "<p>（ {y} 年 {m} 月 {d} 日）</p><p>国家统计局</p>"


def test_monatsbericht_werte_und_berichtsmonat():
    page = (KOPF.format(y=2026, m=11, d=16) + "<p>10 月份，全国规模以上工业增加值同比增长 4.8% ，环比增长 0.21% 。</p>"
            "<p>1 — 10 月份，社会消费品零售总额 416464 亿元，同比增长 1.0% 。10 月份，社会消费品零售总额 46463 亿元，"
            "同比增长 0.4% 。</p><p>1 — 10 月份，全国城镇调查失业率平均值为 5.2% 。10 月份，全国城镇调查失业率为 5.1% 。</p>"
            "<p>10 月份，全国居民消费价格（ CPI ）同比上涨 0.7% 。扣除食品和能源价格后的核心 CPI 同比上涨 0.8% 。</p>")
    r = nm.parse_release(page)
    assert r == dict(ref="2026-10", released="2026-11-16", prod=4.8, retail=0.4, unr=5.1, core=0.8)


def test_dezember_im_januar_vorzeichen_und_mehrmonatskern():
    page = (KOPF.format(y=2023, m=1, d=17) + "<p>12月份，规模以上工业增加值同比下降1.3%。12月份，社会消费品零售总额"
            "40542亿元，同比下降1.8%。12月份，全国城镇调查失业率为5.5%。</p>"
            "<p>全年，全国居民消费价格同比上涨2.0%。扣除食品和能源价格后的核心CPI同比上涨0.9%。</p>")
    r = nm.parse_release(page)
    # Bericht im Januar -> Dezember des Vorjahres; „下降“ -> negativ; Kern nur als Jahresdurchschnitt -> leer
    assert (r["ref"], r["prod"], r["retail"], r["unr"], r["core"]) == ("2022-12", -1.3, -1.8, 5.5, None)


def test_quartalsbericht_nimmt_monatswerte_nicht_quartal():
    page = (KOPF.format(y=2025, m=7, d=15) + "<p>二季度，规模以上工业增加值同比增长6.4%。其中，4月份规模以上工业增加值"
            "同比增长6.1%；5月份增长5.8%；6月份增长6.8%。</p><p>6月份，全国城镇调查失业率为5.0%。</p>"
            "<p>上半年，扣除食品和能源价格后的核心 CPI 同比上涨0.4%。其中，6月份核心 CPI 同比上涨0.7%。</p>")
    r = nm.parse_release(page)
    assert (r["ref"], r["prod"], r["unr"], r["core"]) == ("2025-06", 6.8, 5.0, 0.7)


def test_januar_februar_zusammen_beim_februar():
    page = (KOPF.format(y=2025, m=3, d=17) + "<p>1-2月份，全国规模以上工业增加值同比增长5.9%。从环比看，2月份规模以上"
            "工业增加值比上月增长0.51%。1-2月份，社会消费品零售总额83731亿元，同比增长4.0%。2月份，全国城镇调查失业率为"
            "5.4%。1-2月份，全国居民消费价格同比下降0.1%。扣除食品和能源价格后的核心 CPI 同比上涨0.3%。</p>")
    r = nm.parse_release(page)
    assert (r["ref"], r["prod"], r["retail"], r["unr"], r["core"]) == ("2025-02", 5.9, 4.0, 5.4, None)


def test_kein_monatsbericht_und_liste():
    assert nm.parse_release(KOPF.format(y=2026, m=2, d=28) + "<p>2025年国民经济和社会发展统计公报</p>") is None
    lst = ('<a href="./202611/t20261116_1965844.html" title="x">10月份国民经济运行总体平稳</a>'
           '<a href="./202602/t20260228_1962662.html">中华人民共和国2025年国民经济和社会发展统计公报</a>'
           '<a href="./202607/t20260715_1964121.html">上半年经济运行在合理区间</a>'
           '<a href="./202611/t20261116_1965842.html">2026年10月份规模以上工业增加值增长4.8%</a>')
    assert list(nm.parse_list(lst)) == ["https://www.stats.gov.cn/sj/zxfb/202611/t20261116_1965844.html",
                                        "https://www.stats.gov.cn/sj/zxfb/202607/t20260715_1964121.html"]


def test_reihen_monatsanfang_neueste_mitteilung_gewinnt():
    v = nm.VERSION
    st = {"a": dict(ref="2026-09", released="2026-10-19", prod=5.5, unr=5.2, core=1.0, retail=1.1, v=v),
          "b": dict(ref="2026-09", released="2026-10-25", prod=5.6, unr=5.2, core=None, retail=1.1, v=v), "c": {},
          "alt": dict(ref="2026-08", released="2026-10-19", prod=9.9)}            # älterer Leser: zählt nicht
    s = nm.series(st)
    assert s["prod"].to_dict() == {pd.Timestamp("2026-09-01"): 5.6}
    assert s["core"].to_dict() == {pd.Timestamp("2026-09-01"): 1.0}


def test_update_liest_alte_staende_neu_und_bricht_dann_ab(monkeypatch, tmp_path):
    monkeypatch.setattr(nm, "PATH", tmp_path / "nbs.json")
    monkeypatch.setattr(nm, "KOMPLETT", tmp_path / "nbs_komplett")
    rel = (KOPF.format(y=2026, m=11, d=16) + "<p>10月份，全国规模以上工业增加值同比增长4.8%。10月份，全国城镇调查失业率为5.1%。</p>")
    lst = '<script>createPageHTML(3, 0, "index", "html")</script><a href="./202611/t20261116_1.html">10月份国民经济运行</a>'
    calls = []

    def fake(url):
        calls.append(url)
        return rel if url.endswith("_1.html") else lst
    monkeypatch.setattr(nm, "_get", fake)
    nm._save({"https://www.stats.gov.cn/sj/zxfb/202611/t20261116_1.html": {"ref": "2026-09", "released": "2026-11-16",
                                                                           "prod": 9.9}})   # alter Leser, ohne Version
    st = nm.update()
    r = st["https://www.stats.gov.cn/sj/zxfb/202611/t20261116_1.html"]
    assert (r["ref"], r["prod"], r["unr"], r["v"]) == ("2026-10", 4.8, 5.1, nm.VERSION)
    calls.clear()
    nm.update()                                     # nichts Neues: drei Listenseiten, keine Mitteilung
    assert calls == [nm.LIST, nm.LIST + "index_1.html", nm.LIST + "index_2.html"]


def test_update_nicht_ladbare_mitteilung_spaeter_einzeln(monkeypatch, tmp_path):
    monkeypatch.setattr(nm, "PATH", tmp_path / "nbs.json")
    monkeypatch.setattr(nm, "KOMPLETT", tmp_path / "nbs_komplett")
    lst = '<script>createPageHTML(1, 0, "index", "html")</script><a href="./202611/t20261116_1.html">10月份国民经济运行</a>'
    rel = KOPF.format(y=2026, m=11, d=16) + "<p>10月份，全国规模以上工业增加值同比增长4.8%。</p>"
    state = {"down": True}

    def fake(url):
        if url.endswith("_1.html"):
            if state["down"]:
                raise TimeoutError("langsam")
            return rel
        return lst
    monkeypatch.setattr(nm, "_get", fake)
    u = "https://www.stats.gov.cn/sj/zxfb/202611/t20261116_1.html"
    assert nm.update()[u].get("ref") is None and nm.series(nm.load())["prod"].empty
    state["down"] = False
    assert nm.update()[u]["ref"] == "2026-10"


def test_update_veralteter_stand_liest_alle_seiten(monkeypatch, tmp_path):
    monkeypatch.setattr(nm, "PATH", tmp_path / "nbs.json")
    monkeypatch.setattr(nm, "KOMPLETT", tmp_path / "nbs_komplett")
    pages = {nm.LIST: '<script>createPageHTML(6, 0, "index", "html")</script>'}
    pages[nm.LIST + "index_5.html"] = '<a href="./202201/t20220117_9.html">2021年国民经济持续恢复</a>'
    rel = (KOPF.format(y=2022, m=1, d=17) + "<p>12月份，规模以上工业增加值同比增长4.3%。</p>")
    monkeypatch.setattr(nm, "_get", lambda u: pages.get(u, rel if u.endswith("_9.html") else ""))
    u9 = "https://www.stats.gov.cn/sj/zxfb/202201/t20220117_9.html"
    nm._save({u9: {"ref": "2021-11", "released": "2022-01-17", "prod": 1.0}})   # alter Leser auf der letzten Seite
    assert nm.update()[u9]["ref"] == "2021-12"


def test_reihen_luecken_bleiben_nan():
    st = {"a": dict(ref="2026-01", released="2026-02-15", prod=5.0, v=nm.VERSION),
          "b": dict(ref="2026-04", released="2026-05-15", prod=4.0, v=nm.VERSION)}
    s = nm.series(st)["prod"]
    assert len(s) == 4 and s.isna().sum() == 2 and s.attrs["luecken"]


def test_abgebrochenes_erstladen_wird_vollstaendig_nachgeholt(monkeypatch, tmp_path):
    """Bricht die Liste beim ersten Laden ab, gilt der Teilstand nicht als vollständig: der nächste Lauf liest wieder
    alle Seiten (sonst fehlten die älteren Monatsberichte dauerhaft). Erst danach reichen drei ruhige Seiten."""
    monkeypatch.setattr(nm, "PATH", tmp_path / "nbs.json")
    monkeypatch.setattr(nm, "KOMPLETT", tmp_path / "nbs_komplett")
    pages = {nm.LIST: '<script>createPageHTML(6, 0, "index", "html")</script>'
                      '<a href="./202611/t20261116_1.html">10月份国民经济运行</a>'}
    pages[nm.LIST + "index_5.html"] = '<a href="./202201/t20220117_9.html">2021年国民经济持续恢复</a>'
    neu = KOPF.format(y=2026, m=11, d=16) + "<p>10月份，全国规模以上工业增加值同比增长4.8%。</p>"
    alt = KOPF.format(y=2022, m=1, d=17) + "<p>12月份，规模以上工业增加值同比增长4.3%。</p>"
    state = {"kaputt": True}
    calls = []

    def fake(u):
        calls.append(u)
        if u.endswith("_1.html"):
            return neu
        if u.endswith("_9.html"):
            return alt
        if state["kaputt"] and u == nm.LIST + "index_2.html":
            raise TimeoutError("Liste bricht ab")
        return pages.get(u, "")
    monkeypatch.setattr(nm, "_get", fake)
    u9 = "https://www.stats.gov.cn/sj/zxfb/202201/t20220117_9.html"
    st = nm.update()
    assert u9 not in st and not nm.KOMPLETT.exists()
    state["kaputt"] = False
    st = nm.update()                                 # Teilstand vorhanden, aber nicht vollständig: alle Seiten
    assert st[u9]["ref"] == "2021-12" and nm.KOMPLETT.exists()
    calls.clear()
    nm.update()                                      # jetzt vollständig: nach drei ruhigen Seiten Schluss
    assert calls == [nm.LIST, nm.LIST + "index_1.html", nm.LIST + "index_2.html"]
