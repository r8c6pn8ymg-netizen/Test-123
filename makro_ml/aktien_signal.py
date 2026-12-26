"""Einordnung je Aktie: Kaufen / Halten / Verkaufen (Leerverkauf) aus den Kennzahlen der Unternehmensbewertung,
mit einem Rueckblick, welche Kennzahlen und Kombinationen in der Vergangenheit funktioniert haetten.

Grundlage sind ausschliesslich die Dateien der Unternehmensbewertung (output/firmen/*.json), die firmen.py schreibt:
  - Bewertung je Monat (KGV, KUV, KBV, Free-Cashflow-Rendite, Dividendenrendite, EV/EBITDA, Shiller-KGV) und der faire
    Wert je Monat (KGV-Band, Graham-Formel, Graham-Zahl) sind dort schon zeitpunktgenau: jeder Monat nutzt nur Berichte,
    die bis zum Monatsende eingereicht waren (Erstveroeffentlichung).
  - Jahres- und Quartalskennzahlen (Wachstum, Margen, Renditen, Verschuldung, Piotroski F-, Altman Z-, Beneish M-Score,
    Checklisten-Punkte) tragen das Datum des Periodenendes; sie gelten hier erst VERZOEGERT_MONATE Monate spaeter als
    bekannt (Pflichtfrist fuer den Jahresbericht grosser US-Firmen 60 Tage, fuer kleinere 90 Tage, plus Puffer).
  - Kurse: Monatsschluss, split-bereinigt, ohne Dividenden; die Dividende wird mit der damals bekannten
    Dividendenrendite (1/12 je Monat) zugeschlagen.

Rueckblick (Backtest): Jeden Monat werden alle Firmen je Kennzahl in eine Rangfolge gebracht; gekauft wird das beste
Zehntel, leerverkauft das schlechteste, gleichgewichtet, gehalten einen Monat. Kosten: KOSTEN_SEITE je gehandeltem
Anteil und Seite, Leihgebuehr LEIHE_JAHR fuer die Leerverkaeufe. Zeitraum aufgeteilt in eine Lernphase (In-Sample) und
eine Pruefphase (Out-of-Sample); die Auswahl der Kombination geschieht NUR mit der Lernphase, die Pruefphase zeigt, ob
sie danach weiter funktioniert hat. Die Zahl der geprueften Varianten wird mitgezaehlt (Mehrfachtest-Schwelle nach
Bonferroni).

Grenzen (stehen auch auf der Seite): Die Firmenliste ist die HEUTIGE Zusammensetzung der Indizes - Firmen, die
zwischenzeitlich pleite gingen, uebernommen oder aus dem Index genommen wurden, fehlen (Survivorship Bias). Das
schoent vor allem die Leerverkaufsseite (die groessten Verlierer fehlen) und die Kaufseite insgesamt. Firmen ausserhalb
der USA rechnen in Heimatwaehrung. Die Checklisten-Punkte sind nur die aus Zahlen pruefbaren Fragen.
"""
from __future__ import annotations

import json
import math
import sys
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

OUT = Path(__file__).parent / "output"
VERZOEGERT_MONATE = 4          # Jahres-/Quartalskennzahlen gelten erst 4 Monate nach Periodenende als bekannt
KOSTEN_SEITE = 0.001           # 0,10 % je gehandeltem Anteil und Seite (Spread + Gebuehr, grosse Werte)
LEIHE_JAHR = 0.01              # 1 % p. a. Leihgebuehr fuer leerverkaufte Aktien
ANTEIL = 0.10                  # bestes bzw. schlechtestes Zehntel
GROESSTE_JE_MONAT = 300        # Rueckblick: nur die 300 groessten US-Firmen des jeweiligen Monats (siehe unten)
MIN_FIRMEN = 100               # weniger Firmen mit Wert in einem Monat -> Monat zaehlt fuer diese Kennzahl nicht
MIN_BRANCHE = 8                # Peer-Group-Vergleich: mind. 8 Firmen derselben Branche mit Wert im Monat
MIN_GRUPPEN_ANTEIL = 0.6       # Gesamtwert nur, wenn mind. 60 % der Gruppen einen Wert haben (z. B. 5 von 7)
LERN_ENDE = "2017-12"          # Lernphase bis einschliesslich; Pruefphase danach
START = "2010-01"              # XBRL-Pflicht bei der SEC ab 2009/2011 -> vorher zu wenige Firmen
MAX_DIVIDENDENRENDITE = 25.0   # % - darueber ein Datenfehler (z. B. falsche Aktienzahl in einem Bericht) -> leer
MAX_RENDITE_KENNZAHL = 100.0   # % - Gewinn-, EBITDA-, FCF-Rendite ueber 100 % (KGV < 1, EV/EBITDA < 1) -> leer
MAX_RENDITE_SUBSTANZ = 1000.0  # % - Umsatz-/Buchwertrendite ueber 1000 % (KUV, KBV < 0,1) -> leer
MAX_MONATSRENDITE = 3.0        # |Monatsrendite| ueber 300 % = Datenfehler (z. B. fehlende Split-Bereinigung) -> leer

