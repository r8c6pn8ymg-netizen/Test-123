"""Makrodaten, Block "Marktstimmung USA": Kredit auf Aktien (Margin Debt), Leerverkaeufe (Short Interest) und die
Positionierung von Hedgefonds und Vermoegensverwaltern in S&P-500- und Nasdaq-Futures.

Nur Einordnung, kein Signal: Es wird gezeigt, wo die Werte heute im historischen Vergleich stehen.

Quellen (alle frei, ohne Schluessel):
  * Margin-Kredite: FINRA Margin Statistics (www.finra.org, monatlich ab 01/1997: Sollsalden in Margin-Konten,
    freie Guthaben in Bar- und Margin-Konten) und zum Vergleich ueber lange Zeit die US-Notenbank, Finanzierungsrechnung
    Z.1, ueber FRED (BOGZ1FL663067003Q, Quartal, ab 1945; enger abgegrenzt und deshalb niedriger)
  * Nominales BIP: FRED (GDP, Quartal, Jahresrate)
  * Short Interest aller boersennotierten US-Aktien je Boerse: FINRA-Schnittstelle consolidatedShortInterest (je
    Stichtag alle Aktien, summiert: NYSE Group = NYSE + NYSE Arca + NYSE American, Nasdaq = Global/Global Select +
    Capital Market; Stichtage wie bei den Einzelaktien, ab 12/2017)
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
import time
import urllib.request
from pathlib import Path

import pandas as pd

import data_sources as ds
from rohstoffe import now_info, pack

OUT = Path(__file__).parent / "output"
TFF = {"ES": "13874A", "NQ": "209742"}
FINRA_MARGIN_URL = "https://www.finra.org/sites/default/files/2021-03/margin-statistics.xlsx"
FINRA_SI_URL = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
SI_DIR = ds.CACHE / "finra_gesamt"   # je Stichtag {Marktklasse: Stueck}, einmal geladen
EXCH = {"NYSEG": ("NYSE", "ARCA", "AMEX"), "NASDAQ": ("NNM", "SC")}
MIN_FIRMS = 300          # Short Interest: Stichtag nur, wenn mindestens so viele S&P-500-Firmen Werte haben

ITEMS = [  # Reihen-Kennung, Beschriftung, Farbe
    ("FINRA", "FINRA (monatlich)", "#7aa2f7"),
    ("Z1", "US-Notenbank Z.1 (Quartal)", "#9aa5ce"),
    ("NET", "Sollsalden minus freie Guthaben", "#f7768e"),
    ("NYSEG", "NYSE Group", "#7aa2f7"),
    ("NASDAQ", "Nasdaq", "#e0af68"),
    ("MED", "Median S&P 500", "#e0af68"),
    ("ES", "S&P 500 (E-Mini)", "#7aa2f7"),
    ("NQ", "Nasdaq-100 (E-Mini)", "#e0af68"),
]

CHARTS = {
    "margin": dict(title="Margin Debt: Kredit auf Wertpapiere", unit="Mrd. US-$", suffix=" Mrd. $",
                   explain="Sollsalden in den Margin-Konten der Kunden laut FINRA: Geld, das Anleger beim Broker "
                           "geliehen haben, um Wertpapiere zu kaufen. Steigt das stark, wird auf Pump gekauft – fällt "
                           "der Markt, folgen Margin Calls und Zwangsverkäufe. Zum Vergleich über lange Zeit: die "
                           "Reihe der US-Notenbank (ab 1945, enger abgegrenzt und deshalb niedriger).",
                   source="FINRA Margin Statistics (monatlich, ab 1997); US-Notenbank Z.1 über FRED "
                          "(BOGZ1FL663067003Q, Quartal)"),
    "margin_bip": dict(title="Margin Debt im Verhältnis zur Wirtschaftsleistung", unit="% des BIP", suffix=" %",
                       explain="Margin-Kredite geteilt durch das nominale US-BIP (Jahresrate, jeweils letztes "
                               "veröffentlichtes Quartal). Macht die Zahl über Jahrzehnte vergleichbar. Hohe Werte gab "
                               "es vor 2000, 2007 und 2021.",
                       source="FINRA, US-Notenbank Z.1 (FRED BOGZ1FL663067003Q), BIP (FRED GDP)"),
    "margin_yoy": dict(title="Margin Debt: Veränderung zum Vorjahr", unit="% zum Vorjahr", suffix=" %",
                       explain="Wachstum der Margin-Kredite gegenüber dem Vorjahresmonat. Sehr schnelles Wachstum "
                               "zeigt Spekulation auf Pump; ein Einbruch zeigt, dass Anleger Kredite abbauen "
                               "(Zwangsverkäufe). Vor 2000 und 2007 lag es über +60 %.",
                       source="FINRA Margin Statistics, monatlich"),
    "margin_net": dict(title="Margin Debt abzüglich freier Guthaben", unit="Mrd. US-$", suffix=" Mrd. $",
                       explain="Sollsalden minus freie Guthaben in Bar- und Margin-Konten. Wie viel Kredit Anleger "
                               "netto aufgenommen haben, nachdem man ihr freies Bargeld beim Broker abzieht. Je "
                               "höher, desto weniger Puffer haben sie bei fallenden Kursen.",
                       source="FINRA Margin Statistics, monatlich"),
    "short_exch": dict(title="Short Interest aller US-Aktien je Börse", unit="Mrd. Aktien", suffix=" Mrd.",
                       explain="Summe aller leerverkauften Aktien je Börse laut FINRA (zweimal im Monat). NYSE Group "
                               "= NYSE, NYSE Arca, NYSE American; Nasdaq = alle Nasdaq-Marktsegmente. Gezählt werden "
                               "Stück, nicht Dollar: Mehr ausgegebene Aktien heben die Zahl auch ohne mehr Pessimismus.",
                       source="FINRA consolidatedShortInterest (api.finra.org), ab 12/2017"),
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


def gdp_monthly(gdp_mrd: pd.Series, months: pd.DatetimeIndex) -> pd.Series:
    """BIP je Monat = Wert des Quartals, in dem der Monat liegt; fehlt das Quartal noch, der letzte veroeffentlichte."""
    g = gdp_mrd.dropna().copy()
    g.index = g.index.to_period("Q")
    q = months.to_period("Q")
    out = pd.Series(g.reindex(q).values, index=months)
    return out.ffill()


def margin_measures(finra: pd.DataFrame, z1_mio: pd.Series, gdp_mrd: pd.Series) -> dict[str, dict[str, pd.Series]]:
    """FINRA (Mio. $, Monat) und Z.1 (Mio. $, Quartal) -> Mrd. $, % des BIP, Vorjahr, netto abzueglich Guthaben."""
    out: dict[str, dict[str, pd.Series]] = {"margin": {}, "margin_bip": {}, "margin_yoy": {}, "margin_net": {}}
    if finra is not None and not finra.empty:
        d = finra["debit"] / 1000
        out["margin"]["FINRA"] = d
        out["margin_bip"]["FINRA"] = (100 * d / gdp_monthly(gdp_mrd, d.index)).dropna()
        out["margin_yoy"]["FINRA"] = (100 * (d / d.shift(12) - 1)).dropna()
        net = (finra["debit"] - finra["free_cash"] - finra["free_margin"]) / 1000
        out["margin_net"]["NET"] = net.dropna()
    if z1_mio is not None and not z1_mio.empty:
        z = z1_mio.dropna() / 1000
        out["margin"]["Z1"] = z
        g = gdp_mrd.dropna().reindex(z.index)
        out["margin_bip"]["Z1"] = (100 * z / g).dropna()
    return out


def finra_margin(refresh: bool) -> pd.DataFrame:
    raw = ds._cached("finra_margin.xlsx", FINRA_MARGIN_URL, refresh)
    df = pd.read_excel(io.BytesIO(raw))
    df.columns = ["ym", "debit", "free_cash", "free_margin"]
    df["ym"] = pd.to_datetime(df["ym"].astype(str) + "-01")
    df = df.set_index("ym").sort_index().apply(pd.to_numeric, errors="coerce")
    df = df[~df.index.duplicated(keep="first")]
    if df["debit"].dropna().empty:
        raise ValueError("FINRA-Tabelle ohne Sollsalden")
    return df


def exchange_short(dates: list[str], counts: dict[str, dict[str, float]]) -> pd.DataFrame:
    """Je Stichtag Summen der Marktklassen -> NYSE Group, Nasdaq in Mrd. Aktien."""
    rows = {}
    for d in dates:
        c = counts.get(d)
        if c:
            rows[pd.Timestamp(d)] = {k: sum(c.get(m, 0) for m in ms) / 1e9 for k, ms in EXCH.items()}
    return pd.DataFrame(rows).T.sort_index() if rows else pd.DataFrame(columns=list(EXCH))


def finra_totals(date: str, refresh_recent: bool) -> dict[str, float] | None:
    """Short Interest eines Stichtags, summiert je Marktklasse (zwischengespeichert; die letzten 20 Tage neu laden)."""
    SI_DIR.mkdir(parents=True, exist_ok=True)
    path = SI_DIR / f"{date}.json"
    recent = pd.Timestamp(date) > pd.Timestamp.now() - pd.Timedelta(days=20)
    if path.exists() and not (refresh_recent and recent and time.time() - path.stat().st_mtime > 12 * 3600):
        return json.loads(path.read_text())
    tot: dict[str, float] = {}
    n = 0
    for off in range(0, 200_000, 5000):
        body = json.dumps({"limit": 5000, "offset": off, "fields": ["marketClassCode", "currentShortPositionQuantity"],
                           "compareFilters": [{"compareType": "EQUAL", "fieldName": "settlementDate",
                                               "fieldValue": date}]}).encode()
        req = urllib.request.Request(FINRA_SI_URL, data=body, headers={"Content-Type": "application/json",
                                                                       "Accept": "application/json"})
        rows = json.loads(urllib.request.urlopen(req, timeout=90).read() or b"[]")
        for r in rows:
            m = r.get("marketClassCode") or "?"
            tot[m] = tot.get(m, 0) + (r.get("currentShortPositionQuantity") or 0)
        n += len(rows)
        if len(rows) < 5000:
            break
    if n < 5000:   # Stichtag noch nicht (vollstaendig) veroeffentlicht
        return None
    path.write_text(json.dumps(tot))
    return tot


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
            if s and "SPX" in firm.get("x", ["SPX"]):   # nur S&P-500-Firmen (Median S&P 500)
                out.append(s)
    return out


def load(refresh: bool) -> tuple[dict, list]:
    data = {k: {} for k in ORDER}
    missing = []
    try:
        fin = finra_margin(refresh)
    except Exception as e:
        fin = None
        missing.append(f"FINRA Margin ({str(e)[:60]})")
    try:
        z1 = ds.fred("BOGZ1FL663067003Q", refresh)
    except Exception as e:
        z1 = None
        missing.append(f"Z.1 ({str(e)[:60]})")
    try:
        for k, ser in margin_measures(fin, z1, ds.fred("GDP", refresh)).items():
            data[k].update(ser)
    except Exception as e:
        missing.append(f"Margin-Kennzahlen ({str(e)[:60]})")
    firms = firm_short_series()
    try:
        agg = short_aggregate(firms)
        if agg.empty:
            raise ValueError("keine Firmenwerte (output/firmen fehlt?)")
        data["short"] = {"MED": agg["MED"]}
    except Exception as e:
        missing.append(f"Short Interest S&P 500 ({str(e)[:60]})")
    try:
        dates = sorted({d for s in firms for d in s.get("d", [])})
        counts, errs = {}, 0
        for d in dates:
            try:
                c = finra_totals(d, refresh)
            except Exception:
                errs += 1
                c = None
            if c:
                counts[d] = c
        ex = exchange_short(dates, counts)
        if ex.empty:
            raise ValueError("keine Stichtage geladen")
        data["short_exch"] = {k: ex[k] for k in EXCH}
        if errs:
            missing.append(f"Short Interest je Börse: {errs} Stichtage nicht geladen")
    except Exception as e:
        missing.append(f"Short Interest je Börse ({str(e)[:60]})")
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
