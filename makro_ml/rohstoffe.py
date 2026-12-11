"""Reiter "Rohstoffe": Gold und Silber – Einordnung, wo die Indikatoren heute im historischen Vergleich stehen.

Nur Anzeige, kein Signal und kein Modell: Im Backtest 2006–2026 hat keiner der Indikatoren die Gold- oder Silberrendite
der folgenden 3, 6 oder 12 Monate nach Mehrfachtest-Korrektur (Benjamini-Yekutieli, q = 0,10) vorhergesagt.

Quellen (alle frei, ohne Schluessel):
  * Preise, Dollar-Index, Minen-ETFs, Volatilitaet: Yahoo Finance (taeglich)
  * Realzins, Inflationserwartung, Renditen, Leitzins, Geldmenge, Notenbank-Bilanz, breiter Dollar: FRED
  * Positionierung: CFTC Commitments of Traders, "Disaggregated" (Futures only), woechentlich ab 06/2006
  * ETF-Bestaende GLD und SLV: Quartals- und Jahresberichte der beiden Trusts bei der SEC (XBRL), daraus Tonnen

Ausgabe: output/rohstoffe.json im selben Grafik-Format wie makro.json (charts -> series -> {d, v}), Datum taeglich
("YYYY-MM-DD"). Taegliche Reihen werden auf den letzten Handelstag je Woche verdichtet (mit seinem echten Datum).
"""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

import data_sources as ds

OUT = Path(__file__).parent / "output"
OZ_PER_T = 32150.7466          # Feinunzen je Tonne
CFTC = {"GOLD": "088691", "SILVER": "084691"}   # COMEX Gold, COMEX Silber
SEC_CIK = {"GOLD": 1222333, "SILVER": 1330568}  # SPDR Gold Trust (GLD), iShares Silver Trust (SLV)
STALE: list[str] = []          # Reihen, fuer die heute der gespeicherte Stand genutzt wurde
ATH: dict = {}                 # Allzeithoch und aktueller Preis je Metall (Beschriftung Drawdown-Chart)

ITEMS = [  # Reihen-Kennung, Beschriftung, Farbe
    ("GOLD", "Gold", "#e5c100"), ("SILVER", "Silber", "#9aa4b1"),
    ("REAL", "Realzins 10 J (TIPS)", "#e5c100"), ("BEI", "Inflationserwartung 10 J", "#d9534f"),
    ("NOM", "Nominalzins 10 J", "#5b8def"),
    ("DXY", "Dollar-Index DXY", "#5b8def"), ("BROAD", "Breiter Dollar (Fed)", "#8a8f98"),
    ("ZE", "2-J-Zins minus Leitzins", "#5b8def"),
    ("M2", "Geldmenge M2", "#3fb68b"), ("FED", "Bilanz der US-Notenbank", "#5b8def"),
    ("GSR", "Gold-Silber-Ratio", "#e5c100"), ("CUAU", "Kupfer/Gold", "#c87533"),
]
METAL = ["GOLD", "SILVER"]

