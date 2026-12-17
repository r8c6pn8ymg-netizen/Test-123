"""Terminleser der anderen Laender (termine_welt.py) und neue Makro-Grafiken (makro_daten.py): kuenstliche Seiten im
Format der offiziellen Kalender, kein Netz."""
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import makro_daten as md  # noqa: E402
import termine as tm  # noqa: E402
import termine_welt as w  # noqa: E402

ICS = """BEGIN:VCALENDAR\r
BEGIN:VEVENT\r
DTSTART;VALUE=DATE:20270108\r
SUMMARY:Retail trade\r
X-CATEGORY:Data release\\,Euro indicators release\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART;VALUE=DATE:20270109\r
SUMMARY:Retail trade\r
X-CATEGORY:Statistics Explained\r
END:VEVENT\r
BEGIN:VEVENT\r
DTSTART;VALUE=DATE:20270729\r
SUMMARY:Flash estimate inflation euro area\r
X-CATEGORY:Data release\\,Euro indicators release\r
END:VEVENT\r
END:VCALENDAR\r
"""


def test_eurostat_nur_euro_indikatoren_11_uhr():
    e = w.parse_eurostat(ICS)
    assert [(x["key"], x["date"], x["time"]) for x in e] == [("retail", "2027-01-08", "11:00"), ("cpi", "2027-07-29", "11:00")]
    assert all(x["cc"] == "EUR" and x["src"] == "Eurostat" for x in e)


def test_ons_titel_zeit_und_keine_zeitreihen():
    page = ("<p>Add to calendar Retail sales, Great Britain: December 2026 Release date: 22 January 2027 7:00am | Confirmed "
            "Retail sales, Great Britain: December 2026 time series Release date: 22 January 2027 7:00am | Confirmed "
            "Retail Sales ; Great Britain: July 2027 Release date: 20 August 2027 7:00am | Provisional</p>")
    e = w.parse_ons(page, w.ONS[0][2], "retail")
    assert [(x["date"], x["time"]) for x in e] == [("2027-01-22", "08:00"), ("2027-08-20", "08:00")]   # London und Berlin stellen gleich um


def test_statcan_tage_und_jahreswechsel():
    page = ("Upcoming releases December 28 to January 8 . . December 30 Retail trade, October 2026 (A B, 613-404-1818 ) "
            "January 7 (lockup) Labour Force Survey, December 2026 (C D, 343-553-3893 ) Wholesale trade, November 2026 "
            "(E F, 343-571-4172 )")
    e = w.parse_statcan(page, date(2026, 12, 28))
    assert [(x["key"], x["date"], x["time"]) for x in e] == [("retail", "2026-12-30", "14:30"), ("unr", "2027-01-07", "14:30")]


def test_abs_utc_zeit_und_titel():
    page = ('<time datetime="2027-01-11T00:30:00Z" class="datetime">Monday 11 January 2027 11:30am AEDT</time></span></div>'
            '<div><h3 class="field-content event-name"> International Trade in Goods</h3>'
            '<time datetime="2027-01-12T00:30:00Z">x</time><h3 class="field-content event-name">Overseas Migration</h3>')
    e = w.parse_abs(page)
    assert [(x["key"], x["date"], x["time"]) for x in e] == [("trade", "2027-01-11", "01:30")]


def test_japan_zoll_dritter_termin_ist_monatszahl():
    page = ("Monthly Data Export 2026 Nov. Nov.27 Dec.8 Dec.16 Dec.25 Dec. Dec.25 Jan.8,2027 Jan.21,2027 Jan.28,2027 "
            "Calendar Year(Jan. - Dec.) ー ー Jan.21,2027 Jan.28,2027 2027 Jan. Jan.28,2027 Feb.5,2027 Feb.17,2027 Feb.25,2027 "
            "Trade Statistics (Revised")
    e = w.parse_jp_customs(page)
    assert [x["date"] for x in e] == ["2026-12-16", "2027-01-21", "2027-02-17"]
    assert e[0]["time"] == "00:50"                                     # 8:50 Tokio = 0:50 deutscher Zeit


def test_nbs_zeile_wirtschaftsdaten():
    cells = "".join(f"<td>{c}</td>" for c in ["1", "National Economic Performance", "19/Mon", "……", "16/Mon"] + ["……"] * 9)
    e = w.parse_nbs(f"<table><tr>{cells}</tr></table>", 2027)
    assert [(x["date"], x["time"]) for x in e] == [("2027-01-19", "03:00"), ("2027-03-16", "03:00")]


