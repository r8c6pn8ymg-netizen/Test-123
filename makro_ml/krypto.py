"""Krypto-Konsens: sechs Indikatoren (Sentiment, Momentum, Crash-Warnung, HMM, ATR Flux, MS-AR), Konsens und Ring wie
im Video-Vorbild, fuer Bitcoin und weitere Kryptos (Liste ASSETS). Eigene Nachbildung nach dem Transkript (die
Original-Formeln sind nicht veroeffentlicht); fuer alle Kryptos dieselben Formeln, nichts je Krypto angepasst.

Regeln:
- Jeder Wert am Tag t nutzt nur Daten bis Tag t; Google-Trends-Werte erst nach Ablauf ihrer Woche bzw. ihres Monats.
  Gehandelt wird im Backtest ab t+1. Die laufende (unfertige) UTC-Tageskerze wird verworfen.
- Skala 0-100, Schwelle 50. Crash-Warnung: ueber 50 = baerisch; alle anderen: ueber 50 = bullisch.
- Konsens: 4-6 bullisch = gruen, 0-2 = rot, 3 = gelb.
- Fehlt eine Quelle fuer eine Krypto (z. B. Funding vor dem Start des Perpetuals), rechnet der Indikator mit den
  uebrigen Bestandteilen. Faellt eine Quelle aus, bleibt ihr letzter gespeicherter Stand ("stale"); nichts wird geschaetzt.
- Crypto Fear & Greed gilt fuer den ganzen Kryptomarkt und wird fuer alle Kryptos genutzt.

Rohstoffe (Liste ROHSTOFFE, Yahoo-Futures) mit denselben Formeln; dort fehlen die kryptospezifischen Quellen Fear & Greed,
Funding und On-Chain, die Fenster gelten in Kalendertagen (252 Handelstage je Jahr, Funktion skala).

Aufruf: python3 -W ignore krypto.py [--cache] [--nur=krypto|rohstoffe] -> output/krypto/index.json und
output/krypto/<id>.json (bitcoin.json = btc).
Google Trends (SerpApi) wird je Krypto hoechstens woechentlich (Wochenreihe) bzw. monatlich (Monatsreihe) neu geladen."""
from __future__ import annotations

import io
import json
import os
import sys
import time
import urllib.parse
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

import data_sources as ds

HERE = Path(__file__).parent
CACHE = HERE / "cache" / "krypto"
OUT = HERE / "output" / "krypto"
WIN = 365            # Fenster der Perzentile (Tage)
START = "2016-01-01"  # Anzeige und Backtest
KOSTEN_BP = 10        # Kosten je Positionswechsel im Backtest
IND = ("sent", "mom", "crash", "hmm", "atrf", "msar")
# id, Name, Yahoo, Deribit-Perpetual (Funding), Google-Suchwort, Coin-Metrics-Kuerzel (On-Chain), CFTC-Code (CME)
ASSETS = [
    {"id": "btc", "name": "Bitcoin", "yahoo": "BTC-USD", "deribit": "BTC-PERPETUAL", "trend": "bitcoin", "cm": "btc", "cftc": "133741"},
    {"id": "eth", "name": "Ethereum", "yahoo": "ETH-USD", "deribit": "ETH-PERPETUAL", "trend": "ethereum", "cm": "eth", "cftc": "146021"},
    {"id": "sol", "name": "Solana", "yahoo": "SOL-USD", "deribit": "SOL_USDC-PERPETUAL", "trend": "solana", "cm": None, "cftc": "177741"},
    {"id": "xrp", "name": "XRP", "yahoo": "XRP-USD", "deribit": "XRP_USDC-PERPETUAL", "trend": "xrp", "cm": "xrp", "cftc": "176740"},
    {"id": "bnb", "name": "BNB", "yahoo": "BNB-USD", "deribit": "BNB_USDC-PERPETUAL", "trend": "bnb", "cm": "bnb", "cftc": None},
    {"id": "doge", "name": "Dogecoin", "yahoo": "DOGE-USD", "deribit": "DOGE_USDC-PERPETUAL", "trend": "dogecoin", "cm": "doge", "cftc": None},
    {"id": "ada", "name": "Cardano", "yahoo": "ADA-USD", "deribit": "ADA_USDC-PERPETUAL", "trend": "cardano", "cm": "ada", "cftc": None},
    {"id": "link", "name": "Chainlink", "yahoo": "LINK-USD", "deribit": "LINK_USDC-PERPETUAL", "trend": "chainlink", "cm": "link", "cftc": None},
    {"id": "ltc", "name": "Litecoin", "yahoo": "LTC-USD", "deribit": "LTC_USDC-PERPETUAL", "trend": "litecoin", "cm": "ltc", "cftc": None},
    {"id": "avax", "name": "Avalanche", "yahoo": "AVAX-USD", "deribit": "AVAX_USDC-PERPETUAL", "trend": "avax", "cm": None, "cftc": None},
]
for _a in ASSETS:
    _a.update(gruppe="krypto", tage=365)
