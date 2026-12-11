"""Makrodaten, Block "Marktstimmung USA": Kredit auf Aktien (Margin Debt), Leerverkaeufe (Short Interest) und die
Positionierung von Hedgefonds und Vermoegensverwaltern in S&P-500- und Nasdaq-Futures.

Nur Einordnung, kein Signal: Es wird gezeigt, wo die Werte heute im historischen Vergleich stehen.

Quellen (alle frei, ohne Schluessel):
  * Wertpapierkredite der Broker an Kunden (Margin-Kredite): US-Notenbank, Finanzierungsrechnung Z.1, ueber FRED
    (BOGZ1FL663067003Q, Quartal, ab 1945). Die FINRA-Monatsstatistik (www.finra.org) ist in dieser Umgebung gesperrt;
    Z.1 misst dasselbe (Forderungen der Broker an Kunden), ist aber enger abgegrenzt und deshalb niedriger.
  * Nominales BIP: FRED (GDP, Quartal, Jahresrate)
  * Short Interest: FINRA, je Aktie des S&P 500 (zweimal im Monat ab 12/2017), wie im Reiter Unternehmensbewertung
    (output/firmen/*.json, Feld m.short = leerverkaufte Aktien in % der ausstehenden Aktien)
  * Futures-Positionierung: CFTC Traders in Financial Futures (TFF), Futures only, woechentlich ab 06/2006:
    E-Mini S&P 500 (13874A) und E-Mini Nasdaq-100 (209742)

Ausgabe: output/stimmung.json im Grafik-Format von rohstoffe.json (items, charts -> series -> {d, v}, now).
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pandas as pd

import data_sources as ds
from rohstoffe import now_info, pack

OUT = Path(__file__).parent / "output"
TFF = {"ES": "13874A", "NQ": "209742"}
MIN_FIRMS = 300          # Short Interest: Stichtag nur, wenn mindestens so viele S&P-500-Firmen Werte haben

ITEMS = [  # Reihen-Kennung, Beschriftung, Farbe
    ("US", "USA", "#7aa2f7"),
    ("MED", "Median S&P 500", "#e0af68"),
    ("ES", "S&P 500 (E-Mini)", "#7aa2f7"),
    ("NQ", "Nasdaq-100 (E-Mini)", "#e0af68"),
]

CHARTS = {
    "margin": dict(title="Kredit auf Wertpapiere (Margin-Kredite der Broker)", unit="Mrd. US-$", suffix=" Mrd. $",
                   explain="Kredite, die Broker ihren Kunden für den Kauf von Wertpapieren geben (Forderungen der "
                           "Broker an Kunden). Steigt das stark, kaufen Anleger mit geliehenem Geld – fällt der Markt, "
                           "müssen sie verkaufen (Margin Calls). Hinweis: Die FINRA-Statistik (ca. 1,4 Bio. $) ist "
                           "hier nicht abrufbar; diese Reihe der US-Notenbank ist enger abgegrenzt und niedriger, "
                           "läuft aber gleich.",
                   source="US-Notenbank, Finanzierungsrechnung Z.1 (FRED BOGZ1FL663067003Q), Quartal"),
    "margin_bip": dict(title="Margin-Kredite im Verhältnis zur Wirtschaftsleistung", unit="% des BIP", suffix=" %",
                       explain="Margin-Kredite geteilt durch das nominale US-BIP (Jahresrate). Macht die Zahl über "
                               "Jahrzehnte vergleichbar. Hohe Werte gab es vor 2000, 2007 und 2021.",
                       source="FRED (BOGZ1FL663067003Q, GDP), Quartal"),
    "margin_yoy": dict(title="Margin-Kredite: Veränderung zum Vorjahr", unit="% zum Vorjahr", suffix=" %",
                       explain="Wachstum der Margin-Kredite gegenüber dem Vorjahresquartal. Sehr schnelles Wachstum "
                               "zeigt Spekulation auf Pump; ein Einbruch zeigt, dass Anleger Kredite abbauen "
                               "(Zwangsverkäufe).",
                       source="FRED (BOGZ1FL663067003Q), Quartal"),
    "short": dict(title="Leerverkäufe (Short Interest) der S&P-500-Aktien", unit="% der Aktien", suffix=" %",
                  explain="Leerverkaufte Aktien in Prozent der ausstehenden Aktien, je Firma des S&P 500; gezeigt "
                          "wird der Median (die mittlere Firma; robust gegen einzelne Ausreißer). Hoch heißt: viele Anleger wetten auf fallende Kurse "
                          "(oder sichern ab). Daten erst ab Ende 2017.",
                  source="FINRA Short Interest je Aktie (zweimal im Monat), Firmen wie im Reiter Unternehmensbewertung"),
    "lev_ratio": dict(title="Hedgefonds: Long-Short-Verhältnis in Index-Futures", unit="Long ÷ Short", suffix="",
                      explain="Long-Positionen geteilt durch Short-Positionen der „Leveraged Funds“ (Hedgefonds, "
                              "CTAs) laut CFTC. Über 1 = mehr auf steigende als auf fallende Kurse gesetzt, unter 1 "
                              "= mehr Short. Futures sind oft Absicherung gegen Aktienbestände, deshalb ist der Wert "
                              "meist unter 1 – wichtig ist der Vergleich mit früher.",
                      source="CFTC Traders in Financial Futures (Futures only), wöchentlich"),
    "lev_net": dict(title="Hedgefonds: Netto-Position in Index-Futures", unit="% des offenen Interesses", suffix=" %",
                    explain="Long minus Short der „Leveraged Funds“ in Prozent aller offenen Kontrakte. Stark negativ "
                            "= Hedgefonds sind deutlich short.",
                    source="CFTC Traders in Financial Futures (Futures only), wöchentlich"),
    "am_net": dict(title="Vermögensverwalter: Netto-Position in Index-Futures", unit="% des offenen Interesses",
                   suffix=" %",
                   explain="Long minus Short der „Asset Manager“ (Fonds, Pensionskassen, Versicherer) in Prozent "
                           "aller offenen Kontrakte. Hoch = große Fonds sind stark investiert.",
                   source="CFTC Traders in Financial Futures (Futures only), wöchentlich"),
}
ORDER = list(CHARTS)


def tff(code: str, refresh: bool) -> pd.DataFrame:
    cols = ["open_interest_all", "lev_money_positions_long", "lev_money_positions_short",
            "asset_mgr_positions_long", "asset_mgr_positions_short"]
    url = ("https://publicreporting.cftc.gov/resource/gpe5-46if.csv?"
           "$select=report_date_as_yyyy_mm_dd," + ",".join(cols) +
           f"&$where=cftc_contract_market_code=%27{code}%27"
           "&$order=report_date_as_yyyy_mm_dd&$limit=50000")
    raw = ds._cached(f"cftc_tff_{code}.csv", url, refresh)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = ["date", "oi", "lev_l", "lev_s", "am_l", "am_s"]
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index().apply(pd.to_numeric, errors="coerce").dropna()
    return df[~df.index.duplicated(keep="last")]


def tff_measures(df: pd.DataFrame) -> pd.DataFrame:
    oi = df["oi"]
    return pd.DataFrame({"lev_ratio": df["lev_l"] / df["lev_s"].where(df["lev_s"] > 0),
                         "lev_net": 100 * (df["lev_l"] - df["lev_s"]) / oi,
                         "am_net": 100 * (df["am_l"] - df["am_s"]) / oi})


def margin_measures(margin_mio: pd.Series, gdp_mrd: pd.Series) -> dict[str, pd.Series]:
    """Margin-Kredite (Mio. $, Quartalsende) -> Mrd. $, % des BIP (gleiches Quartal), Veraenderung zum Vorjahr."""
    m = margin_mio.dropna() / 1000
    g = gdp_mrd.dropna().reindex(m.index)
    return {"margin": m, "margin_bip": (100 * m / g).dropna(), "margin_yoy": (100 * (m / m.shift(4) - 1)).dropna()}


def short_aggregate(firm_series: list[dict], min_firms: int = MIN_FIRMS) -> pd.DataFrame:
    """Je FINRA-Stichtag Median und Durchschnitt des Short Interest (% der Aktien) ueber alle Firmen mit Wert."""
    rows = [(d, v) for s in firm_series for d, v in zip(s.get("d", []), s.get("v", [])) if v is not None]
    if not rows:
        return pd.DataFrame(columns=["MED", "AVG", "n"])
    df = pd.DataFrame(rows, columns=["d", "v"])
    g = df.groupby("d")["v"]
    out = pd.DataFrame({"MED": g.median(), "AVG": g.mean(), "n": g.size()})
    out.index = pd.to_datetime(out.index)
    return out[out["n"] >= min_firms].sort_index()


def firm_short_series(folder: Path = OUT / "firmen") -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.json")):
        for firm in json.loads(f.read_text(encoding="utf-8")).get("firms", []):
            s = (firm.get("m") or {}).get("short")
            if s:
                out.append(s)
    return out


def load(refresh: bool) -> tuple[dict, list]:
    data = {k: {} for k in ORDER}
    missing = []
    try:
        mm = margin_measures(ds.fred("BOGZ1FL663067003Q", refresh), ds.fred("GDP", refresh))
        for k, s in mm.items():
            data[k]["US"] = s
    except Exception as e:
        missing.append(f"Margin-Kredite ({str(e)[:60]})")
    try:
        agg = short_aggregate(firm_short_series())
        if agg.empty:
            raise ValueError("keine Firmenwerte (output/firmen fehlt?)")
        data["short"] = {"MED": agg["MED"]}
    except Exception as e:
        missing.append(f"Short Interest ({str(e)[:60]})")
    for sid, code in TFF.items():
        try:
            tm = tff_measures(tff(code, refresh))
            for k in ("lev_ratio", "lev_net", "am_net"):
                data[k][sid] = tm[k].dropna()
        except Exception as e:
            missing.append(f"CFTC {sid} ({str(e)[:60]})")
    return data, missing


def main(refresh: bool = True) -> int:
    data, missing = load(refresh)
    charts = {}
    for k in ORDER:
        if not data[k]:
            continue
        ch = dict(CHARTS[k])
        ch["series"] = {sid: pack(s) for sid, s in data[k].items()}
        ch["now"] = {sid: now_info(s) for sid, s in data[k].items()}
        charts[k] = ch
    out = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"),
           "items": [{"id": i, "label": lab, "color": col} for i, lab, col in ITEMS],
           "charts": charts, "missing": missing,
           "hinweis": "Nur Einordnung, kein Signal: Die Grafiken zeigen, wo Kredit auf Aktien, Leerverkäufe und die "
                      "Positionierung großer Anleger heute im Vergleich zur Geschichte stehen. Ob daraus Kursbewegungen "
                      "folgen, ist hier nicht getestet."}
    OUT.mkdir(exist_ok=True)
    (OUT / "stimmung.json").write_text(ds.to_json(out), encoding="utf-8")
    for ch in charts.values():
        rng = ", ".join(f"{sid} {s['d'][0][:4]}–{s['d'][-1]}" for sid, s in ch["series"].items())
        print(f"  {ch['title'][:50]:50s} {rng}")
    if missing:
        print("  Marktstimmung fehlt:", ", ".join(missing))
    return 1 if len(charts) < len(ORDER) - 2 else 0


if __name__ == "__main__":
    sys.exit(main(refresh="--cache" not in sys.argv))