# Kennzahl -> (Gruppe, Richtung (+1 hoeher ist besser), Bezeichnung, Einheit/Format)
FAKTOREN = {
    "ey":        ("Bewertung", +1, "Gewinnrendite (1 ÷ KGV)", "%"),
    "sy":        ("Bewertung", +1, "Umsatzrendite (1 ÷ KUV)", "%"),
    "by":        ("Bewertung", +1, "Buchwertrendite (1 ÷ KBV)", "%"),
    "fcf_y":     ("Bewertung", +1, "Free-Cashflow-Rendite", "%"),
    "dy":        ("Bewertung", +1, "Dividendenrendite", "%"),
    "eby":       ("Bewertung", +1, "EBITDA-Rendite (1 ÷ EV/EBITDA)", "%"),
    "cy":        ("Bewertung", +1, "Shiller-Gewinnrendite (1 ÷ Shiller-KGV)", "%"),
    "fv_kgv":    ("Fairer Wert", -1, "Kurs gegenüber fairem Wert (KGV × Gewinn 12 Monate)", "%"),
    "fv_gf":     ("Fairer Wert", -1, "Kurs gegenüber fairem Wert (Graham-Formel)", "%"),
    "fv_gz":     ("Fairer Wert", -1, "Kurs gegenüber fairem Wert (Graham-Zahl)", "%"),
    "roe":       ("Qualität", +1, "Eigenkapitalrendite", "%"),
    "roa":       ("Qualität", +1, "Gesamtkapitalrendite", "%"),
    "gm":        ("Qualität", +1, "Bruttomarge", "%"),
    "om":        ("Qualität", +1, "operative Marge", "%"),
    "nm":        ("Qualität", +1, "Nettomarge", "%"),
    "fcf_m":     ("Qualität", +1, "Free-Cashflow-Marge", "%"),
    "fscore":    ("Bilanz-Scores", +1, "Piotroski F-Score", "0-9"),
    "zscore":    ("Bilanz-Scores", +1, "Altman Z-Score", "x"),
    "mscore":    ("Bilanz-Scores", -1, "Beneish M-Score", "x"),
    "de":        ("Bilanz-Scores", -1, "Verschuldungsgrad (Schulden ÷ Eigenkapital)", "x"),
    "cr":        ("Bilanz-Scores", +1, "Liquidität 3. Grades (Umlaufvermögen ÷ kurzfristige Schulden)", "x"),
    "rev_g":     ("Wachstum", +1, "Umsatzwachstum zum Vorjahr", "%"),
    "rev_cagr3": ("Wachstum", +1, "Umsatzwachstum 3 Jahre (je Jahr)", "%"),
    "buyback":   ("Wachstum", +1, "Aktienrückkauf (Abnahme der Aktienzahl zum Vorjahr)", "%"),
    "chk":       ("Checklisten", +1, "Checklisten-Punkte (aus Zahlen prüfbar)", "von 8"),
    "mom":       ("Kursverlauf", +1, "Kursentwicklung 12 Monate (ohne letzten Monat)", "%"),
    "short":     ("Kursverlauf", -1, "Leerverkaufsquote (Short Interest)", "%"),
}
GRUPPEN = list(dict.fromkeys(g for g, *_ in FAKTOREN.values()))
# Feste Regeln aus der Fachliteratur (keine Optimierung): Kauf-/Verkaufsmenge je Monat nach Schwelle
REGELN = {
    "piotroski": ("Piotroski F-Score ≥ 8 kaufen, ≤ 2 verkaufen (Piotroski 2000)", "fscore", 8, 2),
    "altman":    ("Altman Z-Score ≥ 2,99 kaufen, < 1,81 verkaufen (Altman 1968)", "zscore", 2.99, 1.81),
    "beneish":   ("Beneish M-Score ≤ −2,22 kaufen, > −1,78 verkaufen (Beneish 1999)", "mscore_neg", 2.22, 1.78),
    "graham":    ("Kurs ≥ 33 % unter Graham-Zahl kaufen, ≥ 50 % darüber verkaufen (Graham)", "fv_gz", -33.3, 50.0),
}


# ------------------------------------------------------------------ Daten laden (zeitpunktgenau)
def _monate(m0: str, n: int) -> pd.PeriodIndex:
    return pd.period_range(pd.Period(m0, "M"), periods=n, freq="M")


def _monatsreihe(s: dict | None) -> pd.Series:
    """{"m0": "2009-10", "v": [...]} oder {"d": ["2009-10", ...], "v": [...]} (Monat) -> Serie je Monat."""
    if not s or "v" not in s:
        return pd.Series(dtype=float)
    if "m0" in s:
        return pd.Series(s["v"], index=_monate(s["m0"], len(s["v"])), dtype=float)
    return pd.Series(s["v"], index=pd.PeriodIndex([d[:7] for d in s["d"]], freq="M"), dtype=float).groupby(level=0).last()


def _bekannt_ab(s: dict | None, monate: int = VERZOEGERT_MONATE) -> pd.Series:
    """Periodenwerte {"d": [JJJJ-MM-TT], "v": [...]} -> je Monat der zuletzt BEKANNTE Wert (Periodenende + Verzug)."""
    if not s or "d" not in s or not s["d"]:
        return pd.Series(dtype=float)
    idx = pd.PeriodIndex([d[:7] for d in s["d"]], freq="M") + monate
    return pd.Series(s["v"], index=idx, dtype=float).groupby(level=0).last()


