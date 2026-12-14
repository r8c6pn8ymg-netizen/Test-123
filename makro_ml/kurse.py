"""Kurscharts fuer den Reiter "Unternehmensbewertung (Mikro)": Schlusskurse je Zeiteinheit (1 Minute bis 12 Monate)
fuer alle S&P-500-Firmen. Quelle Yahoo Finance (regulaere Handelszeit, split-bereinigt, nicht dividendenbereinigt).

Ausgabe:
  output/kurse_index.json      gemeinsame Zeitachse je Zeiteinheit (Unix-Sekunden) + Stand
  output/kurse/<Buchstabe>.json je Firma und Zeiteinheit: Startversatz o, erster Kurs a, danach Differenzen d, in Einheiten
                               von 10^-p Dollar (p = 2 = Cent, wenn nicht angegeben; feiner bei sehr kleinen Kursen)
Kompakt, weil alle US-Aktien dieselben Handelszeiten haben (eine Zeitachse fuer alle) und Kursdifferenzen in Cent
kurze Zahlen sind. Fehlende Einzelkurse (z. B. Handelsaussetzung) werden mit dem letzten Kurs aufgefuellt.

Aufruf:  python kurse.py   (oder ueber pipeline.py)
"""
from __future__ import annotations

import json
import sys
import time

import numpy as np
import pandas as pd

import data_sources as ds
import firmen

OUT = firmen.OUT
NY = "America/New_York"

# Zeiteinheit: (id, Beschriftung, Quelle, Buendelung, Anzahl Kerzen)
# Quelle: Yahoo-Intervall und Zeitraum; Buendelung: Minuten ab Handelsbeginn 9:30 (Intraday) bzw. Kalender-Regel
INTERVALS = [
    ("1m", "1 Min", ("1m", "5d"), None, 390),
    ("5m", "5 Min", ("5m", "60d"), None, 470),
    ("15m", "15 Min", ("5m", "60d"), 15, 520),
    ("30m", "30 Min", ("5m", "60d"), 30, 520),
    ("1h", "1 Std", ("60m", "730d"), None, 560),
    ("2h", "2 Std", ("60m", "730d"), 120, 560),
    ("4h", "4 Std", ("60m", "730d"), 240, 600),
    ("12h", "12 Std", ("60m", "730d"), 720, 500),
    ("1D", "1 Tag", ("1d", "max"), None, 760),
    ("1W", "1 Woche", ("1d", "max"), "W", 520),
    ("1M", "1 Monat", ("1d", "max"), "M", 600),
    ("3M", "3 Monate", ("1d", "max"), "Q", 400),
    ("6M", "6 Monate", ("1d", "max"), "6M", 200),
    ("12M", "12 Monate", ("1d", "max"), "Y", 100),
]


def download(tickers: list[str], interval: str, period: str, chunk: int = 100) -> pd.DataFrame:
    """Schlusskurse (Spalten = Ticker) in Paketen; Yahoo-Ticker mit '-' statt '.'. Ein fehlgeschlagenes Paket
    wird einmal wiederholt."""
    import yfinance as yf
    parts = []
    for i in range(0, len(tickers), chunk):
        yt = [firmen.yahoo_sym(t) for t in tickers[i:i + chunk]]
        for attempt in range(2):
            try:
                d = yf.download(yt, period=period, interval=interval, auto_adjust=False, progress=False,
                                threads=True, group_by="column")["Close"]
                if isinstance(d, pd.Series):
                    d = d.to_frame(yt[0])
                parts.append(d)
                break
            except Exception:
                if attempt:
                    raise
                time.sleep(5)
    c = pd.concat(parts, axis=1)
    c = c.loc[:, ~c.columns.duplicated()]
    # Yahoo lehnt den vollen Zeitraum bei manchen juengeren Aktien ab -> einzeln mit kuerzerem Zeitraum nachladen
    empty = [t for t in c.columns if c[t].isna().all()]
    if empty and period.endswith("d") and period != "max":
        short = f"{int(int(period[:-1]) * 0.9)}d"
        try:
            d = yf.download(empty, period=short, interval=interval, auto_adjust=False, progress=False,
                            threads=True, group_by="column")["Close"]
            d = d.to_frame(empty[0]) if isinstance(d, pd.Series) else d
            for t in d.columns:
                c[t] = d[t].reindex(c.index)
        except Exception:
            pass
    c.columns = [x.replace("-", ".") for x in c.columns]
    return c