# Rohstoffe: Yahoo-Endlos-Future (vorderster Kontrakt, Rollspruenge moeglich), Google-Suchwort, CFTC Disaggregated.
# Zink (ZNC=F) ist bei Yahoo an ~73 % der Tage unveraendert und Holz (LBR=F) gibt es erst ab 08/2022: auf Wunsch des
# Nutzers trotzdem aufgenommen, mit festem Hinweis; Holz mit kuerzerer Mindesthistorie (kein In-Sample-Zeitraum).
_R = [("gold", "Gold", "GC=F", "gold price", "088691", "Edelmetalle", "USD je Feinunze"),
      ("silber", "Silber", "SI=F", "silver price", "084691", "Edelmetalle", "USD je Feinunze"),
      ("platin", "Platin", "PL=F", "platinum price", "076651", "Edelmetalle", "USD je Feinunze"),
      ("palladium", "Palladium", "PA=F", "palladium price", "075651", "Edelmetalle", "USD je Feinunze"),
      ("kupfer", "Kupfer", "HG=F", "copper price", "085692", "Industriemetalle", "USD je Pfund"),
      ("aluminium", "Aluminium", "ALI=F", "aluminum price", None, "Industriemetalle", "USD je Tonne"),
      ("stahl", "Stahl (HRC)", "HRC=F", "steel price", "192651", "Industriemetalle", "USD je Short Ton"),
      ("zink", "Zink", "ZNC=F", "zinc price", None, "Industriemetalle", "USD je Tonne"),
      ("wti", "Rohöl WTI", "CL=F", "oil price", "067651", "Energie", "USD je Barrel"),
      ("brent", "Rohöl Brent", "BZ=F", "brent oil", "06765T", "Energie", "USD je Barrel"),
      ("erdgas", "Erdgas", "NG=F", "natural gas price", "023651", "Energie", "USD je MMBtu"),
      ("heizoel", "Heizöl", "HO=F", "heating oil price", "022651", "Energie", "USD je Gallone"),
      ("benzin", "Benzin", "RB=F", "gas prices", "111659", "Energie", "USD je Gallone"),
      ("weizen", "Weizen", "ZW=F", "wheat price", "001602", "Agrar", "US-Cent je Bushel"),
      ("mais", "Mais", "ZC=F", "corn price", "002602", "Agrar", "US-Cent je Bushel"),
      ("soja", "Sojabohnen", "ZS=F", "soybean price", "005602", "Agrar", "US-Cent je Bushel"),
      ("kaffee", "Kaffee", "KC=F", "coffee price", "083731", "Agrar", "US-Cent je Pfund"),
      ("kakao", "Kakao", "CC=F", "cocoa price", "073732", "Agrar", "USD je Tonne"),
      ("zucker", "Zucker", "SB=F", "sugar price", "080732", "Agrar", "US-Cent je Pfund"),
      ("baumwolle", "Baumwolle", "CT=F", "cotton price", "033661", "Agrar", "US-Cent je Pfund"),
      ("rind", "Lebendrind", "LE=F", "cattle prices", "057642", "Agrar", "US-Cent je Pfund"),
      ("osaft", "Orangensaft", "OJ=F", "orange juice price", "040701", "Agrar", "US-Cent je Pfund"),
      ("holz", "Holz (Lumber)", "LBR=F", "lumber prices", "058644", "Holz", "USD je 1.000 Board Feet")]
ROHSTOFFE = [{"id": i, "name": n, "yahoo": y, "deribit": None, "trend": t, "cm": None, "cftc": c, "sub": g, "einheit": e,
              "gruppe": "rohstoffe", "tage": 252} for i, n, y, t, c, g, e in _R]
_FEST = {"zink": ("Achtung: Der Yahoo-Kurs für Zink (COMEX ZNC=F) ist an den meisten Tagen unverändert und hat fast "
                  "keinen Umsatz. Kurs und Konsens sind deshalb kaum belastbar – nur zur Information."),
         "holz": ("Kurse erst ab August 2022 (neuer CME-Kontrakt LBR); Backtest nur ab 2022, kein In-Sample-Zeitraum "
                  "2016–2021. Die Indikatoren brauchen Vorlauf und sind erst danach gültig.")}
for _a in ROHSTOFFE:
    _a["mindest"] = 500 if _a["id"] == "holz" else 1500
    if _a["id"] in _FEST:
        _a["fest"] = _FEST[_a["id"]]
ALLE = ASSETS + ROHSTOFFE
GT_TAGE = {"woche": 6, "monat": 27}   # Google Trends hoechstens so oft neu laden (SerpApi-Kontingent)


# ---------------------------------------------------------------- Daten
def _json(url: str) -> dict | list:
    return json.loads(ds._download(url, headers={"User-Agent": "makro-ml-cockpit"}))