def _jahresreihe(s: dict | None) -> pd.Series:
    if not s or "d" not in s:
        return pd.Series(dtype=float, index=pd.DatetimeIndex([]))
    return pd.Series(s["v"], index=pd.to_datetime(s["d"]), dtype=float).sort_index()


def _checkliste(m: dict) -> dict:
    """Aus Zahlen pruefbare Checklisten-Punkte je Geschaeftsjahr (Buffett/Munger/Fisher/Lynch wie auf der Seite,
    vereinfacht auf Jahreswerte bis zu diesem Jahr): 1 Gewinn in allen (mind. 8 von 10) Jahren positiv, 2 Bruttomarge
    nicht unter Median - 2 Pp., 3 Burggraben (Median Bruttomarge >= 40 % und Eigenkapitalrendite >= 15 %), 4 Free
    Cashflow >= 80 % des Gewinns (5 Jahre), 5 Eigenkapitalrendite jedes der letzten 5 Jahre >= 15 %, 6 Nettomarge im
    Mittel >= 10 % (5 Jahre), 7 Verschuldungsgrad <= 0,5, 8 Umsatzwachstum 5 Jahre >= 10 % je Jahr.
    Rueckgabe {"d": [...], "v": [Zahl erfuellter Punkte]} - nur Jahre, in denen mindestens 6 Punkte pruefbar sind."""
    s = {k: _jahresreihe(m.get(k)) for k in ("ni", "gm", "roe", "fcf", "nm", "de", "rev")}
    if s["ni"].empty:
        return {}
    out_d, out_v = [], []
    for e in s["ni"].index:
        upto = {k: v[v.index <= e] for k, v in s.items()}
        pts = []
        ni10 = upto["ni"].iloc[-10:]
        pts.append(bool((ni10 > 0).all()) if len(ni10) >= 8 else None)
        gm10 = upto["gm"].iloc[-10:]
        pts.append(bool(gm10.iloc[-1] >= gm10.median() - 2) if len(gm10) >= 5 and (gm10 <= 100).all() else None)
        r10 = upto["roe"].iloc[-10:]
        pts.append(bool(gm10.median() >= 40 and r10.median() >= 15) if len(gm10) >= 5 and len(r10) >= 5 else None)
        f5 = upto["fcf"].iloc[-5:]
        n5 = upto["ni"].reindex(f5.index)
        pts.append((bool(f5.sum() / n5.sum() >= 0.8) if n5.sum() > 0 else False) if len(f5) == 5 and n5.notna().all() else None)
        r5 = upto["roe"].iloc[-5:]
        pts.append(bool(r5.min() >= 15) if len(r5) == 5 else None)
        nm5 = upto["nm"].iloc[-5:]
        pts.append(bool(nm5.mean() >= 10) if len(nm5) == 5 and (nm5 <= 100).all() else None)
        de1 = upto["de"].iloc[-1:]
        pts.append(bool(de1.iloc[0] <= 0.5) if len(de1) else None)
        rv = upto["rev"].iloc[-6:]
        cagr = (rv.iloc[-1] / rv.iloc[0]) ** (1 / 5) - 1 if len(rv) == 6 and rv.iloc[0] > 0 and rv.iloc[-1] > 0 else None
        pts.append(bool(cagr >= 0.10) if cagr is not None else None)
        ok = [p for p in pts if p is not None]
        if len(ok) >= 6:
            out_d.append(str(e.date()))
            out_v.append(sum(ok) * 8 / len(ok))       # auf 8 Punkte hochgerechnet, wenn einzelne nicht pruefbar
    return {"d": out_d, "v": out_v}


def us_firma(x: dict) -> bool:
    """US-Firma mit SEC-Berichten (S&P 500, Nasdaq 100, Dow Jones): Ticker ohne Boersenendung."""
    return "." not in x["t"] or x["t"] in ("BRK.B", "BF.B")


def lade_panel(firmen: list[dict]) -> pd.DataFrame:
    teile = []
    for x in firmen:
        p = firma_panel(x)
        if p is not None:
            p["t"] = x["t"]
            p["us"] = us_firma(x)
            p["sek"] = x.get("s") or "?"
            teile.append(p.reset_index(names="monat"))
    return pd.concat(teile, ignore_index=True)


