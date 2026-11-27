"""Reiter "Makrodaten": lange Historien je Land (nur Anzeige, keine Modelle, keine Prognosen).

Reihen (monatlich, Quartalsreihen bleiben quartalsweise):
  * Inflation      Verbraucherpreise ggü. Vorjahr in %          BIS WS_LONG_CPI (…771)        ab 1914 (je nach Land)
  * Leitzins       Leitzins der Notenbank in %                   BIS WS_CBPOL                   ab 1946 (je nach Land)
  * Realzins       Leitzins minus Inflation                      aus den beiden Reihen oben
  * Rendite10      10-jährige Staatsanleihe in %                 FRED (GS10, OECD IRLTLT01…), Euroraum: EZB
  * Arbeitslos     Arbeitslosenquote in %                        FRED (UNRATE, OECD LRHUTTTT…), Euroraum: EZB
Quellen sind dieselben, die das Cockpit schon nutzt. Fehlt eine Reihe, entfaellt sie (wird in "missing" genannt).

Aufruf aus makro_ml/:  python3 makro_daten.py [--cache]   -> output/makro.json
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pandas as pd

import data_sources as ds

OUT = Path(__file__).parent / "output"

# id, Anzeige, BIS-Land, OECD-Land
COUNTRIES = [
    ("USD", "USA", "US", "US"),
    ("EUR", "Euroraum", "XM", "EZ"),
    ("JPY", "Japan", "JP", "JP"),
    ("GBP", "Großbritannien", "GB", "GB"),
    ("CHF", "Schweiz", "CH", "CH"),
    ("CAD", "Kanada", "CA", "CA"),
    ("AUD", "Australien", "AU", "AU"),
    ("NZD", "Neuseeland", "NZ", "NZ"),
    ("DEU", "Deutschland (vor dem Euro)", "DE", "DE"),
]

CHARTS = {
    "infl": dict(title="Inflation", unit="% ggü. Vorjahr",
                 note="Verbraucherpreise ggü. Vorjahresmonat. Quelle: BIS (lange Reihen, je nach Land ab 1914)."),
    "rate": dict(title="Leitzins", unit="%",
                 note="Leitzins der Notenbank, Monatsende. Quelle: BIS. Euroraum = EZB-Hauptrefinanzierungssatz; "
                      "Deutschland = Bundesbank bis 1998. Frühe Werte AUD/NZD sind Geldmarktzinsen mit starken Ausschlägen."),
    "real": dict(title="Realzins", unit="%",
                 note="Leitzins minus Inflation im selben Monat (berechnet). Negativ = Zins liegt unter der Inflation."),
    "y10": dict(title="Rendite 10-jährige Staatsanleihe", unit="%",
                note="Monatsdurchschnitt. Quelle: FRED (USA: GS10; andere: OECD IRLTLT01). Euroraum: EZB (Maastricht-Langfristzins, ab 1990)."),
    "unr": dict(title="Arbeitslosenquote", unit="%",
                note="Saisonbereinigt. Quelle: FRED (USA: UNRATE; andere: OECD). Euroraum: EZB ab 2000. "
                     "Schweiz und Neuseeland nur quartalsweise."),
}


def monthly_end(s: pd.Series) -> pd.Series:
    """Ein Wert je Monat (letzter), Index = Monatsanfang."""
    s = s.dropna().sort_index()
    return s.groupby(s.index.to_period("M")).last().to_timestamp()


def load(refresh: bool) -> tuple[dict, list]:
    data = {k: {} for k in CHARTS}
    missing = []

    def put(chart, cid, fn):
        try:
            s = fn()
            if s is not None and len(s.dropna()) >= 12:
                data[chart][cid] = s.dropna().sort_index()
                return
            missing.append(f"{chart}:{cid}")
        except Exception as e:  # Quelle fehlt -> Reihe entfaellt
            missing.append(f"{chart}:{cid} ({type(e).__name__})")

    for cid, _, bis_cc, oe in COUNTRIES:
        put("infl", cid, lambda: monthly_end(ds.bis("WS_LONG_CPI", f"M.{bis_cc}.771", refresh)))
        put("rate", cid, lambda: monthly_end(ds.bis("WS_CBPOL", f"M.{bis_cc}", refresh)))
        if cid == "EUR":  # EZB-Reihe ist aktuell (OECD-Euroraum endet 01/2026); Euroraum gibt es erst ab 1990/99
            put("y10", cid, lambda: monthly_end(ds.ecb("IRS", "M.U2.L.L40.CI.0000.EUR.N.Z", refresh)))
        else:
            put("y10", cid, lambda: monthly_end(ds.fred("GS10" if cid == "USD" else f"IRLTLT01{oe}M156N", refresh)))
        if cid == "USD":
            put("unr", cid, lambda: monthly_end(ds.fred("UNRATE", refresh)))
        elif cid == "EUR":
            put("unr", cid, lambda: monthly_end(ds.ecb("LFSI", "M.I9.S.UNEHRT.TOTAL0.15_74.T", refresh)))
        elif oe in ("CH", "NZ"):
            put("unr", cid, lambda: ds.fred(f"LRHUTTTT{oe}Q156S", refresh))
        else:
            put("unr", cid, lambda: monthly_end(ds.fred(f"LRHUTTTT{oe}M156S", refresh)))
        if cid in data["infl"] and cid in data["rate"]:
            j = pd.concat([data["rate"][cid], data["infl"][cid]], axis=1, join="inner").dropna()
            if len(j) >= 12:
                data["real"][cid] = j.iloc[:, 0] - j.iloc[:, 1]
    return data, missing


def pack(s: pd.Series) -> dict:
    vals = [None if not math.isfinite(v) else round(float(v), 3) for v in s.values]
    return {"d": [d.strftime("%Y-%m") for d in s.index], "v": vals}


def main(refresh: bool = True) -> dict:
    data, missing = load(refresh)
    out = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"),
           "countries": [{"id": c, "label": lab} for c, lab, _, _ in COUNTRIES],
           "charts": {k: dict(CHARTS[k], series={cid: pack(s) for cid, s in data[k].items()}) for k in CHARTS},
           "missing": missing}
    OUT.mkdir(exist_ok=True)
    (OUT / "makro.json").write_text(ds.to_json(out), encoding="utf-8")
    for ch in out["charts"].values():
        rng = ", ".join(f"{c} {s['d'][0][:4]}–{s['d'][-1]}" for c, s in ch["series"].items())
        print(f"{ch['title']:34s} {rng}")
    if missing:
        print("Fehlt:", ", ".join(missing))
    return out


if __name__ == "__main__":
    o = main(refresh="--cache" not in sys.argv)
    sys.exit(1 if o["missing"] else 0)