CHARTS = {
    "preis": dict(title="Preis Gold und Silber", unit="USD je Feinunze", suffix=" $", metal=True, idx=True, mode="idx",
                  explain="Preis des nächstfälligen Terminkontrakts an der COMEX (entspricht fast dem Kassapreis). "
                          "„Index“ setzt beide Metalle am Beginn des gewählten Zeitraums auf 100, damit man sie "
                          "vergleichen kann; „Wert“ zeigt den Preis in Dollar.",
                  source="Yahoo Finance (GC=F, SI=F), letzter Handelstag je Woche"),
    "gsr": dict(title="Gold-Silber-Ratio", unit="Unzen Silber je Unze Gold", suffix="",
                explain="Wie viele Unzen Silber man für eine Unze Gold bekommt. Sehr hohe Werte (über 80–90) gelten als "
                        "Zeichen, dass Silber im Vergleich zu Gold billig ist; im Backtest 2006–2026 stieg Silber nach "
                        "sehr hohen Werten im Schnitt stärker – statistisch aber nicht abgesichert.",
                source="Berechnet aus Yahoo Finance (GC=F ÷ SI=F)"),
    "realzins": dict(title="Realzins, Inflationserwartung, Nominalzins (USA, 10 J)", unit="% p. a.", suffix=" %",
                     explain="Realzins = Rendite inflationsgeschützter US-Staatsanleihen (TIPS), grob Nominalzins minus "
                             "Inflationserwartung. Gold bringt keine Zinsen: steigt der Realzins, wird das Halten von "
                             "Gold teurer (Opportunitätskosten), fällt er, wird Gold attraktiver. In den letzten 20 "
                             "Jahren war der Zusammenhang aber nicht stabil (z. B. 2022–2025: Realzins hoch, Gold stark).",
                     source="FRED (DFII10, T10YIE, DGS10), täglich, letzter Wert je Woche"),
    "dollar": dict(title="US-Dollar", unit="Index", suffix="",
                   explain="Gold und Silber werden in Dollar gehandelt. Ein starker Dollar macht sie für Käufer "
                           "außerhalb der USA teurer und drückt meist die Preise; dreht der Dollar nach langer "
                           "Stärke nach unten, hilft das den Metallen. DXY = gegen 6 Währungen (vor allem Euro), "
                           "breiter Dollar = gegen 26 Handelspartner.",
                   source="Yahoo Finance (DX-Y.NYB), FRED (DTWEXBGS)"),
    "zinserwartung": dict(title="Erwartete Zinsrichtung: 2-J-Zins minus Leitzins", unit="Prozentpunkte", suffix=" Pp",
                          explain="Liegt der 2-jährige US-Zins unter dem Leitzins, erwartet der Markt Zinssenkungen "
                                  "der Fed (Lockerung) – das stützt Gold oft schon Monate im Voraus. Liegt er darüber, "
                                  "werden Zinserhöhungen erwartet.",
                          source="FRED (DGS2 minus DFF), täglich, letzter Wert je Woche"),
    "liquiditaet": dict(title="Liquidität: Geldmenge M2 und Bilanz der US-Notenbank", unit="Veränderung ggü. Vorjahr",
                        suffix=" %",
                        explain="Wächst die Geldmenge oder kauft die Notenbank Anleihen (Bilanz steigt, „QE“), ist mehr "
                                "Geld im System – ein Argument für Gold. Schrumpft die Bilanz („QT“), fehlt dieser "
                                "Rückenwind.",
                        source="FRED (M2SL monatlich, WALCL wöchentlich)"),
    "cot_mm": dict(title="Hedgefonds (Managed Money): Netto-Position", unit="% der offenen Kontrakte", suffix=" %",
                   metal=True,
                   explain="Long minus Short der Hedgefonds und Spekulanten in % aller offenen Terminkontrakte. "
                           "Contrarian-Sicht: Sind die Hedgefonds kaum noch long oder sogar netto short, ist wenig "
                           "Verkaufsdruck übrig (mögliche Bodenbildung); sehr hohe Werte = Markt ist „voll“.",
                   source="CFTC Commitments of Traders, Disaggregated Futures only (Stichtag Dienstag, "
                          "veröffentlicht Freitag)"),
    "cot_short": dict(title="Hedgefonds (Managed Money): Short-Positionen", unit="% der offenen Kontrakte", suffix=" %",
                      metal=True,
                      explain="Nur die Wetten auf fallende Kurse. Sehr hohe Werte zeigen eine Kapitulation an; "
                              "werden diese Shorts zurückgekauft, kann das Kurse schnell treiben („Short-Squeeze“).",
                      source="CFTC Commitments of Traders, Disaggregated Futures only"),
    "cot_comm": dict(title="Produzenten, Händler und Banken: Netto-Position", unit="% der offenen Kontrakte",
                     suffix=" %", metal=True,
                     explain="Minen, Verarbeiter und Bullion-Banken (Swap-Händler) sichern sich ab und sind fast "
                             "immer netto short. Wird ihre Short-Position deutlich kleiner (Wert steigt Richtung 0), "
                             "gilt das als Zeichen für einen Preisboden aus Sicht der Profis.",
                     source="CFTC Commitments of Traders, Disaggregated (Producer/Merchant + Swap Dealer)"),
    "etf_t": dict(title="ETF-Bestände: GLD (Gold) und SLV (Silber)", unit="Tonnen Metall im Fonds", suffix=" t",
                  metal=True, idx=True, mode="idx",
                  explain="Wie viel physisches Metall die beiden größten ETFs halten. Steigt der Bestand, fließt "
                          "Anlegergeld zu, fällt er, ziehen Anleger Geld ab. Contrarian-Sicht: lange Abflüsse bei "
                          "schlechter Stimmung können einen Boden begleiten. Nur Quartalsstände aus den Berichten der "
                          "Fonds an die SEC (etwa 1–2 Monate verzögert); tägliche Bestände sind hier nicht abrufbar.",
                  source="SEC-Berichte (10-Q/10-K, XBRL) des SPDR Gold Trust und des iShares Silver Trust: "
                         "Marktwert des Metalls ÷ Preis am Stichtag"),
    "etf_yoy": dict(title="ETF-Zu- und -Abflüsse (Bestand ggü. Vorjahr)", unit="Veränderung in %", suffix=" %",
                    metal=True,
                    explain="Veränderung des Metallbestands von GLD bzw. SLV gegenüber dem gleichen Quartal des "
                            "Vorjahres. Negativ = Anleger haben netto Metall abgezogen.",
                    source="Wie oben (SEC-Quartalsberichte)"),
    "minen": dict(title="Minenaktien im Verhältnis zum Metall", unit="Index (Beginn Zeitraum = 100)", suffix="",
                  metal=True, idx=True, mode="idx",
                  explain="Goldminen-ETF (GDX) ÷ Gold-ETF (GLD) und Silberminen-ETF (SIL) ÷ Silber-ETF (SLV). Ersatz "
                          "für die Förderkosten (AISC), die nicht frei verfügbar sind: Laufen die Minen deutlich "
                          "schlechter als das Metall, sind die Margen unter Druck (Kosten nahe am Preis); laufen sie "
                          "besser, verdienen die Minen gut. Index: 100 = Verhältnis am Anfang des gewählten Zeitraums; 50 heißt, die "
                          "Minen haben seitdem halb so gut abgeschnitten wie das Metall. Mit „Wert“ siehst du das "
                          "Verhältnis selbst.",
                  source="Yahoo Finance (GDX, GLD, SIL, SLV)"),
    "abstand200": dict(title="Abstand zum 200-Tage-Durchschnitt", unit="% über/unter dem Durchschnitt", suffix=" %",
                       metal=True,
                       explain="Wie weit der Preis über oder unter seinem Durchschnitt der letzten 200 Handelstage "
                               "liegt. Stark negativ = ausgebombt (mögliche Übertreibung nach unten), stark positiv = "
                               "überhitzt.",
                       source="Berechnet aus Yahoo Finance (GC=F, SI=F), täglich"),
    "drawdown": dict(title="Abstand zum bisherigen Höchststand", unit="% unter dem Hoch", suffix=" %", metal=True,
                     explain="Wie weit der Preis unter seinem bisher höchsten Wert (seit 2000) liegt. 0 % = neues "
                             "Allzeithoch; mehr als 0 geht nicht: Steigt der Preis über das alte Hoch, ist er selbst das neue Hoch. "
                             "Deshalb laufen die Linien bei neuen Rekorden flach an der 0-Linie entlang. −30 % heißt: "
                             "30 % unter dem Hoch. An der 0-Linie stehen Preis und Tag des Allzeithochs.",
                     source="Berechnet aus Yahoo Finance (GC=F, SI=F), Schlusskurse ab 2000"),
    "vola": dict(title="Erwartete Schwankung (Volatilitätsindex)", unit="% p. a.", suffix=" %", metal=True,
                 explain="Aus Optionspreisen abgeleitete erwartete Schwankung für die nächsten 30 Tage (Gold: GVZ, "
                         "Silber: VXSLV). Sprünge nach oben zeigen Angst bzw. Zwangsverkäufe, wie sie oft an "
                         "Tiefpunkten auftreten.",
                 source="Cboe über Yahoo Finance (^GVZ ab 2008, ^VXSLV ab 2022)"),
    "kupfer_gold": dict(title="Kupfer/Gold-Verhältnis", unit="Kupfer (USD/Pfund) ÷ Gold (USD/Unze) × 1000", suffix="",
                        explain="Kupfer steht für Konjunktur, Gold für Sicherheit. Steigt das Verhältnis, setzt der Markt "
                                "auf Wachstum; fällt es, sucht er Sicherheit. Läuft oft parallel zu den Anleihezinsen.",
                        source="Berechnet aus Yahoo Finance (HG=F ÷ GC=F)"),
}
ORDER = list(CHARTS)