def firma_panel(x: dict) -> pd.DataFrame | None:
    """Alle Kennzahlen einer Firma je Monat (zeitpunktgenau), Kurs, Monatsrendite (ret) und 12-Monats-Rendite (ret12)."""
    m, fv = x.get("m") or {}, x.get("fv") or {}
    px = _monatsreihe(fv.get("px"))
    if len(px) < 24:
        return None
    idx = px.index
    col: dict[str, pd.Series] = {"px": px}
    def inv(k: str, grenze: float = MAX_RENDITE_KENNZAHL) -> pd.Series:        # Kennzahl -> Rendite in %, Datenfehler leer
        return (100 / _monatsreihe(m.get(k)).where(lambda s: s > 0)).where(lambda s: s <= grenze)

    col["ey"], col["eby"], col["cy"] = inv("pe"), inv("ev_ebitda"), inv("cape")
    col["sy"], col["by"] = inv("ps", MAX_RENDITE_SUBSTANZ), inv("pb", MAX_RENDITE_SUBSTANZ)   # KUV/KBV unter 1 sind normal
    col["fcf_y"] = _monatsreihe(m.get("fcf_y")).where(lambda s: s.abs() <= MAX_RENDITE_KENNZAHL)
    col["dy"] = _monatsreihe(m.get("dy")).where(lambda s: (s >= 0) & (s <= MAX_DIVIDENDENRENDITE))
    for k in ("kgv", "gf", "gz"):
        band = _monatsreihe(fv.get(k)).reindex(idx)            # wie auf der Seite: Kurs / fairer Wert - 1 (negativ = billig)
        col[f"fv_{k}"] = (px / band.where(band > 0) - 1) * 100
    spaet = {k: _bekannt_ab(m.get(k)) for k in ("roe", "roa", "gm", "om", "nm", "fcf_m", "fscore", "zscore", "mscore",
                                                  "de", "cr", "rev_g")}
    rev = _jahresreihe(m.get("rev"))
    if len(rev) >= 4:
        c3 = (((rev / rev.shift(3)) ** (1 / 3) - 1) * 100).where((rev > 0) & (rev.shift(3) > 0)).dropna()
        spaet["rev_cagr3"] = _bekannt_ab({"d": [str(i.date()) for i in c3.index], "v": c3.tolist()})
    sh = _jahresreihe(m.get("shares"))
    if len(sh) >= 2:
        bb = (-(sh / sh.shift(1) - 1) * 100).where(sh.shift(1) > 0).dropna()
        spaet["buyback"] = _bekannt_ab({"d": [str(i.date()) for i in bb.index], "v": bb.tolist()})
    spaet["chk"] = _bekannt_ab(_checkliste(m))
    spaet["short"] = _bekannt_ab(m.get("short"), 1)
    d = pd.DataFrame(index=idx)
    for k, s in col.items():
        d[k] = s.reindex(idx)
    for k, s in spaet.items():
        if len(s):
            full = s.reindex(idx.union(s.index)).ffill(limit=15)
            d[k] = full.reindex(idx)
        else:
            d[k] = np.nan
    sh_m = _bekannt_ab(m.get("shares"))
    if len(sh_m):
        d["mcap"] = d["px"] * sh_m.reindex(idx.union(sh_m.index)).ffill(limit=15).reindex(idx)   # Mrd. (Heimatwaehrung)
    else:
        d["mcap"] = np.nan
    lp = np.log(d["px"].where(d["px"] > 0))
    d["mom"] = (np.exp(lp.shift(1) - lp.shift(12)) - 1) * 100
    r = d["px"].shift(-1) / d["px"] - 1
    d["ret"] = r.where(r.abs() <= MAX_MONATSRENDITE) + d["dy"].fillna(0) / 1200
    r12 = d["px"].shift(-12) / d["px"] - 1
    d["ret12"] = r12.where(r12.abs() <= 10) + d["dy"].fillna(0) / 100
    return d


# ------------------------------------------------------------------ Rangfolgen und Rueckblick
def raenge(panel: pd.DataFrame, faktoren: list[str], branche: bool = False) -> pd.DataFrame:
    """Perzentil je Monat (0 = schlechtester, 1 = bester Wert, Richtung beachtet); Monate mit zu wenigen Werten leer.
    branche=True: Vergleich nur innerhalb der Branche (Peer Group) im selben Monat, mind. MIN_BRANCHE Firmen mit Wert."""
    out = pd.DataFrame(index=panel.index)
    g = panel.groupby("monat")
    gb = panel.groupby(["monat", "sek"]) if branche else g
    for f in faktoren:
        sgn = FAKTOREN[f][1]
        n = g[f].transform("count")
        rk = gb[f].rank(pct=True, ascending=sgn > 0)
        ok = n >= MIN_FIRMEN
        if branche:
            ok &= gb[f].transform("count") >= MIN_BRANCHE
        out[f] = rk.where(ok)
    return out


def gruppen_score(rk: pd.DataFrame, gruppen: list[str]) -> pd.Series:
    """Mittel der Gruppenwerte (je Gruppe Mittel der verfuegbaren Kennzahl-Perzentile, mind. die Haelfte vorhanden);
    gewertet wird eine Firma, wenn mindestens MIN_GRUPPEN_ANTEIL der gewaehlten Gruppen einen Wert haben."""
    teile = []
    for g in gruppen:
        fs = [f for f, v in FAKTOREN.items() if v[0] == g and f in rk]
        if not fs:
            continue
        sub = rk[fs]
        teile.append(sub.mean(axis=1).where(sub.notna().sum(axis=1) >= max(1, math.ceil(len(fs) / 2))))
    if not teile:
        return pd.Series(np.nan, index=rk.index)
    df = pd.concat(teile, axis=1)
    return df.mean(axis=1).where(df.notna().sum(axis=1) >= math.ceil(len(gruppen) * MIN_GRUPPEN_ANTEIL))


