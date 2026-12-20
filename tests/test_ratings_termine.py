"""Ratings aus output/ratings.json (Daten statt Code) und Terminpruefung bei nicht erreichbarer Seite."""
import json
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import makro_daten as md  # noqa: E402
import pruefe_termine as pt  # noqa: E402


def test_ratings_ohne_datei_eingebaute_liste(tmp_path):
    assert md.load_ratings(tmp_path / "fehlt.json") == (md.RATINGS_ASOF, md.RATINGS)


def test_ratings_aus_datei(tmp_path):
    rows = [dict(md.RATINGS[0], sp="AA")]
    f = tmp_path / "ratings.json"
    f.write_text(json.dumps({"asof": "14.12.2026", "rows": rows}), encoding="utf-8")
    assert md.load_ratings(f) == ("14.12.2026", rows)


def test_ratings_falsches_format_eingebaute_liste(tmp_path):
    f = tmp_path / "ratings.json"
    for bad in ("{kaputt", json.dumps({"asof": "x", "rows": [{"land": "USA"}]}), json.dumps({"rows": []})):
        f.write_text(bad, encoding="utf-8")
        assert md.load_ratings(f) == (md.RATINGS_ASOF, md.RATINGS)


def test_frankreich_sp_ausblick_negativ():
    fr = next(r for r in md.RATINGS if r["land"] == "Frankreich")
    assert (fr["sp"], fr["sp_out"]) == ("A+", "negativ")


def test_fetch_notiert_nur_die_gesperrte_seite(monkeypatch):
    def page(name):
        if name == "boc":
            raise urllib.error.HTTPError(pt.URLS[name], 403, "Forbidden", None, None)
        return "inhalt " + name
    monkeypatch.setattr(pt, "page", page)
    monkeypatch.setattr(pt, "UNREACHABLE", {})
    assert pt.fetch("ecb") == "inhalt ecb"
    assert pt.fetch("boc") == ""
    assert list(pt.UNREACHABLE) == ["boc"] and "403" in pt.UNREACHABLE["boc"]


def test_fetch_laesst_echte_programmfehler_durch(monkeypatch):
    def page(name):
        raise KeyError(name)
    monkeypatch.setattr(pt, "page", page)
    try:
        pt.fetch("ecb")
    except KeyError:
        return
    raise AssertionError("KeyError wurde verschluckt")


def test_snb_renditen_neuer_wuerfel(monkeypatch):
    """Schweiz: Wuerfel rendeiduebm, nur Kategorie CHF (Eidgenossen), Laufzeit in Spalte D1."""
    csv = ('﻿"CubeId";"rendeiduebm"\n"PublishingDate";"2026-12-01 14:30"\n\n"Date";"D0";"D1";"Value"\n'
           '"2026-10";"CHF";"2J";"0.35"\n"2026-11";"CHF";"2J";"0.376"\n"2026-11";"KTA";"2J";"0.9"\n'
           '"2026-11";"CHF";"10J";"0.583"\n').encode("utf-8")
    seen = []
    monkeypatch.setattr(md, "_csv", lambda name, url, refresh: seen.append(url) or csv)
    y = md.yields_ch(False)
    assert "rendeiduebm" in seen[0]
    assert list(y[2].round(3)) == [0.35, 0.376] and y[2].index[-1].strftime("%Y-%m") == "2026-11"   # KTA nicht dabei
    assert float(y[10].iloc[-1]) == 0.583


def _feed(*items):
    body = "".join(f"<item><title>{t}</title><cb:news><cb:occurrenceDate>{d}</cb:occurrenceDate></cb:news></item>"
                   for t, d in items)
    return f"<rdf:RDF>{body}</rdf:RDF>"