# ------------------------------------------------------------------ Hilfsfunktionen (getestet in tests/)
def weekly_last(s: pd.Series) -> pd.Series:
    """Letzter Wert je Kalenderwoche (Mo–So) mit seinem ECHTEN Datum (keine Zukunftsdaten wie bei resample)."""
    s = s.dropna().sort_index()
    if s.empty:
        return s
    wk = s.index.to_period("W-SUN")
    return s.groupby(wk).tail(1)


def pct_rank(s: pd.Series) -> float | None:
    """Anteil aller bisherigen Werte (in %), die kleiner oder gleich dem neuesten sind."""
    s = s.dropna()
    if len(s) < 2:
        return None
    return float((s <= s.iloc[-1]).mean() * 100)


def pack(s: pd.Series, nd: int = 4) -> dict:
    s = s.dropna()
    return {"d": [d.strftime("%Y-%m-%d") for d in s.index], "v": [round(float(v), nd) for v in s.values]}


def now_info(s: pd.Series) -> dict:
    s = s.dropna()
    return {"v": float(s.iloc[-1]), "d": s.index[-1].strftime("%Y-%m-%d"), "rank": pct_rank(s),
            "seit": s.index[0].strftime("%Y-%m-%d"), "min": float(s.min()), "max": float(s.max())}


