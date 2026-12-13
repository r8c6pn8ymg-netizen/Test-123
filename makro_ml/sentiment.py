"""Reiter "Sentiment Overall": Wo steht die Stimmung am US-Aktienmarkt heute, gemessen an mehreren unabhaengigen Quellen?

Jede Quelle wird woechentlich (Freitag) auf eine Gier-Skala gebracht: das gleitende Perzentil ihres Werts unter den
eigenen Werten der letzten fuenf Jahre (nur Vergangenheit, kein Blick in die Zukunft). 0 = so viel Angst wie selten,
100 = so viel Gier wie selten. Die Richtung jeder Quelle ist VOR dem Backtest festgelegt und folgt der ueblichen
Kontra-Lesart (viel Angst = Kaufgelegenheit, viel Gier = Vorsicht); sie wurde nicht nach dem Ergebnis gewaehlt.

Quellen im Gesamtwert (alle frei abrufbar, ohne Browser-Tarnung):
  * Kurs-Momentum S&P 500: Mittel aus RSI(9 Wochen), Lage im 13-Wochen-Bereich und z-Wert zum 20-Wochen-Schnitt
    (output/stats/GSPC.json, Yahoo ^GSPC)
  * AAII Sentiment Survey: Bullen minus Baeren, 4-Wochen-Schnitt (daten_sentiment/aaii.csv; neue Wochen traegt die
    taegliche Automatik von der offiziellen Seite www.aaii.com/sentimentsurvey in output/sentiment_daten/aaii.csv ein)
  * VIX (FRED VIXCLS), umgedreht: hoher VIX = Angst
  * Margin Debt: FINRA-Sollsalden, Veraenderung zum Vorjahr in % (erst 20 Tage nach Monatsende verwendet)
  * Positionierung der Vermoegensverwalter im E-Mini S&P 500, netto in % der offenen Kontrakte (CFTC TFF; Stichtag
    Dienstag, verwendet ab dem Freitag der Folgewoche)
  * Stocktwits SPY: Stimmungswert 0-100 je Monat ab 2018 (ueber das Stocktwits-Werkzeug; erst nach Monatsende
    verwendet, der laufende Monat nur als Anzeige)
Nur Anzeige (zaehlt nicht mit):
  * Google Trends USA ("stock market crash", "recession", "buy stocks") ueber SerpApi.
  * BofA Global Fund Manager Survey, durchschnittliche Kassenquote in %, umgedreht (viel Kasse = Angst). Es gibt keine
    frei abrufbare Datenreihe: die Monatswerte ab 01/2020 sind einzeln aus Presseberichten gesammelt, je Monat mit
    Quelle in daten_sentiment/bofa_cash.csv und ueber "von X %"-Angaben des Folgemonats gegengeprueft. Verwendet ab
    dem 21. des Umfragemonats. Zaehlt nicht mit, weil fuer den Test 2006-2016 keine Werte vorliegen.
    (Fruehere, von Screenshots abgelesene Werte waren falsch und wurden verworfen.)

CNN Fear & Greed ist nicht dabei, weil CNN
automatische Abrufe sperrt (der VIX ist ein Teil davon und steht hier fuer die Angst-Seite).

Ausgabe: output/sentiment.json.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.parse
from pathlib import Path

import numpy as np
import pandas as pd

import data_sources as ds

HERE = Path(__file__).parent
OUT = HERE / "output"
SEED = HERE / "daten_sentiment"          # Startbestand (im Repository)
LAUF = OUT / "sentiment_daten"           # laufend ergaenzter Bestand (wird mit veroeffentlicht und zurueckgelesen)

WIN_W, MIN_W = 260, 104                  # Perzentil-Fenster woechentlich: 5 Jahre, mindestens 2 Jahre
WIN_M, MIN_M = 60, 24                    # monatlich: 5 Jahre, mindestens 2 Jahre
LO, HI = 10, 90                          # Einzelquelle: <= 10 Angst-Extrem (Kaufsignal), >= 90 Gier-Extrem
ZONES = [(20, "Extreme Angst", "kauf"), (35, "Angst", "kauf"), (64.99, "Neutral", "neutral"),
         (79.99, "Gier", "vorsicht"), (100, "Extreme Gier", "vorsicht")]
KAUF_MAX, VORSICHT_MIN = 35, 65          # Gesamtwert: Kaufzone <= 35, keine Kaufzone >= 65 (vorab festgelegt)
HORIZONS = [4, 13, 26]
IS_END, OOS_START = "2016-12-31", "2017-01-01"
BT_START = "2006-01-01"

SOURCES = [  # id, Beschriftung, Farbe, zaehlt mit, Einheit, Erklaerung, Quelle
    ("momentum", "Kurs-Momentum S&P 500", "#7aa2f7", True, "Punkte 0–100",
     "Mittel aus RSI über 9 Wochen, Lage des Schlusskurses im Bereich der letzten 13 Wochen und Abstand zum "
     "20-Wochen-Schnitt (in Standardabweichungen). Hoch = der Markt ist stark gelaufen.",
     "Yahoo Finance ^GSPC, Wochenschluss Freitag"),
    ("aaii", "AAII Umfrage (Bullen − Bären)", "#e0af68", True, "Prozentpunkte",
     "Wöchentliche Umfrage unter US-Privatanlegern: Anteil der Optimisten minus Anteil der Pessimisten, "
     "Schnitt der letzten 4 Wochen. Hoch = Privatanleger sind sehr optimistisch.",
     "AAII Sentiment Survey (aaii.com), wöchentlich seit 1987"),
    ("vix", "VIX (umgedreht)", "#f7768e", True, "Indexpunkte",
     "Erwartete Schwankung des S&P 500 aus Optionspreisen. Hoher VIX = Angst; auf der Gier-Skala deshalb umgedreht. "
     "Angezeigt wird der VIX selbst.",
     "Cboe über FRED (VIXCLS), täglich, Freitagswert"),
    ("margin", "Margin Debt (Vorjahr %)", "#9ece6a", True, "% zum Vorjahr",
     "Kredit, den Anleger beim Broker für Wertpapierkäufe aufgenommen haben, Veränderung zum Vorjahr. "
     "Schnell steigender Kredit = Kauf auf Pump.",
     "FINRA Margin Statistics, monatlich (verwendet 20 Tage nach Monatsende)"),
    ("cftc", "Fonds-Positionierung S&P-Futures", "#bb9af7", True, "% der offenen Kontrakte",
     "Netto-Position der Vermögensverwalter (Pensionskassen, Fonds) im E-Mini S&P 500 in % aller offenen Kontrakte. "
     "Hoch = große Anleger sind schon stark investiert.",
     "CFTC Traders in Financial Futures, wöchentlich (verwendet ab dem Freitag der Folgewoche)"),
    ("stocktwits", "Stocktwits SPY", "#2ac3de", True, "Punkte 0–100",
     "Stimmung in den Nachrichten zum S&P-500-ETF SPY auf Stocktwits (0 = sehr pessimistisch, 100 = sehr "
     "optimistisch), Monatswert. Der laufende Monat wird erst nach Monatsende verwendet.",
     "Stocktwits, monatlich seit 2018"),
    ("bofa", "BofA Fondsmanager: Kassenquote (nur Anzeige)", "#ff9e64", False, "% Kasse",
     "Durchschnittlicher Kassenanteil in den Portfolios der von der Bank of America monatlich befragten "
     "Fondsmanager. Viel Kasse = Vorsicht/Angst, deshalb auf der Gier-Skala umgedreht. Zählt nicht zum Gesamtwert: "
     "erst seit 2020 gesammelt, für den Test 2006–2016 nicht vorhanden.",
     "BofA Global Fund Manager Survey, Monatswerte aus Presseberichten (Quelle je Monat in bofa_cash.csv); "
     "verwendet ab dem 21. des Umfragemonats"),
    ("gtrends", "Google Trends (nur Anzeige)", "#a9b1d6", False, "Gier-Index 0–100",
     "Suchinteresse in den USA an „stock market crash“ und „recession“ (Angst, umgedreht) sowie „buy stocks“ "
     "(Gier), je Begriff als Perzentil der eigenen Vergangenheit, dann gemittelt. Zählt nicht zum Gesamtwert: "
     "erst seit 2022 vorhanden, im Test nicht belastbar.",
     "Google Trends über SerpApi, wöchentlich seit 12/2021 (eine Woche zählt ab dem Montag danach)"),
]
IDS = [s[0] for s in SOURCES]
# Hoechstes normales Alter des neuesten Werts in Tagen (Erscheinungsrhythmus + Verzoegerung); darueber zeigt die Seite
# "Alt vom ...", denn dann ist eine Aktualisierung ausgeblieben.
MAX_ALTER = {"momentum": 10, "aaii": 14, "vix": 10, "margin": 80, "cftc": 17, "stocktwits": 45, "bofa": 50, "gtrends": 21}
CONS = [s[0] for s in SOURCES if s[3]]


# ---------------------------------------------------------------- Daten
def read_csv_merged(name: str, date_col: str = "date") -> pd.DataFrame:
    """Startbestand aus dem Repository plus laufender Bestand; bei gleichem Datum gewinnt der laufende Bestand."""
    parts = []
    for folder in (SEED, LAUF):
        p = folder / name
        if p.exists():
            df = pd.read_csv(p)
            df[date_col] = pd.to_datetime(df[date_col])
            parts.append(df)
    if not parts:
        raise FileNotFoundError(name)
    df = pd.concat(parts, ignore_index=True)
    return df.drop_duplicates(date_col, keep="last").sort_values(date_col).reset_index(drop=True)


def spx_daily(path: Path = OUT / "stats" / "GSPC.json") -> pd.Series:
    s = json.loads(path.read_text(encoding="utf-8"))["series"]
    idx = pd.Timestamp(s["d0"]) + pd.to_timedelta(np.asarray(s["d"], dtype=int), unit="D")
    return pd.Series(np.asarray(s["c"], dtype=float), index=idx).dropna()


def weekly_close(px: pd.Series) -> pd.Series:
    """Letzter Schlusskurs je Woche (Freitag als Datum); die laufende Woche nur, wenn ihr Freitag erreicht ist."""
    w = px.resample("W-FRI").last().dropna()
    if len(w) and w.index[-1] > px.index[-1]:
        w = w.iloc[:-1]
    return w


def rsi(c: pd.Series, n: int) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def momentum(w: pd.Series) -> pd.Series:
    lo, hi = w.rolling(13).min(), w.rolling(13).max()
    stoch = 100 * (w - lo) / (hi - lo).replace(0, np.nan)
    z = (w - w.rolling(20).mean()) / w.rolling(20).std()
    zz = (z * 20 + 50).clip(0, 100)
    return pd.concat([rsi(w, 9), stoch, zz], axis=1).mean(axis=1, skipna=False)


def asof(s: pd.Series, avail: pd.DatetimeIndex, weeks: pd.DatetimeIndex) -> pd.Series:
    """Wert je Freitag = letzter Wert, der an diesem Freitag schon bekannt war (avail = Tag der Verfuegbarkeit)."""
    a = pd.Series(s.values, index=avail).sort_index()
    a = a[~a.index.duplicated(keep="last")].dropna()
    return a.reindex(a.index.union(weeks)).ffill().reindex(weeks)


def past_pct(s: pd.Series, win: int, minp: int) -> pd.Series:
    """Perzentil (0-100) des aktuellen Werts unter den letzten `win` Werten inkl. heute; Gleichstand zaehlt halb."""
    v = s.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    for i in range(len(v)):
        if np.isnan(v[i]):
            continue
        w = v[max(0, i - win + 1):i + 1]
        w = w[~np.isnan(w)]
        if len(w) < minp:
            continue
        out[i] = 100 * ((w < v[i]).sum() + 0.5 * ((w == v[i]).sum() - 1)) / (len(w) - 1)
    return pd.Series(out, index=s.index)


def gtrends_greed(gt: pd.DataFrame) -> pd.Series:
    """Gier-Index aus Google Trends; Perzentile je Begriff sind unabhaengig von Googles Skalierung auf das Maximum."""
    g = gt[gt.get("partial", 0) == 0].set_index("date")
    parts = [past_pct(g["buy_stocks"], WIN_W, 26),
             100 - past_pct(g["stock_market_crash"], WIN_W, 26),
             100 - past_pct(g["recession"], WIN_W, 26)]
    return pd.concat(parts, axis=1).mean(axis=1, skipna=False)


def load_sources(refresh: bool, missing: list, extra: dict | None = None) -> tuple[pd.Series, dict, dict]:
    """-> Wochenschluss S&P 500, Rohwert je Quelle und Gier-Perzentil je Quelle (je auf Freitage).

    extra: nimmt Werte auf, die nur angezeigt werden (laufender Stocktwits-Monat)."""
    extra = {} if extra is None else extra
    w = weekly_close(spx_daily())
    weeks = w.index
    raw, pct = {}, {}

    m = momentum(w)
    raw["momentum"], pct["momentum"] = m, past_pct(m, WIN_W, MIN_W)
    extra["stand_momentum"] = w.index[-1]

    try:
        a = read_csv_merged("aaii.csv")
        spread4 = (100 * (a["bull"] - a["bear"])).rolling(4).mean()
        r = asof(spread4, pd.DatetimeIndex(a["date"]), weeks)
        raw["aaii"], pct["aaii"] = r, past_pct(r, WIN_W, MIN_W)
        extra["stand_aaii"] = a["date"].iloc[-1]
    except Exception as e:
        missing.append(f"AAII ({str(e)[:60]})")

    try:
        vix = ds.fred("VIXCLS", refresh)
        r = asof(vix, vix.index, weeks)
        raw["vix"], pct["vix"] = r, 100 - past_pct(r, WIN_W, MIN_W)
        extra["stand_vix"] = vix.index[-1]
    except Exception as e:
        missing.append(f"VIX ({str(e)[:60]})")

    try:
        import stimmung
        fin = stimmung.finra_margin(refresh)["debit"].dropna()
        yoy = (100 * (fin / fin.shift(12) - 1)).dropna()
        avail = yoy.index + pd.offsets.MonthEnd(0) + pd.Timedelta(days=20)
        pm = past_pct(yoy, WIN_M, MIN_M)
        raw["margin"], pct["margin"] = asof(yoy, avail, weeks), asof(pm, avail, weeks)
        extra["stand_margin"] = yoy.index[-1] + pd.offsets.MonthEnd(0)
    except Exception as e:
        missing.append(f"Margin Debt ({str(e)[:60]})")

    try:
        import stimmung
        am = stimmung.tff_measures(stimmung.tff(stimmung.TFF["ES"], refresh))["am_net"].dropna()
        r = asof(am, am.index + pd.Timedelta(days=10), weeks)
        raw["cftc"], pct["cftc"] = r, past_pct(r, WIN_W, MIN_W)
        extra["stand_cftc"] = am.index[-1]
    except Exception as e:
        missing.append(f"CFTC ({str(e)[:60]})")

    try:
        st = read_csv_merged("stocktwits_spy.csv")
        done = st[st["partial"] == 0].set_index("date")["stocktwits_spy"].astype(float)
        avail = done.index + pd.Timedelta(days=1)
        pm = past_pct(done, WIN_M, MIN_M)
        raw["stocktwits"], pct["stocktwits"] = asof(done, avail, weeks), asof(pm, avail, weeks)
        extra["stand_stocktwits"] = done.index[-1]
        part = st[st["partial"] == 1]
        if len(part):   # laufender Monat: zaehlt erst nach Monatsende, nur als Hinweis angezeigt
            extra["stocktwits"] = {"d": part["date"].iloc[-1].strftime("%Y-%m-%d"),
                                   "v": float(part["stocktwits_spy"].iloc[-1])}
    except Exception as e:
        missing.append(f"Stocktwits ({str(e)[:60]})")

    try:
        bo = read_csv_merged("bofa_cash.csv")
        cash = bo.set_index("date")["bofa_cash"].astype(float).dropna()
        avail = cash.index + pd.Timedelta(days=20)   # Umfrage erscheint Mitte des Monats (meist 3. Dienstag)
        pm = 100 - past_pct(cash, WIN_M, MIN_M)       # viel Kasse = Angst -> umgedreht
        raw["bofa"], pct["bofa"] = asof(cash, avail, weeks), asof(pm, avail, weeks)
        extra["stand_bofa"] = cash.index[-1] + pd.Timedelta(days=20)
    except Exception as e:
        missing.append(f"BofA Kassenquote ({str(e)[:60]})")

    try:
        gt = read_csv_merged("google_trends.csv")
        gi = gtrends_greed(gt)
        avail = gi.index + pd.Timedelta(days=8)      # Woche So-Sa, bekannt ab Montag danach
        r = asof(gi, avail, weeks)
        raw["gtrends"], pct["gtrends"] = r, r       # der Index ist selbst schon eine Perzentil-Skala
        extra["stand_gtrends"] = gi.dropna().index[-1] + pd.Timedelta(days=6)
    except Exception as e:
        missing.append(f"Google Trends ({str(e)[:60]})")
    return w, raw, pct


# ---------------------------------------------------------------- Konsens
def zone(score: float) -> tuple[str, str]:
    """<= 20 Extreme Angst, <= 35 Angst (Kaufzone); < 65 Neutral; < 80 Gier, sonst Extreme Gier (keine Kaufzone)."""
    if score <= 20:
        return "Extreme Angst", "kauf"
    if score <= KAUF_MAX:
        return "Angst", "kauf"
    if score < VORSICHT_MIN:
        return "Neutral", "neutral"
    if score < 80:
        return "Gier", "vorsicht"
    return "Extreme Gier", "vorsicht"


def consensus(pct: dict) -> pd.DataFrame:
    cols = [k for k in CONS if k in pct]
    P = pd.concat([pct[k] for k in cols], axis=1, keys=cols)
    df = pd.DataFrame(index=P.index)
    df["avail_n"] = P.notna().sum(axis=1)
    df["buy_n"] = (P <= LO).sum(axis=1)
    df["sell_n"] = (P >= HI).sum(axis=1)
    df["net"] = df["buy_n"] - df["sell_n"]
    df["score"] = P.mean(axis=1).where(df["avail_n"] >= 3)
    return df


# ---------------------------------------------------------------- Backtest
def fwd_returns(w: pd.Series, h: int) -> pd.Series:
    return 100 * (w.shift(-h) / w - 1)


def _grp(r: pd.Series, mask: pd.Series, h: int) -> dict:
    x = r[mask].dropna()
    if not len(x):
        return {"n": 0}
    runs = int((mask & ~mask.shift(1, fill_value=False)).reindex(x.index).sum())
    nov = x.iloc[::h]                     # nicht ueberlappende Stichprobe (jede h-te Woche)
    return {"n": int(len(x)), "episoden": runs, "mean": round(float(x.mean()), 2),
            "median": round(float(x.median()), 2), "hit": round(float(100 * (x > 0).mean()), 1),
            "n_unabh": int(len(nov))}


def backtest(w: pd.Series, cons: pd.DataFrame, pct: dict) -> dict:
    periods = {"IS": (BT_START, IS_END), "OOS": (OOS_START, None)}
    res = {"periods": {k: [a, b or w.index[-1].strftime("%Y-%m-%d")] for k, (a, b) in periods.items()}, "rows": []}
    for h in HORIZONS:
        r = fwd_returns(w, h)
        for pname, (a, b) in periods.items():
            sl = slice(a, b)
            rr, sc = r.loc[sl], cons["score"].loc[sl]
            base = rr.notna() & sc.notna()
            groups = {"Alle Wochen": base,
                      f"Kaufzone (≤ {KAUF_MAX})": base & (sc <= KAUF_MAX),
                      "Neutral": base & (sc > KAUF_MAX) & (sc < VORSICHT_MIN),
                      f"Keine Kaufzone (≥ {VORSICHT_MIN})": base & (sc >= VORSICHT_MIN),
                      "≥ 2 Quellen Angst-Extrem": base & (cons["buy_n"].loc[sl] >= 2),
                      "≥ 2 Quellen Gier-Extrem": base & (cons["sell_n"].loc[sl] >= 2)}
            for k in IDS:
                if k in pct:
                    p = pct[k].loc[sl]
                    groups[f"{k}: Angst-Extrem (≤ {LO})"] = base & (p <= LO)
                    groups[f"{k}: Gier-Extrem (≥ {HI})"] = base & (p >= HI)
            for g, mask in groups.items():
                res["rows"].append({"h": h, "period": pname, "group": g, **_grp(rr, mask, h)})
            ok = base & sc.notna()
            res["rows"].append({"h": h, "period": pname, "group": "Spearman Gesamtwert ↔ Rendite",
                                "rho": round(float(sc[ok].rank().corr(rr[ok].rank())), 3), "n": int(ok.sum())})
    return res


# ---------------------------------------------------------------- Google Trends (optional, mit Schluessel)
def update_gtrends() -> str | None:
    """Laedt Google Trends ueber SerpApi neu, wenn SERPAPI_KEY gesetzt ist; sonst bleibt der Bestand ("Alt vom")."""
    key = os.environ.get("SERPAPI_KEY")
    if not key:
        return "SERPAPI_KEY nicht gesetzt"
    q = urllib.parse.urlencode({"engine": "google_trends", "data_type": "TIMESERIES", "geo": "US",
                                "date": "today 5-y", "q": "stock market crash,recession,buy stocks",
                                "api_key": key})
    raw = ds._download("https://serpapi.com/search.json?" + q)
    rows = []
    for t in json.loads(raw)["interest_over_time"]["timeline_data"]:
        v = {x["query"]: x.get("extracted_value") for x in t["values"]}
        d = pd.to_datetime(int(t["timestamp"]), unit="s").strftime("%Y-%m-%d")
        rows.append({"date": d, "stock_market_crash": v.get("stock market crash"),
                     "recession": v.get("recession"), "buy_stocks": v.get("buy stocks"),
                     "partial": 1 if t.get("partial_data") else 0})
    if len(rows) < 200:
        return f"nur {len(rows)} Wochen geliefert"
    LAUF.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(LAUF / "google_trends.csv", index=False)
    return None


# ---------------------------------------------------------------- Ausgabe
def _ser(s: pd.Series, nd: int = 2) -> list:
    return [None if pd.isna(v) else round(float(v), nd) for v in s.values]


def build(refresh: bool = True) -> dict:
    missing: list[str] = []
    if refresh:
        err = update_gtrends()
        if err:
            missing.append(f"Google Trends nicht neu geladen ({err})")
    extra: dict = {}
    w, raw, pct = load_sources(refresh, missing, extra)
    cons = consensus(pct)
    bt = backtest(w, cons, pct)
    start = pd.Timestamp("1990-01-01")
    idx = w.index[w.index >= start]
    last = cons["score"].last_valid_index()
    sources = []
    for sid, lab, col, inc, unit, expl, src in SOURCES:
        if sid not in raw:
            continue
        r, p = raw[sid].reindex(idx), pct[sid].reindex(idx)
        lv = p.last_valid_index()
        now = None
        if lv is not None:
            z, kind = zone(float(p[lv]))
            now = {"d": lv.strftime("%Y-%m-%d"), "pct": round(float(p[lv]), 1), "zone": z, "kind": kind,
                   "raw": None if pd.isna(r[lv]) else round(float(r[lv]), 2)}
        rv = r.last_valid_index()
        sources.append({"id": sid, "label": lab, "color": col, "in_consensus": inc, "unit": unit,
                        "explain": expl, "source": src, "now": now, "laufend": extra.get(sid),
                        "stand": extra[f"stand_{sid}"].strftime("%Y-%m-%d") if f"stand_{sid}" in extra else None,
                        "max_alter": MAX_ALTER[sid],
                        "raw_now": None if rv is None else {"d": rv.strftime("%Y-%m-%d"), "v": round(float(r[rv]), 2)},
                        "raw": _ser(r), "pct": _ser(p, 1)})
    z, kind = zone(float(cons.at[last, "score"]))
    out = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"),
           "d": [d.strftime("%Y-%m-%d") for d in idx], "spx": _ser(w.reindex(idx)),
           "score": _ser(cons["score"].reindex(idx), 1),
           "buy_n": [int(v) for v in cons["buy_n"].reindex(idx)], "sell_n": [int(v) for v in cons["sell_n"].reindex(idx)],
           "avail_n": [int(v) for v in cons["avail_n"].reindex(idx)],
           "now": {"d": last.strftime("%Y-%m-%d"), "score": round(float(cons.at[last, "score"]), 1), "zone": z,
                   "kind": kind, "buy_n": int(cons.at[last, "buy_n"]), "sell_n": int(cons.at[last, "sell_n"]),
                   "avail_n": int(cons.at[last, "avail_n"])},
           "zones": {"kauf_max": KAUF_MAX, "vorsicht_min": VORSICHT_MIN, "lo": LO, "hi": HI,
                     "liste": [[lim, name, k] for lim, name, k in ZONES]},
           "sources": sources, "backtest": bt, "missing": missing,
           "hinweis": "Stimmung ist ein Kontra-Indikator mit schwacher, unsicherer Vorhersagekraft. Der Backtest "
                      "zeigt, wie sich der S&P 500 nach den Zonen früher entwickelt hat; das ist keine Garantie und "
                      "keine Anlageempfehlung."}
    return out


def main(refresh: bool = True) -> int:
    out = build(refresh)
    OUT.mkdir(exist_ok=True)
    (OUT / "sentiment.json").write_text(ds.to_json(out), encoding="utf-8")
    n = out["now"]
    print(f"  Sentiment Overall {n['d']}: {n['score']} ({n['zone']}), Angst-Extrem {n['buy_n']}, "
          f"Gier-Extrem {n['sell_n']} von {n['avail_n']} Quellen")
    for s in out["sources"]:
        print(f"    {s['label'][:34]:34s} {s['now']}")
    if out["missing"]:
        print("  Sentiment fehlt:", ", ".join(out["missing"]))
    return 0 if len([s for s in out["sources"] if s["in_consensus"]]) >= 4 else 1


if __name__ == "__main__":
    sys.exit(main(refresh="--cache" not in sys.argv))