def test_pmi_kalender_laender_und_arten():
    page = ("Calendar Upcoming 2026 December 29 06:00 UTC S&P Global Russia Manufacturing PMI 2027 January 04 00:30 UTC "
            "S&P Global Japan Manufacturing PMI 01:45 UTC RatingDog China General Manufacturing PMI 14:45 UTC S&P Global US "
            "Manufacturing PMI January 06 09:00 UTC S&P Global Eurozone Composite PMI 09:30 UTC S&P Global UK Services PMI "
            "09:30 UTC S&P Global Europe Sector PMI January 23 14:45 UTC S&P Global Flash US PMI")
    e = w.parse_pmi(page)
    assert [(x["cc"], x["key"], x["date"]) for x in e] == [
        ("JPY", "pmi_m", "2027-01-04"), ("CNY", "pmi_m", "2027-01-04"), ("EUR", "pmi_c", "2027-01-06"),
        ("GBP", "pmi_s", "2027-01-06"), ("USD", "pmi_f", "2027-01-23")]   # USA nur Flash (ISM steht schon im Kalender)


def test_lpr_regel_wochenende():
    assert w.lpr_dates(date(2027, 2, 1), date(2027, 3, 31)) == [date(2027, 2, 22), date(2027, 3, 22)]   # 20.2./20.3. Sa


def test_collect_quelle_faellt_aus_nur_warnung(monkeypatch):
    monkeypatch.setattr(w, "eurostat", lambda: (_ for _ in ()).throw(OSError("weg")))
    for n in ("ons", "jp_customs", "pmi"):
        monkeypatch.setattr(w, n, lambda: [])
    monkeypatch.setattr(w, "statcan", lambda t: [w.ev("CAD", "retail", date(2027, 1, 5), None, "UTC", "x")])
    monkeypatch.setattr(w, "abs_au", lambda t: [])
    monkeypatch.setattr(w, "nbs", lambda t: [])
    ev, warn = w.collect(date(2027, 1, 1))
    assert any(x["cc"] == "CAD" for x in ev) and any(x["key"] == "lpr" for x in ev)
    assert any(x.startswith("Eurostat:") for x in warn) and any(x.startswith("ONS:") for x in warn)


def test_build_nimmt_andere_laender_und_lpr_auf():
    welt = [dict(cc="DEU", key="pmi_m", date="2026-12-15", time="09:55", label="x", src="S&P", imp=2, title="Deutschland: PMI",
                 note=None),
            dict(cc="CNY", key="lpr", date="2026-12-21", time="02:00", label="x", src="Regel", imp=3, title="Volksbank", note="n")]
    t = tm.build(today=date(2026, 12, 14), fred_rows=[], pages={"Census": [], "BEA": [], "Fed-G.17": []}, get=lambda s: None,
                 welt=welt)
    de = [e for e in t["events"] if e["title"] == "Deutschland: PMI"]
    assert de and de[0]["ccy"] == "EUR" and de[0]["kind"] == "data"
    assert any(e["kind"] == "cb" and e["ccy"] == "CNY" for e in t["events"])
    assert any(c["ccy"] == "CNY" and c.get("rule") for c in t["next_cb"])


def test_vorjahresveraenderung_auch_bei_wechsel_quartal_monat():
    s = pd.Series([100.0, 104.0, 110.0, 111.0], index=pd.to_datetime(["2024-01-01", "2024-04-01", "2025-01-01", "2025-04-01"]))
    y = md.yoy(s)
    assert list(y.index) == [pd.Timestamp("2025-01-01"), pd.Timestamp("2025-04-01")]
    assert abs(y.iloc[0] - 10.0) < 1e-9 and abs(y.iloc[1] - (111 / 104 - 1) * 100) < 1e-9


def test_naechste_termine_je_grafik(tmp_path):
    f = tmp_path / "termine_welt.json"
    f.write_text(json.dumps({"events": [
        dict(cc="EUR", key="retail", date="2027-01-08", time="11:00", label="Einzelhandelsumsätze", src="Eurostat"),
        dict(cc="EUR", key="retail", date="2027-02-05", time="11:00", label="Einzelhandelsumsätze", src="Eurostat"),
        dict(cc="EUR", key="retail", date="2026-12-01", time="11:00", label="alt", src="Eurostat"),
        dict(cc="JPY", key="pmi_m", date="2027-01-04", time="01:30", label="PMI", src="S&P")],
        "next_cb": [dict(ccy="EUR", bank="EZB", src="ecb", upcoming=[dict(date="2027-02-04", time="14:15")])]}))
    n = md.next_dates({"retail": {}, "sent": {}, "rate": {}}, path=f, today="2026-12-17")
    assert n["retail"]["EUR"] == [dict(d="2027-01-08", t="11:00", lab="Einzelhandelsumsätze", src="Eurostat")]
    assert n["sent"]["JPY"][0]["d"] == "2027-01-04" and n["rate"]["EUR"][0]["lab"] == "EZB: Zinsentscheid"
    assert md.next_dates({"retail": {}}, path=tmp_path / "fehlt.json") == {}