def portfolio(panel: pd.DataFrame, score: pd.Series, anteil: float = ANTEIL) -> pd.DataFrame:
    """Monatsrenditen: Kauf (bestes Zehntel), Leerverkauf (schlechtestes), Long-Short netto nach Kosten, Markt (alle)."""
    d = pd.DataFrame({"monat": panel["monat"], "t": panel["t"], "s": score, "ret": panel["ret"]}).dropna()
    rows = []
    prev_l, prev_s = set(), set()
    for mo, g in d.groupby("monat", sort=True):
        if len(g) < MIN_FIRMEN:
            continue
        k = max(5, int(len(g) * anteil))
        g = g.sort_values("s")
        lo, hi = g.head(k), g.tail(k)
        L, S = set(hi["t"]), set(lo["t"])
        tl = 1 - len(L & prev_l) / k if prev_l else 1.0
        ts = 1 - len(S & prev_s) / k if prev_s else 1.0
        rl, rs, rm = hi["ret"].mean(), lo["ret"].mean(), g["ret"].mean()
        kosten_l, kosten_s = 2 * KOSTEN_SEITE * tl, 2 * KOSTEN_SEITE * ts
        rows.append({"monat": mo, "long": rl - kosten_l, "short": rs, "markt": rm,
                     "ls": (rl - kosten_l) - (rs + kosten_s) - LEIHE_JAHR / 12, "n": len(g), "turn": (tl + ts) / 2})
        prev_l, prev_s = L, S
    return pd.DataFrame(rows).set_index("monat") if rows else pd.DataFrame()


def kennzahlen(r: pd.Series) -> dict:
    r = r.dropna()
    if len(r) < 24:
        return {"n": int(len(r))}
    mu, sd = r.mean(), r.std()
    cum = (1 + r).cumprod()
    dd = float((cum / cum.cummax() - 1).min())
    return {"n": int(len(r)), "rendite_pa": round(float((1 + r).prod() ** (12 / len(r)) - 1) * 100, 2),
            "vola_pa": round(float(sd * math.sqrt(12)) * 100, 2),
            "sharpe": round(float(mu / sd * math.sqrt(12)), 2) if sd > 0 else None,
            "t": round(float(mu / sd * math.sqrt(len(r))), 2) if sd > 0 else None,
            "max_dd": round(dd * 100, 1), "treffer": round(float((r > 0).mean()) * 100, 1)}


def bewerte(pf: pd.DataFrame) -> dict:
    if pf.empty:
        return {}
    ende = pd.Period(LERN_ENDE, "M")
    lern, pruef = pf[pf.index <= ende], pf[pf.index > ende]
    out = {}
    for name, part in (("lern", lern), ("pruef", pruef), ("gesamt", pf)):
        out[name] = {"ls": kennzahlen(part["ls"]), "long_minus_markt": kennzahlen(part["long"] - part["markt"]),
                     "markt_minus_short": kennzahlen(part["markt"] - part["short"]),
                     "von": str(part.index.min()) if len(part) else None, "bis": str(part.index.max()) if len(part) else None}
    out["umschlag"] = round(float(pf["turn"].mean()) * 100, 1)
    return out


def regel_portfolio(panel: pd.DataFrame, regel: str) -> pd.DataFrame:
    """Feste Literaturregel: gleichgewichtete Kauf- bzw. Verkaufsmenge je Monat nach Schwellen (kein Rang)."""
    _, f, kauf, verk = REGELN[regel]
    x = panel[["monat", "t", "ret"]].copy()
    if f == "mscore_neg":
        v = panel["mscore"]
        x["k"], x["v"] = v <= -kauf, v > -verk
    elif f == "fv_gz":
        v = panel["fv_gz"]
        x["k"], x["v"] = v <= kauf, v >= verk
    else:
        v = panel[f]
        x["k"], x["v"] = v >= kauf, v < verk if regel == "altman" else v <= verk
    x = x[v.notna() & x["ret"].notna()]
    rows = []
    prev_l, prev_s = set(), set()
    for mo, g in x.groupby("monat", sort=True):
        if len(g) < MIN_FIRMEN or g["k"].sum() < 5 or g["v"].sum() < 5:
            continue
        L, S = set(g.loc[g["k"], "t"]), set(g.loc[g["v"], "t"])
        tl = len(L ^ prev_l) / 2 / max(len(L), len(prev_l)) if prev_l else 1.0     # gehandelter Anteil (gleichgewichtet)
        ts = len(S ^ prev_s) / 2 / max(len(S), len(prev_s)) if prev_s else 1.0
        rl, rs, rm = g.loc[g["k"], "ret"].mean(), g.loc[g["v"], "ret"].mean(), g["ret"].mean()
        kl, ks = 2 * KOSTEN_SEITE * tl, 2 * KOSTEN_SEITE * ts
        rows.append({"monat": mo, "long": rl - kl, "short": rs, "markt": rm, "turn": (tl + ts) / 2,
                     "ls": (rl - kl) - (rs + ks) - LEIHE_JAHR / 12, "n": len(g),
                     "nk": len(L), "nv": len(S)})
        prev_l, prev_s = L, S
    return pd.DataFrame(rows).set_index("monat") if rows else pd.DataFrame()


def rueckblick_universum(panel: pd.DataFrame) -> pd.DataFrame:
    """Rueckblick nur mit US-Firmen, die im jeweiligen Monat schon zu den GROESSTEN_JE_MONAT groessten gehoerten
    (Boersenwert damals). Mildert den Survivorship Bias: Firmen, die erst spaeter in den Index aufgestiegen sind (und
    deshalb rueckblickend fast immer grosse Gewinner waren), zaehlen erst, sobald sie gross sind."""
    p = panel[(panel["monat"] >= pd.Period(START, "M")) & panel["us"] & panel["mcap"].notna()]
    rang = p.groupby("monat")["mcap"].rank(ascending=False)
    return p[rang <= GROESSTE_JE_MONAT].reset_index(drop=True)