def cot_measures(df: pd.DataFrame) -> pd.DataFrame:
    """CFTC Disaggregated: Netto Managed Money, Short Managed Money, Netto Produzenten+Swap-Haendler, je in % OI."""
    oi = df["oi"]
    return pd.DataFrame({"mm_net": 100 * (df["mm_l"] - df["mm_s"]) / oi,
                         "mm_short": 100 * df["mm_s"] / oi,
                         "comm_net": 100 * (df["pm_l"] + df["sw_l"] - df["pm_s"] - df["sw_s"]) / oi})


def dist_ma(px: pd.Series, n: int = 200) -> pd.Series:
    return (px / px.rolling(n, min_periods=n).mean() - 1) * 100


def drawdown(px: pd.Series) -> pd.Series:
    return (px / px.cummax() - 1) * 100


# ------------------------------------------------------------------ Abruf (mit Rueckgriff auf den gespeicherten Stand)
def _yahoo(ticker: str) -> pd.Series:
    """Taegliche Schlusskurse; faellt Yahoo aus, wird der gespeicherte Stand genutzt und vermerkt."""
    path = ds.CACHE / f"rs_yahoo_{ticker.replace('^', '').replace('=', '_')}.csv"
    try:
        import yfinance as yf
        d = yf.download(ticker, period="max", interval="1d", auto_adjust=True, progress=False, threads=False,
                        timeout=60)
        c = d["Close"]
        c = (c.iloc[:, 0] if isinstance(c, pd.DataFrame) else c).dropna()
        if len(c) < 50:
            raise ValueError(f"zu wenige Kurse für {ticker}")
        c.index = pd.DatetimeIndex(c.index).tz_localize(None) if getattr(c.index, "tz", None) else pd.DatetimeIndex(c.index)
        c.to_frame("v").to_csv(path)
        return c.rename(ticker)
    except Exception as e:
        if path.exists():
            ds.note_fallback(path, e)
            STALE.append(ticker)
            s = pd.read_csv(path, index_col=0, parse_dates=True)["v"]
            return s.rename(ticker)
        raise


def cftc_disagg(code: str, refresh: bool) -> pd.DataFrame:
    cols = ["open_interest_all", "m_money_positions_long_all", "m_money_positions_short_all",
            "prod_merc_positions_long", "prod_merc_positions_short", "swap_positions_long_all",
            "swap__positions_short_all"]
    url = ("https://publicreporting.cftc.gov/resource/72hh-3qpy.csv?"
           "$select=report_date_as_yyyy_mm_dd," + ",".join(cols) +
           f"&$where=cftc_contract_market_code=%27{code}%27"
           "&$order=report_date_as_yyyy_mm_dd&$limit=50000")
    raw = ds._cached(f"cftc_dis_{code}.csv", url, refresh)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = ["date", "oi", "mm_l", "mm_s", "pm_l", "pm_s", "sw_l", "sw_s"]
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index().apply(pd.to_numeric, errors="coerce").dropna()
    return df[~df.index.duplicated(keep="last")]


def sec_facts(cik: int, refresh: bool) -> dict:
    import firmen
    path = ds.CACHE / f"rs_sec_{cik}.json"
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    try:
        raw = firmen._get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", firmen.SEC_UA)
        f = json.loads(raw)
        path.write_text(json.dumps(f), encoding="utf-8")
        return f
    except Exception as e:
        if path.exists():
            ds.note_fallback(path, e)
            return json.loads(path.read_text(encoding="utf-8"))
        raise


