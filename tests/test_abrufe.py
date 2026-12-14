"""Schnellere Tagesrechnung (data_sources.py): jede Datei hoechstens einmal je Lauf laden, Vorab-Laden des naechsten
Laufs ohne Aenderung der Daten. Kein Netz: _download wird ersetzt."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import data_sources as ds  # noqa: E402

CSV = b"date,v\n2020-01-01,1.0\n2020-02-01,2.0\n"


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, "CACHE", tmp_path)
    monkeypatch.setattr(ds, "MANIFEST", tmp_path / "_abrufe.json")
    monkeypatch.setattr(ds, "ABRUFE", {})
    monkeypatch.setattr(ds, "FALLBACKS", {})
    calls = []

    def dl(url, tries=4, headers=None):
        calls.append(url)
        return CSV
    monkeypatch.setattr(ds, "_download", dl)
    return calls


def test_einmal_je_lauf(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch)
    old = tmp_path / "fred_X.csv"
    old.write_bytes(b"date,v\n2019-01-01,0.5\n")
    t = time.time() - 86400
    import os
    os.utime(old, (t, t))                                   # Stand von gestern
    monkeypatch.setattr(ds, "LAUF_START", time.time() - 1)
    a = ds._cached("fred_X.csv", "u1", refresh=True)
    b = ds._cached("fred_X.csv", "u1", refresh=True)       # zweite Variante im selben Lauf
    assert a == b == CSV and calls == ["u1"]                # nur ein Abruf, gleicher Inhalt
    assert ds.ABRUFE == {"fred_X.csv": "u1"}


def test_vorab_laden_und_liste(tmp_path, monkeypatch):
    calls = _setup(tmp_path, monkeypatch)
    (tmp_path / "_abrufe.json").write_text(json.dumps({"fred_A.csv": "ua", "fred_B.csv": "ub"}))
    monkeypatch.setattr(ds, "LAUF_START", time.time() - 1)
    ok, n = ds.vorab_laden(threads=2)
    assert (ok, n) == (2, 2) and sorted(calls) == ["ua", "ub"]
    ds._cached("fred_A.csv", "ua", refresh=True)             # danach kein zweiter Abruf
    assert len(calls) == 2
    ds.abrufe_speichern()
    assert json.loads((tmp_path / "_abrufe.json").read_text()) == {"fred_A.csv": "ua", "fred_B.csv": "ub"}


def test_vorab_fehler_still_und_kein_rueckgriff(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    (tmp_path / "_abrufe.json").write_text(json.dumps({"fred_A.csv": "ua"}))

    def kaputt(url, tries=4, headers=None):
        raise OSError("weg")
    monkeypatch.setattr(ds, "_download", kaputt)
    assert ds.vorab_laden() == (0, 1)
    assert ds.FALLBACKS == {} and not (tmp_path / "fred_A.csv").exists()


def test_fehlerseite_wird_nicht_gespeichert(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    (tmp_path / "_abrufe.json").write_text(json.dumps({"fred_A.csv": "ua"}))
    monkeypatch.setattr(ds, "_download", lambda url, tries=4, headers=None: b"<html>Fehler</html>" + b" " * 50)
    assert ds.vorab_laden() == (0, 1) and not (tmp_path / "fred_A.csv").exists()


def test_alfred_nie_vorhandene_staende_nur_einmal(tmp_path, monkeypatch):
    """Staende vor Beginn der ALFRED-Reihe (404) werden gemerkt und nicht bei jedem Lauf erneut abgefragt; Ergebnis gleich."""
    import urllib.error

    import pandas as pd
    _setup(tmp_path, monkeypatch)
    calls = []

    def dl(url, tries=4, headers=None):
        calls.append(url)
        vs = url.split("vintage_date=")[1].split(",")
        if any(v < "2000-01-01" for v in vs):
            raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
        cols = ",".join(f"X_{v.replace('-', '')}" for v in vs)
        vals = ",".join("1.0" for _ in vs)
        return f"observation_date,{cols}\n1999-12-01,{vals}\n".encode()
    monkeypatch.setattr(ds, "_download", dl)
    monkeypatch.setattr(ds.time, "sleep", lambda s: None)
    vint = list(pd.date_range("1999-01-31", "2001-06-30", freq="ME"))
    a = ds.alfred_vintages("X", vint, refresh=True)
    n1 = len(calls)
    assert list(a.columns)[0] == "2000-01-31" and (tmp_path / "alfred_X.nie.json").exists()
    calls.clear()
    b = ds.alfred_vintages("X", vint, refresh=True)
    assert b.equals(a)
    assert len(calls) == 1 and n1 > 12          # zweiter Lauf: nur noch die neuesten Staende, keine 12 Einzelabfragen