def rueckblick(panel: pd.DataFrame) -> dict:
    """Alle Einzelkennzahlen, alle Kombinationen der Gruppen und die festen Literaturregeln."""
    p = rueckblick_universum(panel)
    fk = [f for f in FAKTOREN if f in p]
    rk = raenge(p, fk)
    einzel, kombis, regeln = {}, {}, {}
    for f in fk:
        einzel[f] = bewerte(portfolio(p, rk[f]))
    for n in range(1, len(GRUPPEN) + 1):
        for gs in combinations(GRUPPEN, n):
            kombis[" + ".join(gs)] = bewerte(portfolio(p, gruppen_score(rk, list(gs))))
    for r in REGELN:
        regeln[r] = bewerte(regel_portfolio(p, r))
    # Peer Group: jede Gruppe und alle zusammen, Rang nur innerhalb der Branche
    rkb = raenge(p, fk, branche=True)
    branche = {g: bewerte(portfolio(p, gruppen_score(rkb, [g]))) for g in GRUPPEN}
    branche[" + ".join(GRUPPEN)] = bewerte(portfolio(p, gruppen_score(rkb, list(GRUPPEN))))
    varianten = len(einzel) + len(kombis) + len(regeln) + len(branche)
    from scipy.stats import norm
    schwelle = float(norm.ppf(1 - 0.05 / (2 * varianten)))
    # Auswahl NUR nach der Lernphase (Sharpe Long-Short netto); die Pruefphase entscheidet nichts
    def lern_sharpe(v):
        return (v.get("lern", {}).get("ls", {}) or {}).get("sharpe") or -9
    beste = max(kombis, key=lambda k: lern_sharpe(kombis[k]))

    def belastbar(v):          # Pruefphase: Long-Short oder Kauf-minus-Markt ueber der Mehrfachtest-Schwelle
        pr = v.get("pruef", {})
        return any(((pr.get(k) or {}).get("t") or 0) > schwelle for k in ("ls", "long_minus_markt"))
    belastbare = [k for grp in (einzel, kombis, regeln) for k, v in grp.items() if belastbar(v)]
    belastbare += ["Branche: " + k for k, v in branche.items() if belastbar(v)]
    return {"einzel": einzel, "kombis": kombis, "regeln": regeln, "branche": branche, "varianten": varianten,
            "schwelle_t": round(schwelle, 2), "auswahl": beste, "gesamt": " + ".join(GRUPPEN),
            "belastbar": belastbare, "lern_ende": LERN_ENDE, "start": START, "groesste": GROESSTE_JE_MONAT,
            "firmen_je_monat": int(p.groupby("monat")["t"].count().median())}


# ------------------------------------------------------------------ Historie je Firma (Markierungen im Chart)
def historie(panel: pd.DataFrame, gruppen: list[str]) -> dict:
    """Je Firma und Monat seit START: k = damals auf der Kaufliste (bestes Zehntel aller Firmen nach dem Gesamtwert),
    v = Verkaufsliste (schlechtestes Zehntel), h = dazwischen, . = kein Gesamtwert. Gerechnet mit denselben
    zeitpunktgenauen Zahlen wie der Rueckblick. Dazu je Firma: Rendite der folgenden 12 Monate nach Kauf- bzw.
    Verkaufsmonaten gegenueber dem Durchschnitt aller Firmen desselben Monats (in Prozentpunkten, gemittelt)."""
    p = panel[panel["monat"] >= pd.Period(START, "M")].reset_index(drop=True)
    fk = [f for f in FAKTOREN if f in p]
    sc = gruppen_score(raenge(p, fk), gruppen)
    d = pd.DataFrame({"monat": p["monat"], "t": p["t"], "s": sc, "r12": p["ret12"]})
    d["q"] = d.groupby("monat")["s"].rank(pct=True)
    n = d.groupby("monat")["s"].transform("count")
    d.loc[n < MIN_FIRMEN, "q"] = np.nan
    d["z"] = np.select([d["q"] >= 1 - ANTEIL, d["q"] <= ANTEIL, d["q"].notna()], ["k", "v", "h"], ".")
    d["ex"] = d["r12"] - d.groupby("monat")["r12"].transform("mean")   # Mehrrendite 12 Monate gegenueber allen Firmen
    out = {}
    for t, g in d.groupby("t", sort=False):
        g = g.sort_values("monat")
        if (g["z"] == ".").all():
            continue
        erst = g.index[g["z"] != "."][0]
        g = g.loc[erst:]
        st = {}
        for z in ("k", "v"):
            e = g.loc[(g["z"] == z) & g["ex"].notna(), "ex"]
            if len(e):
                ok = (e > 0) if z == "k" else (e < 0)        # geklappt: nach Kauf besser, nach Verkauf schlechter als alle
                st[z] = {"n": int(len(e)), "ex": round(float(e.mean()) * 100, 1), "tr": round(float(ok.mean()) * 100)}
        out[t] = {"m0": str(g["monat"].iloc[0]), "z": "".join(g["z"]), "st": st}
    return out