def etf_tonnes(facts: dict, px: pd.Series) -> pd.Series:
    """Metallbestand (Tonnen) je Stichtag: Marktwert des Metalls ÷ Preis am Stichtag (letzter Kurs davor)."""
    g = facts["facts"].get("us-gaap", {})
    vals = {}
    for tag in ("InvestmentOwnedAtFairValue", "InvestmentInPhysicalCommoditiesFairValueDisclosure",
                "FairValueNetAssetLiability", "AssetsNet"):
        for u in g.get(tag, {}).get("units", {}).get("USD", []):
            if u.get("form", "").startswith(("10-Q", "10-K")) and "end" in u and "start" not in u:
                d = pd.Timestamp(u["end"])
                vals.setdefault(d, u["val"])   # erste (genaueste) Kennzahl je Stichtag gewinnt
        if len(vals) > 20:
            break
    if not vals:
        return pd.Series(dtype=float)
    s = pd.Series(vals).sort_index()
    p = px.dropna().sort_index()
    pr = p.reindex(s.index, method="ffill")
    t = (s / pr / OZ_PER_T).dropna()
    return t[t > 0]


# ------------------------------------------------------------------ Aufbau
def load(refresh: bool) -> tuple[dict, list]:
    data: dict[str, dict[str, pd.Series]] = {k: {} for k in ORDER}
    missing: list[str] = []

    def put(k, sid, fn):
        try:
            s = fn()
            s = s.replace([np.inf, -np.inf], np.nan).dropna()
            if s.empty:
                raise ValueError("keine Daten")
            data[k][sid] = s
        except Exception as e:
            missing.append(f"{k}:{sid} ({type(e).__name__})")
            print(f"  ! Rohstoffe {k}/{sid}: {e}", file=sys.stderr)

    px = {}
    for sid, t in (("GOLD", "GC=F"), ("SILVER", "SI=F")):
        try:
            px[sid] = _yahoo(t)
        except Exception as e:
            missing.append(f"preis:{sid} ({type(e).__name__})")
    for sid, p in px.items():
        put("preis", sid, lambda p=p: weekly_last(p))
        put("abstand200", sid, lambda p=p: weekly_last(dist_ma(p)))
        put("drawdown", sid, lambda p=p: weekly_last(drawdown(p)))
        try:
            ATH[sid] = ath_info(p)
        except Exception:
            pass
    if len(px) == 2:
        put("gsr", "GSR", lambda: weekly_last((px["GOLD"] / px["SILVER"]).dropna()))
        put("kupfer_gold", "CUAU", lambda: weekly_last((_yahoo("HG=F") / px["GOLD"] * 1000).dropna()))
    put("realzins", "REAL", lambda: weekly_last(ds.fred("DFII10", refresh)))
    put("realzins", "BEI", lambda: weekly_last(ds.fred("T10YIE", refresh)))
    put("realzins", "NOM", lambda: weekly_last(ds.fred("DGS10", refresh)))
    put("dollar", "DXY", lambda: weekly_last(_yahoo("DX-Y.NYB")))
    put("dollar", "BROAD", lambda: weekly_last(ds.fred("DTWEXBGS", refresh)))

    def ze():
        d2, ff = ds.fred("DGS2", refresh), ds.fred("DFF", refresh)
        df = pd.concat([d2, ff], axis=1).dropna()
        return weekly_last(df.iloc[:, 0] - df.iloc[:, 1])
    put("zinserwartung", "ZE", ze)
    put("liquiditaet", "M2", lambda: ds.fred("M2SL", refresh).pct_change(12, fill_method=None).mul(100))
    put("liquiditaet", "FED", lambda: ds.fred("WALCL", refresh).pct_change(52, fill_method=None).mul(100))
    for sid, code in CFTC.items():
        try:
            m = cot_measures(cftc_disagg(code, refresh))
            put("cot_mm", sid, lambda m=m: m["mm_net"])
            put("cot_short", sid, lambda m=m: m["mm_short"])
            put("cot_comm", sid, lambda m=m: m["comm_net"])
        except Exception as e:
            missing.append(f"cot:{sid} ({type(e).__name__})")
    for sid, cik in SEC_CIK.items():
        if sid not in px:
            continue
        try:
            t = etf_tonnes(sec_facts(cik, refresh), px[sid])
            put("etf_t", sid, lambda t=t: t)
            put("etf_yoy", sid, lambda t=t: (t / t.reindex(t.index - pd.DateOffset(years=1), method="nearest",
                                                           tolerance=pd.Timedelta(days=20)).values - 1) * 100)
        except Exception as e:
            missing.append(f"etf:{sid} ({type(e).__name__})")
    for sid, (a, b) in {"GOLD": ("GDX", "GLD"), "SILVER": ("SIL", "SLV")}.items():
        put("minen", sid, lambda a=a, b=b: weekly_last((_yahoo(a) / _yahoo(b)).dropna()))
    put("vola", "GOLD", lambda: weekly_last(_yahoo("^GVZ")))
    put("vola", "SILVER", lambda: weekly_last(_yahoo("^VXSLV")))
    return data, missing


