"""Makrodaten als FRED-CSV (ohne API-Key)."""
from __future__ import annotations

import csv
import io
import logging

import requests

from .. import progress
from ..db import Database
from ..util import retry

log = logging.getLogger("atlas.fred")
ORIGIN = "FRED (St. Louis Fed)"
URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"

SERIES = {
    "DFF": "Fed Funds Rate (effektiv)",
    "DGS3MO": "US-Staatsanleihe 3 Monate",
    "DGS2": "US-Staatsanleihe 2 Jahre",
    "DGS10": "US-Staatsanleihe 10 Jahre",
    "CPIAUCSL": "US-Verbraucherpreisindex (CPI)",
    "UNRATE": "US-Arbeitslosenquote",
    "ECBDFR": "EZB-Einlagezins",
    "IRLTLT01DEM156N": "Bundesanleihe 10 Jahre (monatlich)",
    "CP0000EZ19M086NEST": "HVPI Eurozone",
    "LRHUTTTTDEM156S": "Arbeitslosenquote Deutschland",
}


def de_date(iso: str) -> str:
    y, m, d = iso[:10].split("-")
    return f"{d}.{m}.{y}"


def parse_csv(text: str, sid: str) -> list[tuple[str, float]]:
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header or len(header) < 2:
        raise ValueError("Unerwartetes CSV-Format (keine Kopfzeile)")
    out = []
    for row in reader:
        if len(row) < 2:
            continue
        d, v = row[0].strip(), row[1].strip()
        if not v or v == ".":
            continue
        try:
            out.append((d, float(v)))
        except ValueError:
            continue
    return out


def fetch_series(sid: str) -> list[tuple[str, float]]:
    def _do():
        # Hinweis: FRED beantwortet Browser-ähnliche User-Agents teils nicht -> Standard-UA von requests
        r = requests.get(URL.format(sid=sid), timeout=30)
        r.raise_for_status()
        if "html" in r.headers.get("Content-Type", "").lower() and "<html" in r.text[:500].lower():
            raise ValueError("FRED lieferte HTML statt CSV (Serie existiert evtl. nicht)")
        return parse_csv(r.text, sid)
    return retry(_do, attempts=3, base_delay=2.0, what=f"FRED {sid}")


def update_fred(db: Database, show_progress: bool = False) -> dict:
    result = {}
    if show_progress:
        progress.start_phase("fred", "Lade Makrodaten (FRED)", len(SERIES))
    for i, sid in enumerate(SERIES, 1):
        try:
            obs = fetch_series(sid)
            if not obs:
                raise ValueError("Serie enthält keine Werte")
            with db.connect() as c:
                c.execute("DELETE FROM macro WHERE series=?", (sid,))
                c.executemany("INSERT INTO macro(series,date,value) VALUES(?,?,?)",
                              [(sid, d, v) for d, v in obs])
            db.set_status("fred", sid, True, f"{len(obs)} Werte, letzter vom {de_date(obs[-1][0])}", ORIGIN)
            result[sid] = None
        except Exception as exc:  # noqa: BLE001
            msg = f"{type(exc).__name__}: {exc}"
            log.error("FRED %s: %s", sid, msg)
            db.set_status("fred", sid, False, msg, ORIGIN)
            result[sid] = msg
        if show_progress:
            progress.step(i)
    ok = sum(1 for v in result.values() if v is None)
    db.set_status("fred", "*", ok > 0, f"{ok}/{len(SERIES)} Serien geladen", ORIGIN)
    if show_progress:
        progress.end_phase("fred")
    return result