# ------------------------------------------------------------------ Heutige Einordnung
def einordnung(panel: pd.DataFrame, gruppen: list[str], firmen: list[dict]) -> dict:
    """Je Firma: Gesamtwert (0-100) mit der ausgewaehlten Kombination im juengsten Monat, Einordnung und Gruende."""
    letzter = panel["monat"].max()
    p = panel[panel["monat"] == letzter].reset_index(drop=True)
    fk = [f for f in FAKTOREN if f in p]
    rk = raenge(p, fk)
    sc = gruppen_score(rk, gruppen)
    gr = {g: gruppen_score(rk, [g]) for g in GRUPPEN}
    n_ok = int(sc.notna().sum())
    pct = sc.rank(pct=True)
    platz = sc.rank(ascending=False, method="min")
    info = {x["t"]: x for x in firmen}
    out = {}
    for i, row in p.iterrows():
        t = row["t"]
        if pd.isna(sc.iloc[i]):
            continue
        q = float(pct.iloc[i])
        sig = "kaufen" if q >= 1 - ANTEIL else "verkaufen" if q <= ANTEIL else "halten"
        gruende = []
        for f in fk:
            if pd.isna(rk.at[i, f]) or pd.isna(row[f]):
                continue
            gruende.append([f, round(float(row[f]), 2), round(float(rk.at[i, f]) * 100)])   # Kennzahl, Wert, Perzentil
        regel = {}
        if pd.notna(row.get("fscore")):
            regel["piotroski"] = 1 if row["fscore"] >= 8 else -1 if row["fscore"] <= 2 else 0
        if pd.notna(row.get("zscore")):
            regel["altman"] = 1 if row["zscore"] >= 2.99 else -1 if row["zscore"] < 1.81 else 0
        if pd.notna(row.get("mscore")):
            regel["beneish"] = 1 if row["mscore"] <= -2.22 else -1 if row["mscore"] > -1.78 else 0
        if pd.notna(row.get("fv_gz")):
            regel["graham"] = 1 if row["fv_gz"] <= -33.3 else -1 if row["fv_gz"] >= 50 else 0
        out[t] = {"s": round(float(sc.iloc[i]) * 100, 1), "q": round(q * 100), "r": int(platz.iloc[i]), "sig": sig,
                  "regel": regel,
                  "gr": {g: (round(float(v.iloc[i]) * 100) if pd.notna(v.iloc[i]) else None) for g, v in gr.items()},
                  "why": gruende, "x": info.get(t, {}).get("x", ["SPX"])}
    return {"monat": str(letzter), "n": n_ok, "firmen": out}


def main(out: Path = OUT, ziel: Path | None = None) -> int:
    firmen = []
    for f in sorted((out / "firmen").glob("*.json")):
        firmen += json.loads(f.read_text())["firms"]
    panel = lade_panel(firmen)
    rb = rueckblick(panel)
    gruppen = list(GRUPPEN)     # fest vorab: alle Gruppen gleich gewichtet (keine Auswahl nach dem Rueckblick)
    jetzt = einordnung(panel, gruppen, firmen)
    data = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "gruppen": gruppen,
            "faktoren": {k: {"g": v[0], "dir": v[1], "lab": v[2], "unit": v[3]} for k, v in FAKTOREN.items()},
            "regeln_text": {k: v[0] for k, v in REGELN.items()},
            "parameter": {"verzug_monate": VERZOEGERT_MONATE, "kosten_seite": KOSTEN_SEITE, "leihe_jahr": LEIHE_JAHR,
                          "anteil": ANTEIL, "min_firmen": MIN_FIRMEN},
            "rueckblick": rb, "jetzt": jetzt, "hist": historie(panel, gruppen)}
    import data_sources as ds
    (ziel or out / "aktien_signal.json").write_text(ds.to_json(data), encoding="utf-8")
    a, g = rb["kombis"][rb["auswahl"]], rb["kombis"][rb["gesamt"]]
    print(f"Aktien-Einordnung: {jetzt['n']} Firmen im Monat {jetzt['monat']} (alle Gruppen gleich gewichtet: Pruefphase "
          f"Sharpe {g['pruef']['ls'].get('sharpe')}, t {g['pruef']['ls'].get('t')}); beste Kombination der Lernphase bis "
          f"{LERN_ENDE}: {rb['auswahl']} – Lernphase Sharpe {a['lern']['ls'].get('sharpe')}, Pruefphase Sharpe "
          f"{a['pruef']['ls'].get('sharpe')}; {rb['varianten']} Varianten, Mehrfachtest-Schwelle t > {rb['schwelle_t']}, "
          f"belastbar: {', '.join(rb['belastbar']) or 'keine'}")
    return 0


# ------------------------------------------------------------------ Alle US-Aktien (alle_us.py)
# Eigene Rechnung, getrennt von der obigen (deren Rueckblick und Rangfolge bleiben unveraendert): alle US-Firmen der
# Unternehmensbewertung plus alle zusaetzlichen US-Aktien aus output/firmen_us. Kleine Werte sind teurer zu handeln und
# schwerer zu leihen -> hoehere Kosten; Rueckblick mit den 3.000 groessten des jeweiligen Monats (wie Russell 3000).
US_KOSTEN_SEITE = 0.005        # 0,50 % je gehandeltem Anteil und Seite (Spread + Markteinfluss kleiner Werte)
US_LEIHE_JAHR = 0.03           # 3 % p. a. Leihgebuehr (kleine Werte oft knapp)
US_GROESSTE_JE_MONAT = 3000