def gsr_refs(s: pd.Series) -> list[dict]:
    m = float(s.mean())
    return [{"v": round(m, 1), "lab": f"Durchschnitt seit {s.index[0].year}: {m:.1f}".replace(".", ",")},
            {"v": 80, "lab": "80"}]


def _de(x: float, dec: int) -> str:
    return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def ath_info(px: pd.Series) -> dict:
    """Allzeithoch (Schlusskurs) und aktueller Preis fuer die Beschriftung der 0-Linie im Drawdown-Chart."""
    px = px.dropna()
    return {"hoch": float(px.max()), "hoch_d": px.idxmax().strftime("%Y-%m-%d"),
            "preis": float(px.iloc[-1]), "preis_d": px.index[-1].strftime("%Y-%m-%d")}


def ath_texts(ath: dict) -> tuple[str, dict]:
    """(Beschriftung der 0-Linie, Zusatz je Reihe unter dem Chart) aus {sid: ath_info}."""
    dt = lambda d: ".".join(reversed(d.split("-")))  # noqa: E731
    dec = {"GOLD": 0, "SILVER": 2}
    name = {"GOLD": "Gold", "SILVER": "Silber"}
    lab = "0 % = neues Allzeithoch · " + " · ".join(
        f"{name.get(k, k)} {_de(a['hoch'], dec.get(k, 2))} $ am {dt(a['hoch_d'])}" for k, a in ath.items())
    extra = {k: f"Allzeithoch {_de(a['hoch'], dec.get(k, 2))} $ am {dt(a['hoch_d'])}, aktuell "
                f"{_de(a['preis'], dec.get(k, 2))} $ ({dt(a['preis_d'])})" for k, a in ath.items()}
    return lab, extra


def main(refresh: bool = True) -> int:
    STALE.clear()
    ATH.clear()
    data, missing = load(refresh)
    charts = {}
    for k in ORDER:
        if not data[k]:
            continue
        ch = dict(CHARTS[k])
        ch["series"] = {sid: pack(s) for sid, s in data[k].items()}
        ch["now"] = {sid: now_info(s) for sid, s in data[k].items()}
        charts[k] = ch
    if "gsr" in charts:
        charts["gsr"]["refs"] = gsr_refs(data["gsr"]["GSR"])
    if "drawdown" in charts and ATH:
        lab, extra = ath_texts({k: ATH[k] for k in charts["drawdown"]["series"] if k in ATH})
        charts["drawdown"]["refs"] = [{"v": 0, "lab": lab}]
        for k, t in extra.items():
            charts["drawdown"]["now"][k]["extra"] = t
    out = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"),
           "items": [{"id": i, "label": lab, "color": col} for i, lab, col in ITEMS],
           "metals": METAL, "charts": charts, "missing": missing, "stale": sorted(set(STALE)),
           "hinweis": "Nur Einordnung, kein Signal: Im Backtest 2006–2026 (nicht überlappende Fenster, Korrektur "
                      "Benjamini-Yekutieli q = 0,10) hat keiner dieser Indikatoren die Gold- oder Silberrendite der "
                      "folgenden 3, 6 oder 12 Monate verlässlich vorhergesagt."}
    OUT.mkdir(exist_ok=True)
    (OUT / "rohstoffe.json").write_text(ds.to_json(out), encoding="utf-8")
    for ch in charts.values():
        rng = ", ".join(f"{sid} {s['d'][0][:4]}–{s['d'][-1]}" for sid, s in ch["series"].items())
        print(f"  {ch['title'][:46]:46s} {rng}")
    if missing:
        print("  Rohstoffe fehlt:", ", ".join(missing))
    # Rueckgabe != 0 -> pipeline.run_soft behaelt den letzten Stand (zu viele Luecken)
    return 1 if len(charts) < len(ORDER) - 2 else 0


if __name__ == "__main__":
    sys.exit(main(refresh="--cache" not in sys.argv))
