"""Startpunkt: python run.py – startet Atlas Terminal und öffnet den Browser."""
from __future__ import annotations

import logging
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402

from app.config import load_config  # noqa: E402


def main() -> None:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(Path(__file__).with_name("atlas.log"),
                                                               encoding="utf-8")])
    cfg = load_config()
    url = f"http://localhost:{cfg.port}"
    no_browser = "--no-browser" in sys.argv

    def open_when_ready():
        for _ in range(120):
            try:
                urllib.request.urlopen(url + "/api/help", timeout=2)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        print(f"\n  Atlas Terminal läuft: {url}   (Beenden mit Strg+C)\n", flush=True)
        if cfg.open_browser and not no_browser:
            webbrowser.open(url)

    threading.Thread(target=open_when_ready, daemon=True).start()
    uvicorn.run("app.main:app", host=cfg.host, port=cfg.port, log_level="warning")


if __name__ == "__main__":
    main()
