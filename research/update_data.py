"""Lädt die aktuellen AAII- und CNN-Daten und baut alle abgeleiteten Dateien neu.

Aufruf:  python3 research/update_data.py
Benötigt Netz-Zugriff auf www.aaii.com und production.dataviz.cnn.io.
BofA-Werte (monatlich) werden von Hand in data/bofa_sent.csv und data/bofa_cash.csv ergänzt.
"""
import io
import json
import os
import urllib.request

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
DASH = os.path.join(HERE, "dashboard")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"


def get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def fetch_aaii():
    raw = get("https://www.aaii.com/files/surveys/sentiment.xls")
    x = pd.read_excel(io.BytesIO(raw), sheet_name="SENTIMENT", header=None, skiprows=5)
    x = x[[0, 1, 2, 3, 12]]
    x.columns = ["date", "bull", "neutral", "bear", "spx"]
    x["date"] = pd.to_datetime(x.date, errors="coerce")
    x = x.dropna(subset=["date", "bull", "bear"])
    x["spread"] = x.bull - x.bear
    x[["date", "bull", "neutral", "bear", "spread"]].to_csv(os.path.join(DATA, "aaii.csv"), index=False)
    y = pd.read_excel(io.BytesIO(raw), sheet_name="SENTIMENT", header=None, skiprows=5)[[0, 10, 11, 12]]
    y.columns = ["date", "hi", "lo", "spx"]
    y["date"] = pd.to_datetime(y.date, errors="coerce")
    y.dropna().to_csv(os.path.join(DATA, "spx_weekly.csv"), index=False)
    print("AAII bis", x.date.max().date())


def fetch_cnn():
    raw = get("https://production.dataviz.cnn.io/index/fearandgreed/graphdata/2020-07-15",
              {"Referer": "https://edition.cnn.com/", "Accept": "application/json"})
    d = json.loads(raw)
    out = {}
    for k, v in d.items():
        if isinstance(v, dict) and isinstance(v.get("data"), list):
            out[k] = pd.Series({pd.to_datetime(p["x"], unit="ms").normalize(): p["y"] for p in v["data"]})
    df = pd.DataFrame(out)
    df.index.name = "date"
    df.to_csv(os.path.join(DATA, "cnn.csv"))
    print("CNN bis", df.index.max().date())


def rsi(s, n):
    d = s.diff()
    u = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + u / dn)


def weekly_start(s):
    s = s.copy()
    s.index = pd.to_datetime(s.index).to_period("W-SUN").start_time
    return s.groupby(level=0).last()


def build_dashboard():
    os.makedirs(DASH, exist_ok=True)
    a = pd.read_csv(os.path.join(DATA, "aaii.csv"), parse_dates=["date"]).set_index("date")["spread"] * 100
    spxf = pd.read_csv(os.path.join(DATA, "spx_weekly.csv"), parse_dates=["date"]).set_index("date")
    spx = spxf["spx"]
    cnn = pd.read_csv(os.path.join(DATA, "cnn.csv"), index_col=0, parse_dates=True)
    cnn_fg = cnn["fear_and_greed_historical"].dropna()
    # S&P-Wochenkurs: AAII-Datei, ab 2020 ergänzt um CNNs täglichen S&P-Schlusskurs (aktueller)
    spx_w = weekly_start(spx)
    cnn_spx = weekly_start(cnn["market_momentum_sp500"].dropna())
    spx_w = spx_w.combine_first(cnn_spx)
    spx_w.update(cnn_spx)

    def mon(name, col):
        s = pd.read_csv(os.path.join(DATA, name), index_col=0, parse_dates=True)[col]
        s.index = s.index + pd.Timedelta(days=19)
        return weekly_start(s)

    w = pd.DataFrame({"spx": spx_w, "aaii": weekly_start(a), "cnn": weekly_start(cnn_fg),
                      "bofa": mon("bofa_sent.csv", "bofa_sent"), "cash": mon("bofa_cash.csv", "bofa_cash")})
    w = w.sort_index()
    a_w = weekly_start(a)
    w["aaii4"] = a_w.rolling(4).mean().reindex(w.index)
    w[["aaii", "aaii4", "bofa", "cash"]] = w[["aaii", "aaii4", "bofa", "cash"]].ffill()
    w = w[w.index >= "1999-01-01"].dropna(subset=["spx"])
    # Wochen-Oszillator auf dem S&P (nur Schlusskurse verfügbar → Spanne aus Schlusskursen)
    c = w.spx
    hi = weekly_start(spxf["hi"]).reindex(w.index) if "hi" in spxf else None
    lo = weekly_start(spxf["lo"]).reindex(w.index) if "lo" in spxf else None
    hi = c if hi is None else hi.fillna(c).clip(lower=c)
    lo = c if lo is None else lo.fillna(c).clip(upper=c)
    st = (c - lo.rolling(13).min()) / (hi.rolling(13).max() - lo.rolling(13).min()) * 100
    z = ((c - c.rolling(20).mean()) / c.rolling(20).std() * 20 + 50).clip(0, 100)
    w["osc"] = (rsi(c, 9) + st + z) / 3
    s_aaii = (w.aaii4.clip(-30, 30) + 30) / 60 * 100
    num = 2 * w.osc + s_aaii.fillna(0) + w.cnn.fillna(0)
    den = 2 + s_aaii.notna() + w.cnn.notna()
    w["score"] = num / den
    w["zone"] = np.select([w.score >= 80, w.score >= 75, w.score <= 20, w.score <= 25],
                          ["Extreme Gier", "Gier", "Extreme Angst", "Angst"], "Neutral")
    w.index.name = "week"
    out = w.reset_index()
    out["week"] = out.week.dt.strftime("%Y-%m-%d")
    out = out[out.week >= "2005-01-01"].round(2)
    out.to_csv(os.path.join(DASH, "sentiment_weekly.csv"), index=False)
    print("Dashboard-Daten:", len(out), "Wochen bis", out.week.iloc[-1], "Score", out.score.iloc[-1])