def main_us(out: Path = OUT, ziel: Path | None = None) -> int:
    firmen = []
    for f in sorted((out / "firmen").glob("*.json")):
        firmen += [x for x in json.loads(f.read_text())["firms"] if us_firma(x)]
    alt = {x["t"] for x in firmen}
    n_alt = len(firmen)
    ip = out / "firmen_us_index.json"
    auff = set(json.loads(ip.read_text()).get("auffaellig") or []) if ip.exists() else set()   # unplausible Werte: nicht einordnen
    for f in sorted((out / "firmen_us").glob("u*.json")):
        firmen += [x for x in json.loads(f.read_text())["firms"] if x["t"] not in alt and x["t"] not in auff]
    if len(firmen) - n_alt < 1000:
        print(f"Aktien-Einordnung alle US-Aktien: nur {len(firmen) - n_alt} zusaetzliche Firmen in output/firmen_us - nicht gerechnet")
        return 1
    g = globals()
    vorher = {k: g[k] for k in ("KOSTEN_SEITE", "LEIHE_JAHR", "GROESSTE_JE_MONAT")}
    g.update(KOSTEN_SEITE=US_KOSTEN_SEITE, LEIHE_JAHR=US_LEIHE_JAHR, GROESSTE_JE_MONAT=US_GROESSTE_JE_MONAT)
    try:
        panel = lade_panel(firmen)
        panel["us"] = True
        rb = rueckblick(panel)
        gruppen = list(GRUPPEN)
        jetzt = einordnung(panel, gruppen, firmen)
        data = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "gruppen": gruppen,
                "faktoren": {k: {"g": v[0], "dir": v[1], "lab": v[2], "unit": v[3]} for k, v in FAKTOREN.items()},
                "regeln_text": {k: v[0] for k, v in REGELN.items()},
                "parameter": {"verzug_monate": VERZOEGERT_MONATE, "kosten_seite": KOSTEN_SEITE, "leihe_jahr": LEIHE_JAHR,
                              "anteil": ANTEIL, "min_firmen": MIN_FIRMEN},
                "universum": "alle US-Aktien", "rueckblick": rb, "jetzt": jetzt, "hist": historie(panel, gruppen)}
    finally:
        g.update(vorher)
    import data_sources as ds
    (ziel or out / "aktien_signal_us.json").write_text(ds.to_json(data), encoding="utf-8")
    gs = rb["kombis"][rb["gesamt"]]
    print(f"Aktien-Einordnung alle US-Aktien: {jetzt['n']} Firmen im Monat {jetzt['monat']} (Rueckblick mit den "
          f"{US_GROESSTE_JE_MONAT} groessten je Monat, im Mittel {rb['firmen_je_monat']}; Pruefphase Sharpe "
          f"{gs['pruef']['ls'].get('sharpe')}, t {gs['pruef']['ls'].get('t')}); {rb['varianten']} Varianten, "
          f"belastbar: {', '.join(rb['belastbar']) or 'keine'}")
    return 0


def main_eu(out: Path = OUT, ziel: Path | None = None) -> int:
    """Europaeische Aktien (alle_eu.py, output/firmen_eu): Rangfolge im juengsten Monat gegenueber allen europaeischen
    Firmen der Auswahl, ohne Rueckblick - die Yahoo-Zahlen reichen nur rund 5 Jahre zurueck (Lern- und Pruefphase
    waeren leer). Schreibt output/aktien_signal_eu.json."""
    ip = out / "firmen_eu_index.json"
    if not ip.exists():
        print("Aktien-Einordnung Europa: output/firmen_eu_index.json fehlt - nicht gerechnet")
        return 1
    auff = set(json.loads(ip.read_text()).get("auffaellig") or [])
    firmen = []
    for f in sorted((out / "firmen_eu").glob("e*.json")):
        firmen += [x for x in json.loads(f.read_text())["firms"] if x["t"] not in auff and x.get("fy")]
    if len(firmen) < 500:
        print(f"Aktien-Einordnung Europa: nur {len(firmen)} Firmen mit Kennzahlen - nicht gerechnet")
        return 1
    panel = lade_panel(firmen)
    gruppen = list(GRUPPEN)
    jetzt = einordnung(panel, gruppen, firmen)
    data = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "gruppen": gruppen,
            "faktoren": {k: {"g": v[0], "dir": v[1], "lab": v[2], "unit": v[3]} for k, v in FAKTOREN.items()},
            "regeln_text": {k: v[0] for k, v in REGELN.items()},
            "parameter": {"verzug_monate": VERZOEGERT_MONATE, "anteil": ANTEIL, "min_firmen": MIN_FIRMEN},
            "universum": "Europa", "rueckblick": None, "jetzt": jetzt, "hist": historie(panel, gruppen)}
    import data_sources as ds
    (ziel or out / "aktien_signal_eu.json").write_text(ds.to_json(data), encoding="utf-8")
    print(f"Aktien-Einordnung Europa: {jetzt['n']} Firmen im Monat {jetzt['monat']} (ohne Rueckblick: Yahoo-Zahlen nur ca. 5 Jahre)")
    return 0


if __name__ == "__main__":
    if "--eu" in sys.argv:
        sys.exit(main_eu())
    if "--us" in sys.argv:
        sys.exit(main_us())
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT, Path(sys.argv[2]) if len(sys.argv) > 2 else None))
