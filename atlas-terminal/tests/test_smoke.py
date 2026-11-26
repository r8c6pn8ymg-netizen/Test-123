"""Smoke-Test: jeder API-Endpunkt antwortet mit HTTP 200 und gültigem JSON."""
import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
REAL_DB = ROOT / "atlas.db"


def endpoints():
    return ["/api/status", "/api/universe", "/api/markets", "/api/markets?symbols=AAPL,SAP.DE,SPY",
            "/api/quote/AAPL", "/api/quote/AAPL?range=1M", "/api/quote/SAP.DE?range=5J", "/api/quote/URTH?range=6M",
            "/api/fa/AAPL", "/api/fa/SAP.DE", "/api/fa/SPY", "/api/risk", "/api/risk?symbols=AAPL,SAP.DE,^GDAXI",
            "/api/news", "/api/news?lang=de&symbols=SAP.DE,AAPL", "/api/eco", "/api/help"]


def _client(db_path):
    os.environ["ATLAS_DB"] = str(db_path)
    os.environ["ATLAS_NO_SCHEDULER"] = "1"
    from app.main import app
    return TestClient(app)


@pytest.mark.parametrize("which", ["leer", "echt"])
def test_all_endpoints(tmp_path, which):
    if which == "echt":
        if not REAL_DB.exists():
            pytest.skip("Noch keine echte Datenbank (App einmal starten)")
        db = tmp_path / "copy.db"
        shutil.copy(REAL_DB, db)
        for ext in ("-wal", "-shm"):
            if Path(str(REAL_DB) + ext).exists():
                shutil.copy(str(REAL_DB) + ext, str(db) + ext)
    else:
        db = tmp_path / "empty.db"
    with _client(db) as c:
        for ep in endpoints():
            r = c.get(ep)
            assert r.status_code == 200, f"{ep}: {r.status_code} {r.text[:200]}"
            json.loads(r.text)  # gültiges JSON (kein NaN)
            assert "NaN" not in r.text
        r = c.get("/")
        assert r.status_code == 200 and "Atlas Terminal" in r.text
        # ADD mit vorhandenem Ticker: kein Netzabruf, trotzdem 200 + JSON
        r = c.post("/api/add", json={"symbol": "AAPL"})
        assert r.status_code == 200 and r.json()["added"] is False
        assert c.post("/api/add", json={"symbol": "BAD SYMBOL!"}).status_code == 400
        assert c.get("/api/quote/NICHTDA").status_code == 404
