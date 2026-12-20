"""FRED über die offizielle Schnittstelle (data_sources.fred_api): Format, Seiten, Datenstände, Schlüssel geheim."""
import io
import sys
import urllib.error
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))

import data_sources as ds  # noqa: E402

KEY = "abcdef0123456789abcdef0123456789"


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", KEY)
    monkeypatch.setattr(ds, "FRED_MIN_ABSTAND", 0)


def test_csv_im_format_des_downloads_mit_seiten(key, monkeypatch):
    calls = []

    def fake(endpoint, params, tries=5):
        calls.append(params["offset"])
        if params["offset"] == 0:
            return {"observations": [{"date": "2026-01-01", "value": "1.5"}, {"date": "2026-02-01", "value": "."}]
                    + [{"date": "2026-03-01", "value": "2"}] * 99998}
        return {"observations": [{"date": "2026-04-01", "value": "3.25"}]}
    monkeypatch.setattr(ds, "fred_api", fake)
    raw = ds.fred_csv_api("TEST")
    assert calls == [0, 100000]                                          # zweite Seite geholt
    df = pd.read_csv(io.BytesIO(raw))
    assert list(df.columns) == ["observation_date", "TEST"] and len(df) == 100001
    assert df["TEST"].iloc[0] == 1.5 and pd.isna(df["TEST"].iloc[1]) and df["TEST"].iloc[-1] == 3.25


def test_alfred_stand_je_stichtag():
    # Wert für 2020-01 zuerst 100 (bekannt ab 2020-02-07), am 2020-03-06 revidiert auf 101; 2020-02 erst ab 2020-03-06
    hist = pd.DataFrame({"realtime_start": ["2020-02-07", "2020-03-06", "2020-03-06"],
                         "realtime_end": ["2020-03-05", "9999-12-31", "9999-12-31"],
                         "date": ["2020-01-01", "2020-01-01", "2020-02-01"], "value": [100.0, 101.0, 102.0]})
    v = ds.alfred_staende(hist, ["2020-01-31", "2020-02-29", "2020-03-31"])
    assert list(v.columns) == ["2020-02-29", "2020-03-31"]              # 31.01.: noch kein Stand -> fehlt
    assert v["2020-02-29"].dropna().to_dict() == {pd.Timestamp("2020-01-01"): 100.0}     # vor der Revision
    assert v["2020-03-31"].to_dict() == {pd.Timestamp("2020-01-01"): 101.0, pd.Timestamp("2020-02-01"): 102.0}


def test_schluessel_nie_in_fehlermeldung(key, monkeypatch):
    def boom(req, timeout=90):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b'{"error_message": "bad id"}'))
    monkeypatch.setattr(ds.urllib.request, "urlopen", boom)
    with pytest.raises(ds.FredApiError) as e:
        ds.fred_api("series/observations", {"series_id": "XYZ"})
    assert KEY not in str(e.value) and "api_key" not in str(e.value) and "bad id" in str(e.value)

    def reset(req, timeout=90):
        raise ConnectionResetError(req.full_url)
    monkeypatch.setattr(ds.urllib.request, "urlopen", reset)
    monkeypatch.setattr(ds.time, "sleep", lambda s: None)
    with pytest.raises(ds.FredApiError) as e:
        ds.fred_api("series/observations", {"series_id": "XYZ"}, tries=2)
    assert KEY not in str(e.value) and e.value.__cause__ is None and e.value.__context__ is None or KEY not in repr(e.value)


def test_ohne_schluessel_kein_api_abruf(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    assert ds.fred_key() is None
    with pytest.raises(ds.FredApiError):
        ds.fred_api("series/observations", {"series_id": "XYZ"})


def test_termine_frueher_im_lauf_geladen_ist_nicht_veraltet(tmp_path, monkeypatch):
    """Eine FRED-Reihe, die schon frueher im selben Lauf frisch geladen wurde, gilt nicht als veraltet;
    eine Datei von vor dem Laufstart schon."""
    import os
    import time

    import pandas as pd

    import data_sources
    import termine

    monkeypatch.setattr(termine, "CACHE", tmp_path)
    monkeypatch.setattr(termine, "_FRESH", {})
    monkeypatch.setattr(termine, "_STALE", set())
    monkeypatch.setattr(termine, "fred", lambda sid, refresh=False: pd.Series([1.0, 2.0]))
    start = time.time() - 600                       # Lauf begann vor 10 Minuten
    monkeypatch.setattr(data_sources, "LAUF_START", start)
    neu = tmp_path / "fred_NEU.csv"
    neu.write_text("x")
    os.utime(neu, (start + 60, start + 60))         # im Lauf geladen, 9 Minuten vor der Terminstufe
    alt = tmp_path / "fred_ALT.csv"
    alt.write_text("x")
    os.utime(alt, (start - 3600, start - 3600))     # Rueckgriff auf alten Stand
    termine._fred_fresh("NEU")
    termine._fred_fresh("ALT")
    assert termine._STALE == {"ALT"}
