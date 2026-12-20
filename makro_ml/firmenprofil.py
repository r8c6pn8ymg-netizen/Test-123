"""Kurzprofile: je Firma der Unternehmensbewertung Sektor, Branche, Gruendungsjahr, Sitz, Mitarbeiter und die
Firmenbeschreibung von Yahoo Finance (Englisch, wie von Yahoo geliefert); dazu die festen Erklaerungstexte fuer
Kryptos, Rohstoffe und Anleihen aus info_texte.json.

Gruendungsjahr: nur, wenn die Beschreibung es ausdruecklich nennt ("was founded in 1976", "was incorporated in
1998", "was established in ..."). "incorporated" heisst: rechtlich eingetragen in dieser Form - das ist oft nicht
das Gruendungsjahr des Geschaefts (z. B. Holding-Gruendung) und wird deshalb getrennt als "eingetragen" ausgewiesen.
Nichts geschaetzt: fehlt die Angabe, bleibt das Feld leer.

Deutsche Kurzbeschreibung (text_de): Uebersetzung des ersten Satzes aus firmen_de.json; nur, solange der dort
hinterlegte englische Satz (en) genau dem heutigen ersten Satz bei Yahoo entspricht - aendert Yahoo den Text, faellt
die Anzeige auf das Englische zurueck und die Firma steht unter "de_veraltet".

Zwischenspeicher je Firma 30 Tage (cache/yahoo_profil.json); ohne Netz bleibt der letzte Stand.

Aufruf: python3 -W ignore firmenprofil.py [--cache] -> output/profile.json
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

HIER = Path(__file__).resolve().parent
CACHE = HIER / "cache" / "yahoo_profil.json"
OUT = HIER / "output" / "profile.json"
TEXTE = HIER / "info_texte.json"
DEUTSCH = HIER / "firmen_de.json"
FELDER = ("sector", "industry", "longBusinessSummary", "fullTimeEmployees", "city", "country", "website")
MAX_ALTER = 30 * 86400

SEKTOR_DE = {"Technology": "Informationstechnologie", "Communication Services": "Kommunikationsdienste",
             "Consumer Cyclical": "Zyklischer Konsum", "Consumer Defensive": "Basiskonsum",
             "Healthcare": "Gesundheit", "Financial Services": "Finanzen", "Industrials": "Industrie",
             "Basic Materials": "Grundstoffe", "Energy": "Energie", "Utilities": "Versorger",
             "Real Estate": "Immobilien"}

_GRUEND = re.compile(r"\b(?:was|were|is)\s+(?:originally\s+)?(founded|established|incorporated|formed)\s+"
                     r"(?:in|on)\s+(?:[A-Z][a-z]+\s+)?(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?(?:[A-Z][a-z]+,?\s+)?(\d{4})\b")
_SITZ = re.compile(r"\b(?:headquartered|based)\s+in\s+([^.]+?)\.?\s*$")
# Satzende: Punkt nach Kleinbuchstabe/Ziffer/Klammer (nicht nach Initialen wie "A. O. Smith" oder "Inc."), dann Grossbuchstabe
_SATZ = re.compile(r"(?<=[a-z0-9)\]])(?<!\bInc)(?<!\bCo)(?<!\bCorp)(?<!\bLtd)(?<!\bLtda)(?<!\bBhd)(?<!\bsp)(?<!\bno)(?<!\bvs)"
                   r"\.\s+(?=[A-Z])")


def erster_satz(text: str) -> str:
    t = (text or "").strip()
    m = _SATZ.search(t)
    return t[:m.start() + 1] if m else t


def deutsch(p: dict, eintrag: dict | None) -> bool:
    """Setzt p['text_de'], wenn die Uebersetzung zum heutigen ersten Satz passt; True = passt."""
    if not eintrag or not p.get("text") or eintrag.get("en") != erster_satz(p["text"]):
        return False
    p["text_de"] = eintrag["de"]
    return True


def gruendung(text: str) -> dict:
    """Jahr und Art ('gegruendet' oder 'eingetragen') aus der Beschreibung; nimmt die letzte Nennung (Yahoo
    schreibt sie in den Schlusssatz). Leeres dict, wenn nichts ausdruecklich genannt ist."""
    treffer = list(_GRUEND.finditer(text or ""))
    if not treffer:
        return {}
    art, jahr = treffer[-1].group(1), int(treffer[-1].group(2))
    if not 1000 <= jahr <= time.gmtime().tm_year:
        return {}
    return {"jahr": jahr, "art": "eingetragen" if art == "incorporated" else "gegründet"}


def sitz(text: str) -> str | None:
    m = _SITZ.search((text or "").strip())
    return m.group(1).strip() if m else None


def profil(roh: dict, branchen_de: dict | None = None) -> dict:
    """Aufbereitetes Profil einer Firma aus den Yahoo-Feldern (nur vorhandene Werte); Branche deutsch, wenn in
    branchen_de uebersetzt, sonst Yahoos englischer Name."""
    text = (roh.get("longBusinessSummary") or "").strip()
    ind = roh.get("industry")
    p = {"sektor": SEKTOR_DE.get(roh.get("sector"), roh.get("sector")), "branche": (branchen_de or {}).get(ind, ind),
         "text": text or None, "mitarbeiter": roh.get("fullTimeEmployees"),
         "sitz": sitz(text) or ", ".join(x for x in (roh.get("city"), roh.get("country")) if x) or None,
         "web": roh.get("website")}
    p.update({("gruendung" if k == "jahr" else "gruendung_art"): v for k, v in gruendung(text).items()})
    return {k: v for k, v in p.items() if v not in (None, "")}


def lade(firmen: list[str], refresh: bool) -> dict:
    alt = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    jetzt = time.time()
    noetig = [t for t in firmen if t not in alt or (refresh and jetzt - alt[t].get("ts", 0) > MAX_ALTER)]
    if noetig:
        from concurrent.futures import ThreadPoolExecutor

        import yfinance as yf

        import firmen as fm

        def eins(t):
            for versuch in range(3):
                try:
                    i = yf.Ticker(fm.yahoo_sym(t)).info or {}
                    return t, {k: i.get(k) for k in FELDER}
                except Exception:
                    time.sleep(2 + 3 * versuch)
            return t, None
        with ThreadPoolExecutor(4) as ex:
            for n, (t, d) in enumerate(ex.map(eins, noetig), 1):
                if d and (d.get("longBusinessSummary") or d.get("sector")):
                    alt[t] = {**d, "ts": jetzt}
                if n % 100 == 0:
                    CACHE.write_text(json.dumps(alt))
                    print(f"  {n}/{len(noetig)}", flush=True)
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(alt))
    return alt


def main() -> int:
    refresh = "--cache" not in sys.argv
    idx = json.loads((HIER / "output" / "firmen_index.json").read_text())
    ticker = [f["t"] for f in idx["firms"]]
    roh = lade(ticker, refresh)
    texte = json.loads(TEXTE.read_text(encoding="utf-8"))
    fi = {t: profil(roh[t], texte.get("_branchen_de", {})) for t in ticker if t in roh}
    fehlend = [t for t in ticker if t not in fi]
    de = json.loads(DEUTSCH.read_text(encoding="utf-8"))["firmen"] if DEUTSCH.exists() else {}
    veraltet = [t for t, p in fi.items() if p.get("text") and not deutsch(p, de.get(t))]
    out = {"stand": time.strftime("%Y-%m-%d"), "quelle": "Yahoo Finance (Firmenprofil)", "firmen": fi,
           "fehlend": fehlend, "de_veraltet": veraltet, **{k: v for k, v in texte.items() if not k.startswith("_")}}
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    mit_jahr = sum("gruendung" in p for p in fi.values())
    print(f"Profile: {len(fi)} von {len(ticker)} Firmen, mit Gründungsjahr {mit_jahr}, ohne Profil {len(fehlend)}"
          f" {fehlend[:20]}; deutsch {sum('text_de' in p for p in fi.values())}, ohne passende Übersetzung"
          f" {len(veraltet)} {veraltet[:20]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
