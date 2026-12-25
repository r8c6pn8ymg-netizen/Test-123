"""BIS-Ersatz ueber die Gesamtdatei (data_sources.bis_bulk_csv / bis_ersatz). Kein Netz: eine kleine ZIP-Datei im
Format von data.bis.org wird im Zwischenspeicher abgelegt."""
import io
import os
import sys
import zipfile
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import data_sources as ds  # noqa: E402

KOPF = ("STRUCTURE,STRUCTURE_ID,ACTION,FREQ:Frequency,REF_AREA:Reference area,TIME_PERIOD:Time period or range,"
        "OBS_VALUE:Observation Value,UNIT_MEASURE:Unit of measure,TITLE:Title,OBS_STATUS:Observation Status\n")
ZEILEN = [
    'dataflow,BIS:WS_CBPOL(1.0): Central bank policy rates,I,D: Daily,JP: Japan,2026-12-15,1.25,368: Per cent per year,"Rates: Japan",A: Normal value',
    'dataflow,BIS:WS_CBPOL(1.0): Central bank policy rates,I,D: Daily,JP: Japan,2026-12-21,1.5,368: Per cent per year,"Rates: Japan",A: Normal value',
    'dataflow,BIS:WS_CBPOL(1.0): Central bank policy rates,I,M: Monthly,JP: Japan,2026-11,1.25,368: Per cent per year,"Rates: Japan",A: Normal value',
    'dataflow,BIS:WS_CBPOL(1.0): Central bank policy rates,I,D: Daily,BR: Brazil,2026-12-21,15,368: Per cent per year,x,A: Normal value',
    'dataflow,BIS:WS_CBPOL(1.0): Central bank policy rates,I,D: Daily,US: United States,,,368: Per cent per year,x,',
    'dataflow,BIS:WS_CBPOL(1.0): Central bank policy rates,I,D: Daily,US: United States,2026-12-21,4.125,368: Per cent per year,x,A: Normal value',
]
URL = "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/{key}?format=csv"


@pytest.fixture
def bulk(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, "CACHE", tmp_path)
    monkeypatch.setattr(ds, "_BIS_BULK", {})
    monkeypatch.setattr(ds, "BIS_BULK_GENUTZT", {})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("WS_CBPOL_csv_flat.csv", KOPF + "\n".join(ZEILEN) + "\n")
    (tmp_path / "bis_bulk_WS_CBPOL.zip").write_bytes(buf.getvalue())
    monkeypatch.setattr(ds, "_download", lambda *a, **k: (_ for _ in ()).throw(AssertionError("kein Netz")))
    return tmp_path


def test_reihe_im_format_der_schnittstelle(bulk):
    d = pd.read_csv(io.BytesIO(ds.bis_bulk_csv(URL.format(key="D.JP"))), dtype=str)
    assert list(d["FREQ"]) == ["D", "D"] and set(d["REF_AREA"]) == {"JP"}          # Kurzcodes statt "D: Daily"
    assert list(d["TIME_PERIOD"]) == ["2026-12-15", "2026-12-21"]
    assert list(d["OBS_VALUE"]) == ["1.25", "1.5"]
    assert d["TITLE"].iloc[0] == "Rates: Japan"                                    # Freitext bleibt unveraendert
    assert d["UNIT_MEASURE"].iloc[0] == "368"


def test_filter_startperiode_alternativen_und_unbekannte(bulk):
    d = pd.read_csv(io.BytesIO(ds.bis_bulk_csv(URL.format(key="D.JP+US") + "&startPeriod=2026-12-20")), dtype=str)
    assert sorted(d["REF_AREA"]) == ["JP", "US"] and (d["TIME_PERIOD"] >= "2026-12-20").all()
    assert ds.bis_bulk_csv(URL.format(key="D.BR")) is None                         # nicht im Cockpit -> nicht gehalten
    assert ds.bis_bulk_csv(URL.format(key="D")) is None                            # falsche Zahl der Dimensionen
    assert ds.bis_bulk_csv("https://example.org/x.csv") is None


def test_ersatz_nur_wenn_mindestens_so_aktuell(bulk):
    p = bulk / "bis_WS_CBPOL_D.JP_recent.csv"
    p.write_text("FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\nD,JP,2026-12-15,1.25\n")
    raw = ds.bis_ersatz(p, URL.format(key="D.JP"))
    assert raw is not None and b"2026-12-21" in p.read_bytes() and p.name in ds.BIS_BULK_GENUTZT
    p.write_text("FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\nD,JP,2026-12-24,1.5\n")      # gespeicherter Stand neuer
    assert ds.bis_ersatz(p, URL.format(key="D.JP")) is None
    assert b"2026-12-24" in p.read_bytes()


def test_cached_nutzt_ersatz_statt_rueckgriff(bulk, monkeypatch):
    monkeypatch.setattr(ds, "FALLBACKS", {})
    p = bulk / "bis_WS_CBPOL_M.JP.csv"
    p.write_text("FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\nM,JP,2026-10,0.75\n")
    os.utime(p, (ds.LAUF_START - 86400, ds.LAUF_START - 86400))                   # Stand von gestern
    s = ds.bis("WS_CBPOL", "M.JP", refresh=True)
    assert s.index[-1] == pd.Timestamp("2026-11-01") and s.iloc[-1] == 1.25
    assert ds.FALLBACKS == {}                                                     # kein "alter Stand"-Hinweis
