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


def test_statsnz_ical_zeit_neuseeland():
    ics = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART;TZID=Pacific/Auckland:20270122T104500\r\n"
           "SUMMARY:Consumers price index: December 2026 quarter\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\n"
           "DTSTART;TZID=Pacific/Auckland:20270123T104500\r\nSUMMARY:Building consents issued: December 2026\r\n"
           "END:VEVENT\r\nEND:VCALENDAR\r\n")
    e = w.parse_statsnz(ics)
    # 22.01. 10:45 Auckland (Sommerzeit, UTC+13) = 21.01. 22:45 Berlin
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in e] == [("NZD", "cpi", "2027-01-21", "22:45")]


def test_destatis_wochenvorschau_zeit_und_anker():
    row = '<tr><td>1</td><td>{evas}</td><td>{t}</td><td>Nov 2026</td><td>{d}</td></tr>'
    page = ('<table class="l-press-weekly-preview">'
            + row.format(evas="61111", t="Verbraucherpreisindex, Dezember 2026", d="6. Januar 2027")
            + row.format(evas="42153", t="Auftragseingang im Verarbeitenden Gewerbe 10:00 Uhr", d="7. Januar 2027")
            + row.format(evas="", t="25 Jahre Euro-Bargeld: Verbraucherpreise", d="7. Januar 2027")
            + "</table>")
    e = w.parse_destatis(page)
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in e] == [("DEU", "cpi", "2027-01-06", "08:00"),
                                                                     ("DEU", "ord", "2027-01-07", "10:00")]


def test_zew_und_sentix_termine():
    z = w.parse_zew("Released on the Following Dates (11:00 a.m. Frankfurt Time)\n19 January 2027\n16 February 2027")
    assert [(x["key"], x["date"], x["time"]) for x in z] == [("zew", "2027-01-19", "11:00"), ("zew", "2027-02-16", "11:00")]
    s = w.parse_sentix("<p>Montag, 11. Januar 2027 sentix Konjunkturindex um 10:30 Uhr</p>")
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in s] == [("EUR", "sentix", "2027-01-11", "10:30")]


def test_bfs_agenda_utc_und_titel():
    item = ('<li><a href="#"><time class="bfs-dam-feed-packages__date" datetime="{dt}">x</time>\n'
            '<span id="t" class="bfs-dam-feed-packages__title block">{t}</span></a></li>')
    page = "".join(item.format(dt=dt, t=t) for dt, t in [
        ("2027-01-05T07:30:00Z", "Landesindex der Konsumentenpreise im Dezember 2026"),
        ("2027-04-01T06:30:00Z", "Detailhandelsums&auml;tze im Februar 2027"),
        ("2027-02-18T07:30:00Z", "Produktions-, Auftrags- und Umsatzstatistik des sekundären Sektors im 4. Quartal 2026"),
        ("2027-02-25T07:30:00Z", "Beschäftigungsbarometer im 4. Quartal 2026"),
        ("2027-03-09T07:30:00Z", "Konjunkturentwicklung im 4. Quartal 2026")])
    e = w.parse_bfs(page)
    # Winter UTC+1, Sommer UTC+2: beide 08:30 deutscher Zeit; „Konjunkturentwicklung“ ist kein BIP und fehlt
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in e] == [
        ("CHF", "cpi", "2027-01-05", "08:30"), ("CHF", "retail", "2027-04-01", "08:30"),
        ("CHF", "prod", "2027-02-18", "08:30"), ("CHF", "unr", "2027-02-25", "08:30")]
    assert e[3]["label"].startswith("Beschäftigungsbarometer")


def test_z1_naechster_termin_mittag_washington():
    e = w.parse_z1("<p>The next Z.1 release will be March 11, 2027 at 12:00 noon.</p>")
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in e] == [("USD", "z1", "2027-03-11", "18:00")]
    assert w.parse_z1("<p>nichts</p>") == []


def test_destatis_leere_woche_ohne_warnung(monkeypatch):
    for name in ("eurostat", "ons", "jp_customs", "pmi", "statsnz", "zew", "sentix", "bfs", "z1"):
        monkeypatch.setattr(w, name, lambda: [w.ev("EUR", "cpi", date(2099, 1, 1), None, "UTC", "x")])
    for name in ("statcan", "abs_au", "nbs", "destatis"):
        monkeypatch.setattr(w, name, lambda today: [])
    _, warn = w.collect(date(2026, 12, 17))
    assert not any(x.startswith("Destatis") for x in warn)
    assert any(x.startswith("ABS") for x in warn)


def test_fehlwerte_der_quelle_entfernt_echter_einbruch_bleibt():
    md.FIXES.clear()
    idx = pd.date_range("1994-01-01", periods=12, freq="QS")
    v = [55, 55.5, 56, 56.2, 100.9, 99.7, 56.5, 57, 57.2, 57.5, 58, 58.3]
    out = md.drop_glitches(pd.Series(v, index=idx, dtype=float), ("retail", "NZD"))
    assert len(out) == 10 and idx[4] not in out.index and idx[5] not in out.index
    assert list(md.FIXES) == [("retail", "NZD")]
    md.FIXES.clear()
    crash = pd.Series([100, 101, 102, 60, 70, 85, 95, 100], index=pd.date_range("2020-01-01", periods=8, freq="MS"), dtype=float)
    assert md.drop_glitches(crash, ("retail", "GBP")).equals(crash) and not md.FIXES