GTRENDS_TERMS = {"stock_market_crash": -1, "recession": -1, "buy_stocks": 1}   # -1 = Angst-Begriff, invertiert
# Backtest (nur 2022-12 bis 2026, IS 2022-12–2023 / OOS 2024–2026): Richtung in beiden Teilen kontra (Spearman -0,30),
# aber nur ~5-7 Kaufwochen je Teil und kaum unabhängige Episoden -> nicht belastbar. Deshalb nur Anzeige, nicht im Konsens.
GTRENDS_IN_CONSENSUS = False


def rolling_pct(s, n=260, min_periods=52):
    """Perzentil des aktuellen Werts unter den vorherigen n Werten (nur Vergangenheit)."""
    s = s.dropna()
    return s.rolling(n, min_periods=min_periods).apply(lambda a: (a[:-1] <= a[-1]).mean() * 100, raw=True)


def load_gtrends(path=None):
    """Google-Trends-Wochenwerte (SerpApi, USA) -> Gier-Index 0-100 je Montag, ohne Look-ahead.

    Google skaliert jede Reihe auf ihr Maximum im Abruffenster (Zukunftswissen). Rangbasierte Perzentile
    sind gegen diese Skalierung unempfindlich. Die Google-Woche (So-Sa) gilt erst ab dem folgenden Sonntag
    als bekannt (Signal ab dem Montag danach, Einstieg zum Freitagsschluss dieser Woche); unvollständige Wochen werden verworfen.
    """
    path = path or os.path.join(DATA, "google_trends.csv")
    if not os.path.exists(path):
        return pd.Series(dtype=float, name="gtrends")
    g = pd.read_csv(path, parse_dates=["date"])
    if "partial" in g:
        g = g[g.partial == 0]
    g = g.set_index(g.date + pd.Timedelta(days=8))   # So-Sa-Woche -> erst ab Montag danach nutzbar
    parts = []
    for term, sign in GTRENDS_TERMS.items():
        p = rolling_pct(g[term].astype(float), min_periods=26)
        parts.append(p if sign > 0 else 100 - p)
    comp = pd.concat(parts, axis=1).mean(axis=1, skipna=False)
    return weekly_start(comp).rename("gtrends")


