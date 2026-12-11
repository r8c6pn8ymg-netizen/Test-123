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