def bundle_intraday(c: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """Intraday-Kerzen zu groesseren buendeln, verankert am Handelsbeginn 9:30 New York (wie bei Aktien ueblich).
    Zeitstempel = Beginn der Kerze, Kurs = letzter Kurs darin."""
    idx = c.index.tz_convert(NY)
    mins = (idx.hour * 60 + idx.minute) - (9 * 60 + 30)
    key = pd.Index([f"{d}_{m // minutes}" for d, m in zip(idx.date, mins)])
    g = c.groupby(key, sort=False)
    out = g.last()
    first = pd.Series(c.index, index=key).groupby(level=0, sort=False).first().loc[out.index]
    out.index = pd.DatetimeIndex(first.values, tz="UTC").tz_convert(c.index.tz)
    return out.sort_index()


def bundle_calendar(c: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Tageskurse zu Woche/Monat/Quartal/Halbjahr/Jahr; Zeitstempel = erster Handelstag der Periode."""
    p = {"W": c.index.to_period("W-FRI"), "M": c.index.to_period("M"), "Q": c.index.to_period("Q"),
         "Y": c.index.to_period("Y")}.get(rule)
    if rule == "6M":
        key = pd.Index([f"{d.year}H{1 if d.month <= 6 else 2}" for d in c.index])
    else:
        key = pd.Index(p.astype(str))
    out = c.groupby(key, sort=False).last()
    out.index = pd.DatetimeIndex(pd.Series(c.index, index=key).groupby(level=0, sort=False).first().loc[out.index].values)
    return out.sort_index()


def encode(s: pd.Series, n_axis: int) -> dict | None:
    """Kursreihe auf der gemeinsamen Zeitachse -> {o: Startversatz, a: erster Kurs in Cent, d: Cent-Differenzen}."""
    s = s.ffill()
    first = s.first_valid_index()
    if first is None:
        return None
    o = int(s.index.get_loc(first))
    x = s.iloc[o:].to_numpy(dtype=float)
    if len(x) < 2:
        return None
    # Einheit: Cent; bei sehr kleinen (alten, split-bereinigten) Kursen feiner, damit mind. 4 gueltige Stellen bleiben
    lo = float(np.nanmin(np.abs(x[x != 0]))) if np.any(x != 0) else 1.0
    p = int(min(6, max(2, 3 - np.floor(np.log10(lo)))))
    q = np.round(x * 10 ** p).astype(np.int64)
    e = {"o": o, "a": int(q[0]), "d": np.diff(q).tolist()}
    if p != 2:
        e["p"] = p
    return e


def decode(e: dict) -> list[float]:
    """Gegenstueck zu encode (fuer Tests)."""
    p = e.get("p", 2)
    return list((np.cumsum([e["a"], *e["d"]]) / 10 ** p).round(p))


def main() -> int:
    t0 = time.time()
    tickers = firmen.universe(False)[0]["ticker"].tolist()   # S&P 500 plus Nasdaq-100-Firmen ausserhalb
    raw = {}
    for src in sorted({iv[2] for iv in INTERVALS}):
        raw[src] = download(tickers, *src)
        raw[src] = raw[src].dropna(how="all")
        print(f"  Yahoo {src[0]:>3} {src[1]:>4}: {raw[src].shape[0]} Zeilen, {raw[src].shape[1]} Ticker · {time.time() - t0:.0f} s", flush=True)
    axes, per_ticker = {}, {t: {} for t in tickers}
    for iv_id, label, src, rule, n in INTERVALS:
        c = raw[src]
        if src[0] == "1d":
            c = c.copy()
            c.index = pd.DatetimeIndex(c.index).tz_localize(None) if c.index.tz else pd.DatetimeIndex(c.index)
            if rule:
                c = bundle_calendar(c, rule)
        elif rule:
            c = bundle_intraday(c, rule)
        c = c.iloc[-n:]
        if c.index.tz is not None:
            ts = (c.index.tz_convert("UTC").tz_localize(None) - pd.Timestamp("1970-01-01")) // pd.Timedelta("1s")
        else:  # Tageswerte: Mitternacht UTC des Handelstags
            ts = (c.index - pd.Timestamp("1970-01-01")) // pd.Timedelta("1s")
        axes[iv_id] = {"label": label, "t": [int(x) for x in ts], "daily": src[0] == "1d"}
        for t in tickers:
            if t in c.columns:
                e = encode(c[t], len(c))
                if e:
                    per_ticker[t][iv_id] = e
    n_ok = sum(1 for d in per_ticker.values() if d)
    if n_ok < 450:   # zu wenige Firmen: alten Stand NICHT ueberschreiben
        print(f"FEHLER: nur {n_ok} Firmen mit Kursen – Dateien nicht geschrieben")
        return 1
    chunks: dict[str, dict] = {}
    for t, d in per_ticker.items():
        if d:
            chunks.setdefault(t[0].upper(), {})[t] = d
    (OUT / "kurse").mkdir(parents=True, exist_ok=True)
    for ch, recs in chunks.items():
        (OUT / "kurse" / f"{ch}.json").write_text(json.dumps(recs, separators=(",", ":")), encoding="utf-8")
    missing = [t for t, d in per_ticker.items() if not d]
    meta = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"),
            "intervals": [{"id": i, **axes[i]} for i, *_ in INTERVALS], "missing": missing,
            "source": "Yahoo Finance (regulaere Handelszeit, split-bereinigt, nicht dividendenbereinigt)"}
    (OUT / "kurse_index.json").write_text(ds.to_json(meta), encoding="utf-8")
    print(f"Kurscharts: {n_ok} Firmen, ohne Kurse: {', '.join(missing) or 'keine'} · {time.time() - t0:.0f} s")
    return 1 if n_ok < 450 else 0


if __name__ == "__main__":
    sys.exit(main())