def build_overall():
    """Seite 'Sentiment Overall': alle Quellen auf 0-100, Zonen 30/70, Konsens = Anzahl Quellen in Angst/Gier."""
    w = pd.read_csv(os.path.join(DASH, "sentiment_weekly.csv"), parse_dates=["week"]).set_index("week")
    st = pd.read_csv(os.path.join(DATA, "stocktwits_spy.csv"), parse_dates=["date"])
    st["avail"] = st.date + pd.Timedelta(days=1)          # Monats-/Wochenwert erst nach Ablauf bekannt
    st = weekly_start(st.set_index("avail")["stocktwits_spy"])
    o = pd.DataFrame(index=w.index)
    o["spx"] = w.spx
    o["momentum"] = w.osc
    o["aaii"] = (w.aaii4.clip(-30, 30) + 30) / 60 * 100
    o["cnn"] = w.cnn
    o["bofa"] = w.bofa * 10
    o["stocktwits"] = st.reindex(o.index.union(st.index)).ffill().reindex(o.index)
    o.loc[o.index < "2022-01-03", "stocktwits"] = np.nan
    gt = load_gtrends()
    o["gtrends"] = gt.reindex(o.index)
    src = ["momentum", "aaii", "cnn", "bofa", "stocktwits"]
    shown = src + ["gtrends"]
    if GTRENDS_IN_CONSENSUS:
        src = shown
    # Historisches Perzentil je Quelle: Lage im Vergleich zu den letzten ~5 Jahren (nur Vergangenheit)
    for k in shown:
        o[k + "_pct"] = rolling_pct(o[k], min_periods=26 if k == "gtrends" else 52).reindex(o.index)
        q = o[k + "_pct"]
        if k == "bofa":   # BofA wirkt im Backtest als Trend-Indikator: hoch = kaufen
            sig = np.select([q >= 90, q <= 10], [1, -1], 0)
        else:             # Kontra: historisch sehr tief = kaufen, sehr hoch = verkaufen
            sig = np.select([q <= 10, q >= 90], [1, -1], 0)
        o[k + "_sig"] = np.where(q.isna(), np.nan, sig)
    sigs = o[[k + "_sig" for k in src]]
    o["buy_n"] = (sigs == 1).sum(axis=1)
    o["sell_n"] = (sigs == -1).sum(axis=1)
    o["avail_n"] = sigs.notna().sum(axis=1)
    o["net"] = o.buy_n - o.sell_n
    o["consensus"] = np.select([o.net >= 2, o.net >= 1, o.net <= -2, o.net <= -1],
                               ["Stark kaufen", "Kaufen", "Stark verkaufen", "Verkaufen"], "Neutral")
    o.index.name = "week"
    out = o.reset_index()
    out["week"] = out.week.dt.strftime("%Y-%m-%d")
    out = out[out.week >= "2005-01-01"].round(1)
    out.to_csv(os.path.join(DASH, "sentiment_overall.csv"), index=False)
    # Backtest-Tabelle der Gesamtentscheidung
    b = o.copy()
    for H in (4, 13, 26):
        b[f"f{H}"] = (b.spx.shift(-H) / b.spx - 1) * 100
    rows = []
    for per, (a1, a2) in {"2006–2016": ("2006", "2016"), "2017–2026": ("2017", "2027")}.items():
        d = b.loc[a1:a2].dropna(subset=["f13"])
        for z in ["Stark kaufen", "Kaufen", "Neutral", "Verkaufen", "Stark verkaufen", "Alle Wochen"]:
            e = d if z == "Alle Wochen" else d[d.consensus == z]
            if not len(e):
                continue
            rows.append({"Zeitraum": per, "Signal": z, "Wochen": len(e),
                         "Ø 4 Wo. %": round(e.f4.mean(), 1), "Ø 13 Wo. %": round(e.f13.mean(), 1),
                         "Ø 26 Wo. %": round(e.f26.mean(), 1), "Treffer 13 Wo. %": round((e.f13 > 0).mean() * 100)})
    # Google Trends allein (eigene Zeiträume, da Daten erst ab Ende 2022 Signale liefern)
    lab = {1: "Kaufen", 0: "Neutral", -1: "Verkaufen"}
    for per, (a1, a2) in {"Google Trends IS 2022–2023": ("2022", "2023"),
                          "Google Trends OOS 2024–2026": ("2024", "2027")}.items():
        d = b.loc[a1:a2].dropna(subset=["f13", "gtrends_sig"])
        for sgn in (1, 0, -1, None):
            e = d if sgn is None else d[d.gtrends_sig == sgn]
            if not len(e):
                continue
            rows.append({"Zeitraum": per, "Signal": "Alle Wochen" if sgn is None else lab[sgn], "Wochen": len(e),
                         "Ø 4 Wo. %": round(e.f4.mean(), 1), "Ø 13 Wo. %": round(e.f13.mean(), 1),
                         "Ø 26 Wo. %": round(e.f26.mean(), 1), "Treffer 13 Wo. %": round((e.f13 > 0).mean() * 100)})
    pd.DataFrame(rows).to_csv(os.path.join(DASH, "overall_backtest.csv"), index=False)
    print("Overall:", out.iloc[-1].to_dict())


if __name__ == "__main__":
    import sys
    if "--offline" not in sys.argv:
        fetch_aaii()
        fetch_cnn()
    build_dashboard()
    build_overall()
    import make_pine
    make_pine.main()