def test_buffett_vergleichslinien():
    idx = pd.date_range("1947-10-01", periods=320, freq="QS")
    s = pd.Series(80.0, index=idx)
    s[pd.Timestamp("2000-01-01")] = 162.6
    s[pd.Timestamp("2026-04-01")] = 258.9
    refs = md.buffett_refs(s)
    assert [r["lab"] for r in refs][1:] == ["USA: Dotcom-Hoch 1. Q. 2000: 163 %", "USA: Rekord 2. Q. 2026: 259 %"]
    assert refs[0]["lab"].startswith("USA: Durchschnitt seit 1947")


def test_weltbank_jahreswerte_mit_luecke():
    raw = json.dumps([{"page": 1}, [
        {"country": {"id": "GB"}, "date": "2022", "value": 97.0}, {"country": {"id": "GB"}, "date": "2019", "value": None},
        {"country": {"id": "GB"}, "date": "2014", "value": 116.0}, {"country": {"id": "CH"}, "date": "2025", "value": 241.0}]]).encode()
    r = md.parse_worldbank(raw)
    gb = r["GB"]
    assert gb.index[0] == pd.Timestamp(2014, 12, 1) and gb.index[-1] == pd.Timestamp(2022, 12, 1) and len(gb) == 9
    assert gb.isna().sum() == 7 and gb.iloc[-1] == 97.0     # 2015–2021 leer: die Linie bricht ab, nichts geschätzt
    assert r["CH"].tolist() == [241.0]


def test_buffett_termine_nur_usa(tmp_path):
    p = tmp_path / "w.json"
    p.write_text(json.dumps({"events": [
        dict(cc="USD", key="z1", date="2027-03-11", time="17:00", label="Z.1", src="fed"),
        dict(cc="CHF", key="gdp", date="2027-03-01", time="08:30", label="BIP", src="seco")]}), encoding="utf-8")
    out = md.next_dates({"buffett": {}, "gdp": {}}, p, today="2026-12-17")
    assert list(out["buffett"]) == ["USD"] and list(out["gdp"]) == ["CHF"]


def test_ifo_termine_englische_seite():
    page = ("<h2>Upcoming Release Dates</h2><ul><li>25 January 2027 10:30 CET/CEST</li>"
            "<li>26 July 2027 10:30 CET/CEST</li></ul><p>Information on the ifo Business Climate Index</p>")
    e = w.parse_ifo(page)
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in e] == [
        ("DEU", "ifo", "2027-01-25", "10:30"), ("DEU", "ifo", "2027-07-26", "10:30")]
    assert e[0]["title"] == "Deutschland: ifo-Geschäftsklima"
    assert w.parse_ifo("<p>25 January 2027 10:30 CET/CEST</p>") == []      # ohne Abschnitt nichts raten


def test_seco_kalender_und_arbeitsmarkt():
    page = ("<h2>Publikationskalender</h2><p>Provisorische Termine</p><p>4. Quartal 2026</p>"
            "<p>Montag, 1. März 2027, 9:00 Uhr</p><p>2. Quartal 2027</p><p>Donnerstag, 2. September 2027, 9:00 Uhr</p>"
            "<p>Vorabzugänge … Freitag, 3. Dezember 2027, 9:00 Uhr</p>")
    e = w.parse_seco_kalender(page, "gdp")
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in e] == [
        ("CHF", "gdp", "2027-03-01", "09:00"), ("CHF", "gdp", "2027-09-02", "09:00")]
    alq = ('<p><strong>Provisorischer Kalender 2026</strong></p><ul class="list"><li><span>08.01.2027</span></li>'
           '<li><span>05.02.2027</span></li></ul><ul><li><span>01.01.2020</span></li></ul>')
    e = w.parse_seco_arbeitsmarkt(alq)
    assert [(x["key"], x["date"], x["time"]) for x in e] == [("unr", "2027-01-08", None), ("unr", "2027-02-05", None)]


def test_meti_produktion_und_handel_zeit_tokio():
    pdf = ("November Preliminary Report Date of release\uff1a   8: 50  December 28, 2026\n"
           "Revised Report Date of release\uff1a  13: 30  January 18, 2027\n"
           "2027 January Preliminary Report Date of release\uff1a  8: 50  February 26, 2027")
    e = w.parse_meti_iip(pdf)
    # 8:50 Tokio = 0:50 deutscher Zeit (Winter); revidierte Werte sind nicht dabei
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in e] == [
        ("JPY", "prod", "2026-12-28", "00:50"), ("JPY", "prod", "2027-02-26", "00:50")]
    e = w.parse_meti_handel("<p>The Preliminary Report for November will be published on December 28, 2026 at 8:50 a.m.</p>")
    assert [(x["key"], x["date"], x["time"]) for x in e] == [("retail", "2026-12-28", "00:50")]
    assert w.parse_meti_handel("<p>nichts</p>") == []


def test_kof_medienagenda_nur_barometer_utc():
    raw = json.dumps([
        {"topic": {"expressiveID": "kofbaro"}, "dateTime": "2026-12-30T08:00:00+00:00"},
        {"topic": {"expressiveID": "kofbaro"}, "dateTime": "2027-03-30T07:00:00+00:00"},
        {"topic": {"expressiveID": "mpc"}, "dateTime": "2026-12-17T16:30:00+00:00"}])
    e = w.parse_kof(raw)
    # Winter 08:00 UTC und Sommer 07:00 UTC sind beide 09:00 deutscher Zeit; andere Themen fehlen
    assert [(x["cc"], x["key"], x["date"], x["time"]) for x in e] == [
        ("CHF", "kof", "2026-12-30", "09:00"), ("CHF", "kof", "2027-03-30", "09:00")]