def lade_kurs(sym: str, mindest: int = 1500) -> pd.DataFrame:
    import yfinance as yf
    px = yf.download(sym, start="2014-09-01", progress=False, auto_adjust=False)
    px.columns = [c[0] if isinstance(c, tuple) else c for c in px.columns]
    px = px[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    if len(px) < mindest:
        raise ValueError(f"{sym}: nur {len(px)} Kurstage")
    return px


def lade_fng() -> pd.DataFrame:
    fg = _json("https://api.alternative.me/fng/?limit=0&format=json")["data"]
    df = pd.DataFrame([{"date": pd.to_datetime(int(x["timestamp"]), unit="s").normalize(), "fng": int(x["value"])} for x in fg])
    if len(df) < 2000:
        raise ValueError(f"nur {len(df)} Tage Fear & Greed")
    return df.drop_duplicates("date").sort_values("date").set_index("date")


def lade_funding(inst: str, alt: pd.Series | None) -> pd.Series:
    """Deribit-Perpetual, stuendlicher 8h-Satz -> Tagesmittel. Laedt nur ab dem letzten gespeicherten Tag nach."""
    t0 = pd.Timestamp("2019-05-01") if alt is None or alt.empty else alt.index[-1] - pd.Timedelta(days=2)
    end = pd.Timestamp.now("UTC").tz_localize(None)
    rows = []
    while t0 < end:
        t1 = min(t0 + pd.Timedelta(days=30), end)
        q = urllib.parse.urlencode({"instrument_name": inst, "start_timestamp": int(t0.timestamp() * 1000),
                                    "end_timestamp": int(t1.timestamp() * 1000)})
        rows += [{"ts": x["timestamp"], "f8": x["interest_8h"]}
                 for x in _json("https://www.deribit.com/api/v2/public/get_funding_rate_history?" + q)["result"]]
        t0 = t1
        time.sleep(0.15)
    if not rows:
        raise ValueError(f"{inst}: keine Funding-Daten")
    f = pd.DataFrame(rows).drop_duplicates("ts")
    f["date"] = pd.to_datetime(f["ts"], unit="ms").dt.normalize()
    neu = f.groupby("date")["f8"].mean()
    if alt is not None and not alt.empty:
        neu = pd.concat([alt[alt.index < neu.index.min()], neu])
    return neu.sort_index()


def lade_trend(wort: str, date: str) -> pd.DataFrame:
    key = os.environ.get("SERPAPI_KEY")
    if not key:
        raise ValueError("SERPAPI_KEY nicht gesetzt")
    q = urllib.parse.urlencode({"engine": "google_trends", "data_type": "TIMESERIES", "date": date, "q": wort, "api_key": key})
    tl = _json("https://serpapi.com/search.json?" + q)["interest_over_time"]["timeline_data"]
    df = pd.DataFrame([{"date": pd.to_datetime(int(t["timestamp"]), unit="s").normalize(), "gt": t["values"][0].get("extracted_value"),
                        "partial": int(bool(t.get("partial_data")))} for t in tl])
    if len(df) < 200:
        raise ValueError(f"Google Trends {wort} {date}: nur {len(df)} Werte")
    return df.set_index("date")


def _alter_tage(p: Path) -> float:
    return (time.time() - p.stat().st_mtime) / 86400 if p.exists() else 1e9


def _datum(p: Path) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(p.stat().st_mtime))


def daten(a: dict, refresh: bool, fng_status: tuple) -> tuple[dict, list[str], dict]:
    """Laedt alle Quellen einer Krypto; bei Ausfall gilt der gespeicherte Stand (stale)."""
    d = CACHE / a["id"]
    d.mkdir(parents=True, exist_ok=True)
    stale, stand = list(fng_status[0]), {"fng": fng_status[1]}

    def lade(nm, fn, pflicht=True):
        p = d / f"{nm}.csv"
        if refresh:
            try:
                fn().to_csv(p)
                stand[nm] = "heute"
                return
            except Exception as e:  # Quelle nicht erreichbar -> letzter Stand
                stale.append(f"{nm}: {type(e).__name__} {str(e)[:80]}")
        if p.exists():
            stand[nm] = _datum(p)
        elif pflicht:
            raise RuntimeError(f"{a['id']} {nm}: weder heute geladen noch gespeichert")

    lade("kurs", lambda: lade_kurs(a["yahoo"], a.get("mindest", 1500)))
    if a["deribit"]:
        fp = d / "funding.csv"
        fa = pd.read_csv(fp, index_col=0, parse_dates=True)["f8"] if fp.exists() else None
        lade("funding", lambda: lade_funding(a["deribit"], fa).to_frame("f8"), pflicht=False)
    for nm, date in (("gt_woche", "today 5-y"), ("gt_monat", "all")):
        p = d / f"{nm}.csv"
        if refresh and _alter_tage(p) >= GT_TAGE[nm.split("_")[1]]:
            lade(nm, lambda date=date: lade_trend(a["trend"], date), pflicht=False)
        elif p.exists():
            stand[nm] = _datum(p)
    if refresh and a["cftc"]:
        lade("cftc", lambda: (lade_cftc if a["gruppe"] == "krypto" else lade_cftc_dis)(a["cftc"]), pflicht=False)
    if refresh and a["cm"]:
        lade("onchain", lambda: lade_onchain(a["cm"]), pflicht=False)
    raw = {}
    for nm in ("kurs", "funding", "gt_woche", "gt_monat", "cftc", "onchain"):
        p = d / f"{nm}.csv"
        if p.exists():
            raw[nm] = pd.read_csv(p, index_col=0, parse_dates=True)
            stand.setdefault(nm, _datum(p))
    return raw, stale, stand


# ---------------------------------------------------------------- Rechnung
def pct(s: pd.Series, win: int = WIN, mp: int = 180) -> pd.Series:
    """Rollendes Perzentil (0-100) des heutigen Werts unter den letzten win Tagen (nur Vergangenheit und heute)."""
    return s.rolling(win, min_periods=mp).rank(pct=True) * 100