def test_boc_feed_liest_zinstermine_seitenweise(monkeypatch):
    """Ersatzquelle BoC: nur 'Interest Rate Announcement…', alle Seiten bis zur leeren (404), Reichweite = letzter Eintrag."""
    pages = {1: _feed(("Interest Rate Announcement and Monetary Policy Report", "2027-01-27"),
                      ("Family Day", "2027-02-15")),
             2: _feed(("Interest Rate Announcement", "2027-03-03"), ("Publication: Summary of Deliberations",
                                                                    "2027-03-17"))}
    monkeypatch.setattr(pt, "feed_page", lambda n: pages.get(n, ""))
    d, last = pt.boc_feed()
    assert sorted(map(str, d)) == ["2027-01-27", "2027-03-03"] and str(last) == "2027-03-17"


def test_feed_page_404_ist_ende(monkeypatch):
    def urlopen(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", None, None)
    monkeypatch.setattr(pt.urllib.request, "urlopen", urlopen)
    assert pt.feed_page(5) == ""
    try:
        pt.feed_page(1)  # erste Seite fehlt = echter Fehler, nicht leeres Ende
    except urllib.error.HTTPError:
        return
    raise AssertionError("404 auf Seite 1 wurde verschluckt")


def _official_boc(monkeypatch, feed):
    def page(name):
        if name == "boc":
            raise urllib.error.HTTPError(pt.URLS[name], 403, "Forbidden", None, None)
        return ""
    monkeypatch.setattr(pt, "page", page)
    monkeypatch.setattr(pt, "UNREACHABLE", {})
    monkeypatch.setattr(pt, "ERSATZ", {})
    monkeypatch.setattr(pt, "boc_feed", feed)
    return pt.official_cb()


def test_boc_gesperrt_ersatz_ueber_feed(monkeypatch):
    from datetime import date
    days = {date(2027, 1, 27), date(2027, 3, 3)}
    off = _official_boc(monkeypatch, lambda: (days, date(2027, 3, 17)))
    assert off["CAD"] == days and "boc" not in pt.UNREACHABLE
    assert pt.ERSATZ["boc"][1] == date(2027, 3, 17) and "403" in pt.ERSATZ["boc"][0]


def test_boc_feed_auch_weg_bleibt_nicht_erreichbar(monkeypatch):
    def feed():
        raise urllib.error.URLError("weg")
    off = _official_boc(monkeypatch, feed)
    assert off["CAD"] == set() and "boc" in pt.UNREACHABLE and "Feed" in pt.UNREACHABLE["boc"] and not pt.ERSATZ


def test_ezb_auswaertige_sitzung_und_boe_folgejahr(monkeypatch):
    """EZB: auswärtige Sitzung ohne „Day 2“ zählt (Pressekonferenz); BoE: vorläufige Termine des Folgejahres gehören
    nicht ins laufende Jahr (Seitenstand 20.12.2026)."""
    from datetime import date
    ecb = ("09/09/2027 Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 2), followed by press "
           "conference 27/10/2027 Governing Council of the ECB: monetary policy meeting in Frankfurt (Day 1) 28/10/2027 "
           "Governing Council of the ECB: monetary policy meeting hosted by Central Bank of Bulgaria, followed by press "
           "conference 24/11/2027 Governing Council of the ECB: non-monetary policy meeting in Frankfurt")
    boe = ("2027 confirmed dates Thursday 4 February February MPC Summary Thursday 16 December December MPC Summary "
           "Current Bank Rate 4% 2028 provisional dates Thursday 3 February February MPC Summary Thursday 9 March "
           "March MPC Summary Monetary Policy Committee Reports and announcements")
    monkeypatch.setattr(pt, "page", lambda name: {"ecb": ecb, "boe": boe}.get(name, ""))
    monkeypatch.setattr(pt, "UNREACHABLE", {})
    monkeypatch.setattr(pt, "ERSATZ", {})
    monkeypatch.setattr(pt, "boc_feed", lambda: (set(), None))
    monkeypatch.setattr(pt, "Y0", 2026)
    monkeypatch.setattr(pt, "Y1", 2027)
    off = pt.official_cb()
    assert off["EUR"] == {date(2027, 9, 9), date(2027, 10, 28)}
    assert off["GBP"] == {date(2027, 2, 4), date(2027, 12, 16)}