def skala(tage: int):
    """Kalendertage -> Handelstage: Krypto handelt 365 Tage im Jahr (Faktor 1, unveraendert), Rohstoffe etwa 252."""
    return lambda n: n if tage == 365 else max(2, round(n * tage / 365))


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def trends_pct(idx: pd.DatetimeIndex, monat: pd.DataFrame, woche: pd.DataFrame, tage: int = 365) -> pd.Series:
    """Google-Suche als Perzentil. Woche erst nach Wochenende, Monat erst nach Monatsende nutzbar. Jede Reihe fuer sich
    als Perzentil (rangbasiert, daher unabhaengig von Googles Normierung auf 100 im Abrufzeitraum); Woche, wo sie
    mindestens 180 Tage Vorlauf hat, sonst Monat."""
    w = woche[woche["partial"] == 0]["gt"].astype(float)
    w.index = w.index + pd.Timedelta(days=7)
    m = monat[monat["partial"] == 0]["gt"].astype(float)
    m.index = m.index + pd.offsets.MonthBegin(1)
    wd = w[~w.index.duplicated()].reindex(idx, method="ffill")
    md = m[~m.index.duplicated()].reindex(idx, method="ffill")
    k = skala(tage)
    pw, pm = pct(wd, k(WIN), k(180)), pct(md, k(WIN), k(180))
    return pw.where(pw.notna(), pm)


def gauss_hmm_fit(x: np.ndarray, n_iter: int = 60):
    """2-Zustands-Gauss-HMM mit diagonaler Kovarianz per EM (Baum-Welch)."""
    T = len(x)
    order = np.argsort(x[:, 0])
    mu = np.array([x[order[: T // 2]].mean(0), x[order[T // 2:]].mean(0)])
    var = np.array([x.var(0) + 1e-6] * 2)
    A = np.array([[0.97, 0.03], [0.03, 0.97]])
    pi = np.array([0.5, 0.5])
    for _ in range(n_iter):
        B = np.exp(-0.5 * (((x[:, None, :] - mu[None]) ** 2) / var[None]).sum(2)) / np.sqrt(var.prod(1))[None] + 1e-300
        al = np.zeros((T, 2)); c = np.zeros(T)
        al[0] = pi * B[0]; c[0] = al[0].sum(); al[0] /= c[0]
        for t in range(1, T):
            al[t] = (al[t - 1] @ A) * B[t]; c[t] = al[t].sum(); al[t] /= c[t]
        be = np.ones((T, 2))
        for t in range(T - 2, -1, -1):
            be[t] = (A @ (B[t + 1] * be[t + 1])) / c[t + 1]
        g = al * be; g /= g.sum(1, keepdims=True)
        xi = np.zeros((2, 2))
        for t in range(T - 1):
            m = al[t][:, None] * A * (B[t + 1] * be[t + 1])[None]; xi += m / m.sum()
        A = xi / xi.sum(1, keepdims=True); pi = g[0]
        mu = (g.T @ x) / g.sum(0)[:, None]
        var = np.array([(g[:, j:j + 1] * (x - mu[j]) ** 2).sum(0) / g[:, j].sum() for j in range(2)]) + 1e-6
    return mu, var, A, pi


def hmm_forward(X, mu, var, A, pi) -> np.ndarray:
    """Vorwaerts-Filter: Zustandswahrscheinlichkeit am Tag t nur aus Beobachtungen bis t."""
    al = np.zeros((len(X), 2)); p = pi.copy()
    for t in range(len(X)):
        b = np.exp(-0.5 * (((X[t] - mu) ** 2) / var).sum(1)) / np.sqrt(var.prod(1)) + 1e-300
        a = (p @ A if t else p) * b; a /= a.sum(); al[t] = a; p = a
    return al


def berechne(px: pd.DataFrame, fg: pd.Series, fu: pd.Series, gt: pd.Series, tage: int = 365) -> pd.DataFrame:
    """Alle sechs Indikatoren, Zahl der bullischen und Regime. Eingaben auf den Tagesindex von px ausgerichtet.
    Fenster in Kalendertagen; bei tage=252 (Rohstoffe, nur Handelstage) auf Handelstage umgerechnet (skala)."""
    k = skala(tage)

    def pct(s):  # noqa: E306
        return globals()["pct"](s, k(WIN), k(180))

    def ema(s, n):  # noqa: E306
        return globals()["ema"](s, k(n))
    warnings.filterwarnings("ignore")
    c, h, lo, v = px["Close"], px["High"], px["Low"], px["Volume"]
    idx = px.index
    fg, fu, gt = fg.reindex(idx), fu.reindex(idx), gt.reindex(idx)
    r = np.log(c).diff()
    # 1) Sentiment / Risikotoleranz: Fear & Greed, Google-Suche, Handelsvolumen (Nachfrage)
    sent = ema(pd.concat([pct(ema(fg, 7)), gt, pct(ema(v, 30) / ema(v, 180))], axis=1).mean(1, skipna=True), 5)
    # 2) Momentum: zur Haelfte Kursmomentum, zur Haelfte Risikotoleranz
    mom_raw = pd.concat([pct(c.pct_change(k(14))), pct(c.pct_change(k(30))), pct(c.pct_change(k(90))), pct(c / ema(c, 50) - 1)], axis=1).mean(1)
    mom = ema(0.5 * mom_raw + 0.5 * sent, 5)
    # 3) Crash-Warnung: Volatilitaet, ihr Anstieg, Spitzen, schwaches Momentum, Funding, Angst
    vol14, vol90 = r.rolling(k(14)).std(), r.rolling(k(90)).std()
    crash = ema(pd.concat([pct(vol14), pct(vol14 / vol90), pct(r.abs().rolling(k(7)).max()), 100 - pct(c.pct_change(k(30))),
                           pct(ema(fu, 7)), 100 - pct(ema(fg, 7))], axis=1).mean(1, skipna=True), 5)
    # 5) ATR Flux: ATR kurz/lang (Kompression/Expansion) mal Richtung
    tr = pd.concat([h - lo, (h - c.shift()).abs(), (lo - c.shift()).abs()], axis=1).max(1)
    flux_raw = ((c - ema(c, 20)) / tr.ewm(span=k(14)).mean()) * (tr.ewm(span=k(7)).mean() / tr.ewm(span=k(50)).mean())
    atrf = ema(pct(flux_raw), 3)
    out = pd.DataFrame({"close": c, "sent": sent, "mom": mom, "crash": crash, "atrf": atrf})
    # 4) HMM auf den drei ersten Grafen + 7-Tage-Rendite; jaehrlich neu geschaetzt nur mit Vergangenheit
    feat = pd.concat([sent, mom, 100 - crash, r.rolling(k(7)).sum() * 100], axis=1).dropna()
    Z = ((feat - feat.expanding(k(180)).mean()) / feat.expanding(k(180)).std()).dropna()
    hmm = pd.Series(np.nan, index=idx)
    years = sorted(set(Z.index.year))
    for y in years[1:]:
        y0 = pd.Timestamp(f"{y}-01-01")
        n_tr = Z.index.searchsorted(y0)
        if n_tr < k(365):
            continue
        mu, var, A, pi = gauss_hmm_fit(Z.values[:n_tr])
        bull = int(np.argmax(mu[:, 3]))                       # Zustand mit hoeherer Rendite im Training
        seg = np.where((Z.index >= y0) & (Z.index < pd.Timestamp(f"{y + 1}-01-01")))[0]
        st = max(0, n_tr - k(60))                                 # Filter laeuft 60 Tage vor dem Jahr ein
        al = hmm_forward(Z.values[st:seg[-1] + 1], mu, var, A, pi)
        hmm.iloc[idx.get_indexer(Z.index[seg])] = al[seg - st, bull] * 100
    out["hmm"] = hmm
    # 6) MS-AR: Markov-Switching-AR(1) mit Regime-Varianz; Wahrscheinlichkeit des ruhigen Regimes, gemittelt mit ATR Flux
    import statsmodels.api as sm
    ms = pd.Series(np.nan, index=idx)
    rr = (r * 100).dropna()
    for y in years[1:]:
        y0 = pd.Timestamp(f"{y}-01-01")
        trn = rr[rr.index < y0]
        if len(trn) < k(500):
            continue
        mod = sm.tsa.MarkovAutoregression(trn.values[-k(1500):], k_regimes=2, order=1, switching_variance=True)
        try:
            p = mod.fit(disp=False, maxiter=200).params
        except Exception:
            continue
        calm = int(np.argmin([p[mod.param_names.index(f"sigma2[{j}]")] for j in range(2)]))
        sub = rr[(rr.index >= y0 - pd.Timedelta(days=120)) & (rr.index < pd.Timestamp(f"{y + 1}-01-01"))]
        f = sm.tsa.MarkovAutoregression(sub.values, k_regimes=2, order=1, switching_variance=True).filter(p)
        fp = pd.Series(f.filtered_marginal_probabilities[:, calm], index=sub.index[1:])
        fp = fp[fp.index >= y0]
        ms.loc[fp.index] = fp.values * 100
    out["msar"] = ema(0.5 * ms + 0.5 * atrf, 3)
    bull = pd.concat([out[k] > 50 for k in ("sent", "mom", "hmm", "atrf", "msar")] + [out["crash"] < 50], axis=1)
    valid = out[list(IND)].notna().all(1)
    out["n_bull"] = bull.sum(1).where(valid)
    out["regime"] = np.where(~valid, None, np.select([out["n_bull"] >= 4, out["n_bull"] <= 2], ["gruen", "rot"], "gelb"))
    return out


def _kz(x: pd.Series, tage: int = 365) -> dict | None:
    if len(x) < 250:
        return None
    eq = (1 + x).cumprod()
    return {"cagr": round(float(eq.iloc[-1] ** (tage / len(x)) - 1) * 100, 1),
            "sharpe": round(float(x.mean() / x.std() * np.sqrt(tage)), 2),
            "dd": round(float((eq / eq.cummax() - 1).min()) * 100, 1)}


def backtest(o: pd.DataFrame, shifts: int = 1000, tage: int = 365) -> dict:
    """Nur long, wenn bullisch; Signal am Schluss t, Position ab t+1, Kosten je Wechsel. Zufallstest per zirkulaerer
    Verschiebung des Konsens-Signals (erhaelt Laenge und Dauer der Phasen). Zeitraeume unter 250 Tagen: None."""
    r = o["close"].pct_change()
    rows, perioden = [], (("is", "2016", "2021"), ("oos", "2022", "2100"))
    for k in list(IND) + ["konsens"]:
        b = o["regime"].eq("gruen") if k == "konsens" else (o[k] < 50 if k == "crash" else o[k] > 50)
        p = b.astype(float).where(o["regime" if k == "konsens" else k].notna()).shift(1)
        s = p * r - p.diff().abs().fillna(0) * KOSTEN_BP / 1e4
        row = {"k": k}
        for nm, a, z in perioden:
            x = s[a:z].dropna()
            row[nm], row[nm + "_bh"] = _kz(x, tage), _kz(r[x.index], tage)
        rows.append(row)
    p = o["regime"].eq("gruen").astype(float).where(o["regime"].notna()).shift(1)
    rng = np.random.default_rng(1)
    pv = {}
    for nm, a, z in perioden:
        pp = p[a:z].dropna(); rr = r[pp.index]
        if len(pp) < 250 or pp.std() == 0:
            pv[nm] = None
            continue
        sh = lambda q: q.mean() / q.std()  # noqa: E731
        s0 = sh(pp * rr)
        sims = [sh(pd.Series(np.roll(pp.values, rng.integers(60, len(pp) - 60)), index=pp.index) * rr) for _ in range(shifts)]
        pv[nm] = round(float(np.mean(np.array(sims) >= s0)), 3)
    return {"rows": rows, "p": pv}


# ---------------------------------------------------------------- Zusatzdaten (nur Anzeige, nicht im Konsens)
def lade_cftc(code: str) -> pd.DataFrame:
    cols = ["open_interest_all", "lev_money_positions_long", "lev_money_positions_short",
            "asset_mgr_positions_long", "asset_mgr_positions_short"]
    q = ("$select=report_date_as_yyyy_mm_dd," + ",".join(cols) + f"&$where=cftc_contract_market_code=%27{code}%27"
         "&$order=report_date_as_yyyy_mm_dd&$limit=50000")
    df = pd.read_csv(io.BytesIO(ds._download("https://publicreporting.cftc.gov/resource/gpe5-46if.csv?" + q)))
    df.columns = ["date", "oi", "lev_l", "lev_s", "am_l", "am_s"]
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df = df.set_index("date").sort_index().apply(pd.to_numeric, errors="coerce").dropna()
    if len(df) < 20:
        raise ValueError(f"CFTC {code}: nur {len(df)} Wochen")
    return df[~df.index.duplicated(keep="last")]


def lade_cftc_dis(code: str) -> pd.DataFrame:
    """CFTC Disaggregated (Futures only) fuer Rohstoffe: Managed Money und Produzenten/Haendler + Swap-Haendler."""
    cols = ["open_interest_all", "m_money_positions_long_all", "m_money_positions_short_all", "prod_merc_positions_long",
            "prod_merc_positions_short", "swap_positions_long_all", "swap__positions_short_all"]
    q = ("$select=report_date_as_yyyy_mm_dd," + ",".join(cols) + f"&$where=cftc_contract_market_code=%27{code}%27"
         "&$order=report_date_as_yyyy_mm_dd&$limit=50000")
    df = pd.read_csv(io.BytesIO(ds._download("https://publicreporting.cftc.gov/resource/72hh-3qpy.csv?" + q)))
    df.columns = ["date", "oi", "mm_l", "mm_s", "pm_l", "pm_s", "sw_l", "sw_s"]
    df["date"] = pd.to_datetime(df["date"]).dt.normalize()
    df = df.set_index("date").sort_index().apply(pd.to_numeric, errors="coerce").dropna()
    if len(df) < 20:
        raise ValueError(f"CFTC {code}: nur {len(df)} Wochen")
    return df[~df.index.duplicated(keep="last")]


def lade_onchain(cm: str) -> pd.DataFrame:
    """Coin Metrics Community-API: MVRV (Marktwert / realisierter Wert) und aktive Adressen, taeglich."""
    url = (f"https://community-api.coinmetrics.io/v4/timeseries/asset-metrics?assets={cm}&metrics=CapMVRVCur,AdrActCnt"
           "&frequency=1d&start_time=2014-01-01&page_size=10000")
    rows = []
    while url:
        j = _json(url)
        rows += j.get("data", [])
        url = j.get("next_page_url")
    df = pd.DataFrame(rows)
    if df.empty:
        raise ValueError(f"Coin Metrics {cm}: keine Daten")
    df["date"] = pd.to_datetime(df["time"]).dt.tz_localize(None).dt.normalize()
    df = df.set_index("date").reindex(columns=["CapMVRVCur", "AdrActCnt"]).apply(pd.to_numeric, errors="coerce")
    if df.dropna(how="all").shape[0] < 500:
        raise ValueError(f"Coin Metrics {cm}: nur {len(df)} Tage")
    return df


def _reihe(rid, name, unit, expl, src, s: pd.Series, nd=2, ab="2016-01-01") -> dict | None:
    s = s.dropna()
    s = s[s.index >= ab]
    if len(s) < 10:
        return None
    last = float(s.iloc[-1])
    return {"id": rid, "name": name, "unit": unit, "expl": expl, "src": src, "t": [x.strftime("%Y-%m-%d") for x in s.index],
            "v": [round(float(x), nd) for x in s.values], "last": round(last, nd), "last_d": str(s.index[-1].date()),
            "pct": round(float((s < last).mean() * 100))}


def zusatz(a: dict, raw: dict) -> list[dict]:
    out = []
    if "gt_woche" in raw:
        w = raw["gt_woche"]
        out.append(_reihe("gt", f"Google-Suche „{a['trend']}“ (weltweit)", "Index 0–100",
                          "Suchinteresse je Woche, 100 = Höchstwert der letzten 5 Jahre. Hoch = viel Aufmerksamkeit, oft nahe Hochs.",
                          "Google Trends über SerpApi", w[w["partial"] == 0]["gt"].astype(float), 0, ab="2000-01-01"))
    if "gt_monat" in raw:
        m = raw["gt_monat"]
        out.append(_reihe("gt_m", f"Google-Suche „{a['trend']}“ seit 2004 (monatlich)", "Index 0–100",
                          "Lange Historie je Monat, 100 = Höchstwert seit 2004 (eigene Skala, nicht mit der Wochenreihe vergleichbar).",
                          "Google Trends über SerpApi", m[m["partial"] == 0]["gt"].astype(float), 0, ab="2000-01-01"))
    if "cftc" in raw and "mm_l" in raw["cftc"]:
        c = raw["cftc"]
        out.append(_reihe("cftc_mm", f"CFTC Spekulanten netto ({a['name']}-Futures)", "% des offenen Interesses",
                          "Managed Money (Hedgefonds, CTAs) long minus short. Hoch = Spekulanten stark long, oft nahe Hochs; tief = stark short.",
                          "CFTC Commitments of Traders, Disaggregated, wöchentlich (Stichtag Dienstag)", 100 * (c["mm_l"] - c["mm_s"]) / c["oi"], 1))
        out.append(_reihe("cftc_pm", f"CFTC Produzenten und Händler netto ({a['name']}-Futures)", "% des offenen Interesses",
                          "Produzenten, Verarbeiter und Swap-Händler long minus short: meist netto short (Absicherung); weniger short = Absicherer erwarten eher steigende Preise.",
                          "CFTC Commitments of Traders, Disaggregated, wöchentlich (Stichtag Dienstag)",
                          100 * (c["pm_l"] + c["sw_l"] - c["pm_s"] - c["sw_s"]) / c["oi"], 1))
    elif "cftc" in raw:
        c = raw["cftc"]
        out.append(_reihe("cftc_lev", f"CFTC Hedgefonds netto (CME-{a['name']}-Futures)", "% des offenen Interesses",
                          "Leveraged Funds long minus short. Hedgefonds sind hier oft netto short (Basis-Handel gegen Spot/ETF).",
                          "CFTC Traders in Financial Futures, wöchentlich (Stichtag Dienstag)", 100 * (c["lev_l"] - c["lev_s"]) / c["oi"], 1))
        out.append(_reihe("cftc_am", f"CFTC Vermögensverwalter netto (CME-{a['name']}-Futures)", "% des offenen Interesses",
                          "Asset Manager long minus short: Positionierung institutioneller Anleger.",
                          "CFTC Traders in Financial Futures, wöchentlich (Stichtag Dienstag)", 100 * (c["am_l"] - c["am_s"]) / c["oi"], 1))
    if "onchain" in raw:
        o = raw["onchain"]
        out.append(_reihe("mvrv", "MVRV (Marktwert ÷ realisierter Wert)", "Verhältnis",
                          "Unter 1: der durchschnittliche Halter liegt im Verlust (historisch oft Bodenbereiche); über 3: starke Gewinne (oft Hochs).",
                          "Coin Metrics Community-API, täglich", o["CapMVRVCur"], 2))
        out.append(_reihe("adr", "Aktive Adressen (7-Tage-Schnitt)", "Tsd.",
                          "Zahl der Adressen mit Transaktionen je Tag: Nutzung des Netzwerks.",
                          "Coin Metrics Community-API, täglich", o["AdrActCnt"].rolling(7).mean() / 1000, 0))
    return [z for z in out if z]


def _ser(s: pd.Series, nd: int = 1) -> list:
    return [None if pd.isna(v) else round(float(v), nd) for v in s.values]


def rechne_asset(a: dict, refresh: bool, fg: pd.Series, fng_status: tuple) -> dict:
    kr = a["gruppe"] == "krypto"
    raw, stale, stand = daten(a, refresh, fng_status if kr else ([], None))
    if not kr:
        stand.pop("fng", None)
        fg = pd.Series(dtype=float)                           # Crypto Fear & Greed gilt nur fuer Kryptos
    px = raw["kurs"]
    heute = pd.Timestamp.now("UTC").tz_localize(None).normalize()
    px = px[px.index < heute]                                 # laufende UTC-Tageskerze verwerfen
    hinweis = [a["fest"]] if a.get("fest") else []
    if not kr:
        neg = px.index[px["Close"] <= 0]
        if len(neg):                                          # z. B. WTI am 20.04.2020: Rendite und Log-Skala nicht definiert
            hinweis.append("Tage mit Schlusskurs ≤ 0 ausgelassen: " + ", ".join(d.strftime("%d.%m.%Y") for d in neg))
            px = px[px["Close"] > 0]
        px = px.copy()
        px["Volume"] = px["Volume"].where(px["Volume"] > 0)
        if px["Volume"].iloc[-500:].notna().mean() < 0.8:     # Umsatz bei Yahoo meist leer -> Volumen nicht nutzen
            px["Volume"] = np.nan
        flach = float((px["Close"].diff() == 0).mean())
        if flach > 0.1:
            hinweis.append(f"Dünn gehandelt: an {flach * 100:.0f} % der Tage unveränderter Schlusskurs; Volatilität eher unterschätzt")
    fu = raw["funding"]["f8"] if "funding" in raw else pd.Series(dtype=float)
    leer = pd.DataFrame({"gt": [], "partial": []}, index=pd.DatetimeIndex([]))
    gt = trends_pct(px.index, raw.get("gt_monat", leer), raw.get("gt_woche", leer), a["tage"])
    o = berechne(px, fg, fu, gt, a["tage"])
    o = o[o.index >= START]
    first = o["regime"].first_valid_index()
    o = o[o.index >= (first - pd.Timedelta(days=365) if first is not None else o.index[0])]
    bt = backtest(o, tage=a["tage"])
    if kr:
        fehlt = [q for q, ok in (("Funding", "funding" in raw), ("Google Trends", "gt_woche" in raw),
                                 ("On-Chain", "onchain" in raw), ("CFTC", "cftc" in raw)) if not ok]
    else:
        fehlt = [q for q, ok in (("Google Trends", "gt_woche" in raw), ("CFTC", "cftc" in raw),
                                 ("Handelsvolumen", px["Volume"].notna().any())) if not ok]
    d = {"id": a["id"], "name": a["name"], "trend": a["trend"], "gruppe": a["gruppe"], "sub": a.get("sub"), "yahoo": a["yahoo"], "tage": a["tage"],
         "einheit": a.get("einheit", "USD"), "hinweis": hinweis, "stand": str(o.index[-1].date()), "erzeugt": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
         "t": [x.strftime("%Y-%m-%d") for x in o.index], "close": _ser(o["close"], 6 if o["close"].iloc[-1] < 1 else 2 if o["close"].iloc[-1] < 100 else 0),
         **{k: _ser(o[k]) for k in IND}, "n": _ser(o["n_bull"], 0),
         "heute": {"fng": int(fg.dropna().iloc[-1]) if fg.notna().any() else None,
                   "fng_d": str(fg.dropna().index[-1].date()) if fg.notna().any() else None,
                   "funding8h_pct": round(float(fu.dropna().iloc[-1]) * 100, 4) if fu.notna().any() else None,
                   "funding_d": str(fu.dropna().index[-1].date()) if fu.notna().any() else None},
         "quellen_stand": stand, "stale": stale, "fehlt": fehlt, "bt": bt["rows"], "p": bt["p"], "zusatz": zusatz(a, raw)}
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / f"{a['id']}.json.tmp"
    tmp.write_text(json.dumps(d, separators=(",", ":"), ensure_ascii=False))
    tmp.replace(OUT / f"{a['id']}.json")
    return d


def main(refresh: bool = True, nur: str | None = None) -> int:
    CACHE.mkdir(parents=True, exist_ok=True)
    fp = CACHE / "fng.csv"
    fst = ([], "heute")
    if refresh:
        try:
            lade_fng().to_csv(fp)
        except Exception as e:
            fst = ([f"fng: {type(e).__name__} {str(e)[:80]}"], None)
    if not fp.exists():
        print("Crypto Fear & Greed weder heute geladen noch gespeichert")
        return 1
    if fst[1] is None or not refresh:
        fst = (fst[0], _datum(fp))
    fg = pd.read_csv(fp, index_col=0, parse_dates=True)["fng"]
    idx, fehler = [], []
    for a in ALLE:
        if nur and a["gruppe"] != nur:                           # Teil-Lauf: uebrige Eintraege aus dem alten Index
            old = OUT / f"{a['id']}.json"
            if old.exists():
                o = json.loads(old.read_text())
                idx.append({"id": a["id"], "name": a["name"], "gruppe": a["gruppe"], "sub": a.get("sub"), "yahoo": a["yahoo"], "stand": o["stand"], "n": o["n"][-1]})
            continue
        t0 = time.time()
        try:
            d = rechne_asset(a, refresh, fg, fst)
        except Exception as e:
            fehler.append(f"{a['id']}: {type(e).__name__} {str(e)[:100]}")
            print(f"{a['name']}: FEHLER {type(e).__name__} {str(e)[:100]}")
            if (OUT / f"{a['id']}.json").exists():   # alter Stand bleibt in der Liste
                old = json.loads((OUT / f"{a['id']}.json").read_text())
                idx.append({"id": a["id"], "name": a["name"], "gruppe": a["gruppe"], "sub": a.get("sub"), "yahoo": a["yahoo"], "stand": old["stand"],
                            "n": old["n"][-1], "alt": True})
            continue
        n = None if d["n"][-1] is None else int(d["n"][-1])
        idx.append({"id": a["id"], "name": a["name"], "gruppe": a["gruppe"], "sub": a.get("sub"), "yahoo": a["yahoo"], "stand": d["stand"], "n": n})
        reg = "gruen" if n is not None and n >= 4 else "rot" if n is not None and n <= 2 else "gelb"
        print(f"{a['name']:9} {d['stand']}: {d['close'][-1]:,} $ · {n} von 6 bullisch · {reg} · p {d['p']} · "
              f"fehlt {', '.join(d['fehlt']) or '–'}{' · alter Stand: ' + '; '.join(d['stale']) if d['stale'] else ''} · {time.time() - t0:.0f} s")
        if a["id"] == "btc":                                   # eigene Seite krypto.html liest bitcoin.json
            (OUT / "bitcoin.json").write_text((OUT / "btc.json").read_text())
    (OUT / "index.json").write_text(json.dumps({"erzeugt": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "assets": idx,
                                                "fehler": fehler}, ensure_ascii=False))
    return 1 if not any(not x.get("alt") for x in idx) else 0


if __name__ == "__main__":
    sys.exit(main(refresh="--cache" not in sys.argv, nur=next((x.split("=")[1] for x in sys.argv if x.startswith("--nur=")), None)))
