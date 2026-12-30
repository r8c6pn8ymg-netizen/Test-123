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

Seit 27.12.2026 zusaetzlich (ff_modell.py): Fama-French-Regression je Aktie (60 Monate, nur Vergangenheit) mit
erwarteter Rendite und Alpha (Gruppe Faktormodell), DCF-Wert mit den Eigenkapitalkosten daraus (fv_dcf, Gruppe
Fairer Wert), Insider-Kaeufe/-Verkaeufe nach Einreichungsmonat (Gruppe Insider, Monatsdatei von insider.py), zwei
weitere Rangfolgen (Faktormodell; Gradient Boosting, jaehrlich neu nur mit Vergangenheitsdaten gelernt) und ein langer
Rueckblick ab 1990 nur mit Kursdaten. Alle neuen Varianten zaehlen in der Mehrfachtest-Schwelle mit.

Grenzen (stehen auch auf der Seite): Die Firmenliste ist die HEUTIGE Zusammensetzung der Indizes - Firmen, die
zwischenzeitlich pleite gingen, uebernommen oder aus dem Index genommen wurden, fehlen (Survivorship Bias). Das
schoent vor allem die Leerverkaufsseite (die groessten Verlierer fehlen) und die Kaufseite insgesamt. Firmen ausserhalb
der USA rechnen in Heimatwaehrung. Die Checklisten-Punkte sind nur die aus Zahlen pruefbaren Fragen.
"""
from __future__ import annotations

import json
import math
import sys
import time
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

import ff_modell as fm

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
    "fv_dcf":    ("Fairer Wert", -1, "Kurs gegenüber DCF-Wert (Free Cashflow, Kapitalkosten aus Fama-French 5)", "%"),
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
    "ff_er":     ("Faktormodell", +1, "Erwartete Rendite laut Fama-French 5 Faktoren (Eigenkapitalkosten)", "% p. a."),
    "ff_alpha":  ("Faktormodell", +1, "Alpha nach Fama-French 5 (60 Monate) als t-Wert", "t"),
    "ins_netto": ("Insider", +1, "Insider: Käufe minus Verkäufe am Markt, 6 Monate, in ‱ des Börsenwerts", "‱"),
    "ins_saldo": ("Insider", +1, "Insider: Zahl der Käufer minus Zahl der Verkäufer am Markt, 6 Monate", "n"),
}
# Zusatzspalten je Firma und Monat fuer die Anzeige (keine Kennzahlen der Rangfolge)
FF_SPALTEN = ["ff_r2_capm", "ff_r2_ff3", "ff_r2_ff5", "ff_r2a_capm", "ff_r2a_ff3", "ff_r2a_ff5", "ff_beta",
              "ff_alpha_pa", "ff_n", "ff_ist"] + [f"ff_b_{k}" for k in fm.FAKTOREN] + [f"ff_z_{k}" for k in fm.FAKTOREN] + \
    [f"ff_t_{k}" for k in fm.FAKTOREN] + ["dcf"]
INSIDER_MONATE = 6
GRUPPEN = list(dict.fromkeys(g for g, *_ in FAKTOREN.values()))
# Wertschoepfung und Substanz (seit 27.12.2026): nur als einzelne Kennzahlen im Rueckblick getestet, NICHT in den
# Gruppen der Rangfolge (die Top-10-Listen bleiben unveraendert). Finanzfirmen (Banken, Versicherer) ohne EVA und
# Liquidationswert: deren Schulden sind Teil des Geschaefts, nicht der Finanzierung.
WERT_FAKTOREN = {
    "eva_sp": ("Wertschöpfung", +1, "EVA-Spread: Kapitalrendite (ROIC) minus Kapitalkosten (WACC)", "Pp."),
    "tq":     ("Wertschöpfung", -1, "Tobins Q (Börsenwert + Verbindlichkeiten) ÷ Bilanzsumme", "x"),
    "tbv_y":  ("Wertschöpfung", +1, "Substanzwert ÷ Kurs (Eigenkapital ohne Goodwill und immaterielle Werte)", "%"),
    "ncav_y": ("Wertschöpfung", +1, "Liquidationswert nach Graham ÷ Kurs (Umlaufvermögen − alle Schulden und Vorzugskapital)", "%"),
}
# Bilanzqualitaet / Manipulationsrisiko (seit 27.12.2026): im Rueckblick einzeln und als Erweiterung der Gruppe
# "Bilanz-Scores" getestet. Ob sie in die Rangfolge aufgenommen werden, wurde EINMAL vorab nach fester Regel entschieden
# (Lernphase besser UND Pruefphase nicht schlechter, Sharpe Kauf minus Leerverkauf) und steht in BETRUG_IN_RANGFOLGE.
BETRUG_FAKTOREN = {
    "acc":    ("Bilanz-Scores", -1, "Accruals nach Sloan: (Gewinn − operativer Cashflow) ÷ Bilanzsumme", "%"),
    "dscore": ("Bilanz-Scores", -1, "Dechow F-Score (Risiko Bilanzmanipulation, 1 = Durchschnitt)", "x"),
}
BETRUG_IN_RANGFOLGE = False
if BETRUG_IN_RANGFOLGE:
    FAKTOREN.update(BETRUG_FAKTOREN)
ALLE_FAKTOREN = {**FAKTOREN, **WERT_FAKTOREN, **BETRUG_FAKTOREN}
FINANZ_SEKTOR = "Financials"
KD_SPANNE, KD_ERSATZ = (0.01, 0.15), 0.05   # Fremdkapitalkosten = Zinsaufwand / mittlere Finanzschulden, begrenzt
PB_TOLERANZ = 0.25        # Boersenwert / Eigenkapital muss zum KBV der Firmendatei passen (sonst Waehrung/Aktienbasis
PB_PROBE_MONATE = 3       # unklar -> leer); verglichen 3 Monate nach dem Stichtag: Jahresbericht veroeffentlicht, naechster
                          # Quartalsbericht noch nicht, das KBV der Firmendatei rechnet dann mit demselben Eigenkapital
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
    _WERT.clear()
    _WERT_FEHLER.clear()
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
    spaet = {k: _bekannt_ab(m.get(k)) for k in ("roe", "roa", "gm", "om", "nm", "fcf_m", "fscore", "zscore", "mscore", "acc", "dscore",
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
    _ff_spalten(d, x)
    _dcf_spalten(d)
    _insider_spalten(d, x)
    _wert_spalten(d, x)
    return d


# ------------------------------------------------------------------ Fama-French, DCF, Insider je Firma
_FF: dict[str, pd.DataFrame | None] = {}


def ff_faktoren(reg: str) -> pd.DataFrame | None:
    if reg not in _FF:
        try:
            _FF[reg] = fm.faktoren(reg)
        except Exception as e:                   # ohne Faktoren bleibt die Gruppe Faktormodell leer
            print(f"Fama-French-Faktoren {reg} nicht verfuegbar: {type(e).__name__}: {e}", flush=True)
            _FF[reg] = None
    return _FF[reg]


def _ff_spalten(d: pd.DataFrame, x: dict) -> None:
    """Rollende Regression je Monat (nur Renditen bis zu diesem Monat): Bestimmtheitsmass CAPM/FF3/FF5, Betas,
    Alpha und Eigenkapitalkosten. Rendite = Kursrendite + damals bekannte Dividendenrendite / 12, ausserhalb der USA
    in US-Dollar (regionale Faktoren von French sind in US-Dollar)."""
    for k in ["ff_er", "ff_alpha", "ff_reg"] + FF_SPALTEN:
        if k != "dcf":
            d[k] = np.nan
    rg = fm.region(x["t"], us_firma(x))
    f = ff_faktoren(rg[0]) if rg else None
    if f is None:
        return
    r = d["px"] / d["px"].shift(1) - 1
    r = r.where(r.abs() <= MAX_MONATSRENDITE) + d["dy"].shift(1).fillna(0) / 1200
    if rg[2]:
        try:
            fx = fm.fx_monat(rg[2], rg[3]).reindex(d.index)
        except Exception:
            return
        r = (1 + r) * (fx / fx.shift(1)) - 1
    reg = fm.regression(r, f)
    ke = fm.eigenkapitalkosten(reg, f)
    d["ff_reg"] = rg[0]
    d["ff_er"] = ke * 100
    d["ff_alpha"] = reg["alpha_t"]
    d["ff_alpha_pa"] = reg["alpha"] * 1200
    d["ff_beta"] = reg["beta_capm"]
    d["ff_n"] = reg["n"]
    for m in fm.MODELLE:
        d[f"ff_r2_{m}"] = reg[f"r2_{m}"]
        d[f"ff_r2a_{m}"] = reg[f"r2a_{m}"]
    for k in fm.FAKTOREN:
        d[f"ff_b_{k}"] = reg[f"b_{k}"]
        d[f"ff_t_{k}"] = reg[f"t_{k}"]
        d[f"ff_z_{k}"] = reg[f"b_{k}"] * reg[f"mittel_{k}"] * 1200      # Beitrag des Faktors, % p. a., Fenster
    d["ff_ist"] = reg["mittel_y"] * 1200                                 # tatsaechliche Ueberrendite, % p. a., Fenster


def _dcf_spalten(d: pd.DataFrame) -> None:
    """DCF je Monat: Free Cashflow je Aktie = Free-Cashflow-Rendite x Kurs (damals bekannt, gleiche Waehrung wie der
    Kurs), Mittel aus heute, vor 12 und vor 24 Monaten; Wachstum = Umsatzwachstum 3 Jahre (damals bekannt);
    abgezinst mit den Eigenkapitalkosten aus dem Fama-French-Modell. fv_dcf = Kurs / DCF-Wert - 1 (negativ = billig)."""
    fcf = d["fcf_y"] / 100 * d["px"]
    mittel = pd.concat([fcf, fcf.shift(12), fcf.shift(24)], axis=1).mean(axis=1)
    g = d["rev_cagr3"] / 100 if "rev_cagr3" in d else pd.Series(np.nan, index=d.index)
    wert = fm.dcf_wert_vec(mittel.to_numpy(), g.to_numpy(), (d["ff_er"] / 100).to_numpy())
    d["dcf"] = wert
    d["fv_dcf"] = (d["px"] / d["dcf"] - 1) * 100


_WERT: dict = {}      # Ticker -> Jahreswerte EVA/MVA/Q (fuer die Seite), von _wert_spalten gefuellt
_WERT_FEHLER: list = []


def wert_jahre(x: dict, d: pd.DataFrame) -> pd.DataFrame:
    """Je Geschaeftsjahr (Stichtag e, Monat M = Monat von e): Boersenwert = Kurs(M) x Aktien des Jahres;
    WACC = E/(E+D) x ke + D/(E+D) x kd x (1 - Steuersatz) mit ke = Eigenkapitalkosten Fama-French 5 im Monat M
    (nur Renditen bis M), kd = Zinsaufwand / Mittel der Finanzschulden (begrenzt KD_SPANNE, sonst KD_ERSATZ);
    EVA = NOPAT - WACC x investiertes Kapital am Vorjahresende (Stern Stewart); MVA = Boersenwert - Eigenkapital
    (= Marktwert des Kapitals - investiertes Kapital, weil Schulden und Kasse auf beiden Seiten stehen);
    Tobins Q = (Boersenwert + Verbindlichkeiten) / Bilanzsumme (Naeherung nach Chung/Pruitt 1994).
    Boersenwert / Eigenkapital muss zum KBV der Firmendatei passen (PB_TOLERANZ), sonst bleiben MVA, Q und EVA leer."""
    m = x.get("m") or {}
    keys = ("eq", "debt", "cash", "liab", "assets", "nopat", "ic", "roic", "tax_r", "int", "bv_ps", "tbv_ps",
            "ncav_ps", "shares")
    y = pd.DataFrame({k: _jahresreihe(m.get(k)) for k in keys})
    if y.empty or y["eq"].isna().all():
        return pd.DataFrame()
    y = y[~y.index.duplicated(keep="last")].sort_index()
    mon = pd.PeriodIndex(y.index, freq="M")
    px = d["px"].reindex(mon).to_numpy()
    ke = d["ff_er"].reindex(mon).to_numpy() / 100 if "ff_er" in d else np.full(len(y), np.nan)
    pb = _monatsreihe(m.get("pb")).reindex(mon + PB_PROBE_MONATE).to_numpy()
    px_l = d["px"].reindex(mon + PB_PROBE_MONATE).to_numpy()
    y["px"] = px
    y["mcap"] = px * y["shares"]
    # Waehrungsprobe: Boersenwert/Eigenkapital (Kurs nach Veroeffentlichung) gegen das KBV der Firmendatei
    pb_eigen = px_l * y["shares"] / y["eq"].where(y["eq"] > 0)
    passt = ~(np.abs(pb_eigen / pb - 1) > PB_TOLERANZ)        # ohne KBV (z. B. negatives Eigenkapital): keine Probe
    passt &= y["shares"].notna() & np.isfinite(px)
    y["passt"] = passt.astype(float)
    nf = (x.get("s") or "") != FINANZ_SEKTOR                     # kein Finanzunternehmen
    tr = y["tax_r"] / 100
    deb_m = pd.concat([y["debt"], y["debt"].shift(1)], axis=1).mean(axis=1)
    kd = (y["int"] / deb_m.where(deb_m > 0)).where(lambda v: v.between(*KD_SPANNE))
    y["kd_ok"] = kd.notna().astype(float)
    kd = kd.fillna(KD_ERSATZ)
    E, D = y["mcap"], y["debt"].clip(lower=0)   # Finanzschulden unklar (Bilanzposten widerspruechlich) -> kein WACC
    y["ke"] = ke * 100
    y["wacc"] = ((E * ke + D * kd * (1 - tr)) / (E + D)).where((E > 0) & passt) * 100
    ic0 = y["ic"].shift(1).where(lambda v: v > 0)
    if not nf:
        y["wacc"] = np.nan
    y["eva"] = y["nopat"] - y["wacc"] / 100 * ic0
    y["eva_sp"] = y["roic"] - y["wacc"]
    y["mva"] = (y["mcap"] - y["eq"]).where(passt)
    y["q"] = ((y["mcap"] + y["liab"]) / y["assets"].where(y["assets"] > 0)).where(passt)
    if not nf:
        y["ncav_ps"] = np.nan
    return y


def _wert_spalten(d: pd.DataFrame, x: dict) -> None:
    """Monatliche Kennzahlen Wertschoepfung (zeitpunktgenau: Jahreswerte erst VERZOEGERT_MONATE nach dem Stichtag):
    eva_sp, Tobins Q mit heutigem Kurs, Substanz- und Liquidationswert je Aktie / Kurs in %. Speichert die
    Jahreswerte fuer die Seite in _WERT."""
    for k in WERT_FAKTOREN:
        d[k] = np.nan
    try:
        y = wert_jahre(x, d)
    except Exception as e:      # eine fehlerhafte Datei soll den Tageslauf nicht stoppen, wird aber gezaehlt und gemeldet
        _WERT_FEHLER.append(f"{x.get('t')}: {type(e).__name__} {e}")
        y = pd.DataFrame()
    if y.empty:
        return
    _WERT[x["t"]] = y

    def bek(col: str) -> pd.Series:
        s = y[col].dropna()
        if s.empty:
            return pd.Series(np.nan, index=d.index)
        k = _bekannt_ab({"d": [str(i.date()) for i in s.index], "v": s.tolist()})
        return k.reindex(d.index.union(k.index)).ffill(limit=15).reindex(d.index)
    px = d["px"].where(d["px"] > 0)
    d["eva_sp"] = bek("eva_sp")
    sh, liab, assets = bek("shares"), bek("liab"), bek("assets")
    ok = bek("q").notna()                                     # Waehrungsprobe des Jahres bestanden
    d["tq"] = ((px * sh + liab) / assets.where(assets > 0)).where(ok)
    d["tbv_y"] = (bek("tbv_ps") / px * 100).where(ok)
    d["ncav_y"] = (bek("ncav_ps") / px * 100).where(ok)


_INS: dict = {}


def insider_monate() -> dict:
    """Monatssummen der Insider-Geschaefte (von insider.py geschrieben): Ticker -> Tabelle je Monat, dazu die Ticker
    des Universums und der erste Monat. Fehlt die Datei, bleibt die Gruppe Insider leer."""
    if not _INS:
        import data_sources as ds
        _INS.update({"t": {}, "uni": set(), "ab": None})
        for name in ("insider", "insider_us"):
            p = ds.CACHE / "insider" / f"monat_{name}.csv.gz"
            if not p.exists():
                continue
            m = pd.read_csv(p)
            m["monat"] = pd.PeriodIndex(m["monat"], freq="M")
            for t, g in m.groupby("t"):
                _INS["t"].setdefault(t, g.set_index("monat"))
            tp = p.with_name(f"monat_{name}_ticker.json")
            if tp.exists():
                _INS["uni"] |= set(json.loads(tp.read_text()))
            ab = m["monat"].min()
            _INS["ab"] = ab if _INS["ab"] is None else min(ab, _INS["ab"])
    return _INS


def _insider_spalten(d: pd.DataFrame, x: dict) -> None:
    """Je Monat (Einreichungsmonat zaehlt, also damals bekannt): Kaeufe minus Verkaeufe der letzten INSIDER_MONATE
    Monate in Basispunkten (1/10000) des Boersenwerts, und Zahl der Kaeufer minus Zahl der Verkaeufer (Summe der
    monatlich verschiedenen Personen). US-Firmen im Insider-Universum ohne Geschaeft zaehlen als 0."""
    d["ins_netto"], d["ins_saldo"] = np.nan, np.nan
    ins = insider_monate()
    if ins["ab"] is None or not us_firma(x):
        return
    t = x["t"]
    if t not in ins["t"] and t not in ins["uni"]:
        return
    g = ins["t"].get(t)
    cols = ["wert_P", "wert_S", "n_P", "n_S"]
    m = (g.reindex(columns=cols) if g is not None else pd.DataFrame(columns=cols)).reindex(d.index).fillna(0.0)
    roll = m.rolling(INSIDER_MONATE, min_periods=1).sum()
    gilt = d.index >= ins["ab"] + (INSIDER_MONATE - 1)
    mcap = d["mcap"].where(d["mcap"] > 0) * 1e9
    d["ins_netto"] = ((roll["wert_P"] - roll["wert_S"]) / mcap * 1e4).where(gilt)
    d["ins_saldo"] = (roll["n_P"] - roll["n_S"]).where(gilt)


# ------------------------------------------------------------------ Rangfolgen und Rueckblick
def raenge(panel: pd.DataFrame, faktoren: list[str], branche: bool = False) -> pd.DataFrame:
    """Perzentil je Monat (0 = schlechtester, 1 = bester Wert, Richtung beachtet); Monate mit zu wenigen Werten leer.
    branche=True: Vergleich nur innerhalb der Branche (Peer Group) im selben Monat, mind. MIN_BRANCHE Firmen mit Wert."""
    out = pd.DataFrame(index=panel.index)
    g = panel.groupby("monat")
    gb = panel.groupby(["monat", "sek"]) if branche else g
    for f in faktoren:
        sgn = ALLE_FAKTOREN[f][1]
        n = g[f].transform("count")
        rk = gb[f].rank(pct=True, ascending=sgn > 0)
        ok = n >= MIN_FIRMEN
        if branche:
            ok &= gb[f].transform("count") >= MIN_BRANCHE
        out[f] = rk.where(ok)
    return out


def gruppen_score(rk: pd.DataFrame, gruppen: list[str], faktoren: dict | None = None) -> pd.Series:
    """Mittel der Gruppenwerte (je Gruppe Mittel der verfuegbaren Kennzahl-Perzentile, mind. die Haelfte vorhanden);
    gewertet wird eine Firma, wenn mindestens MIN_GRUPPEN_ANTEIL der gewaehlten Gruppen einen Wert haben."""
    teile = []
    for g in gruppen:
        fs = [f for f, v in (faktoren or FAKTOREN).items() if v[0] == g and f in rk]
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


def bewerte(pf: pd.DataFrame, lern_ende: str | None = None) -> dict:
    if pf.empty:
        return {}
    ende = pd.Period(lern_ende or LERN_ENDE, "M")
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
    modelle = {"Faktormodell (DCF + erwartete Rendite + Alpha)": bewerte(portfolio(p, ff_rang_score(rk))),
               "Gradient Boosting (alle Kennzahlen)": bewerte(portfolio(p, ml_score(p, rk, fk)))}
    lang = rueckblick_lang(panel)
    wk = [f for f in WERT_FAKTOREN if f in p and p[f].notna().any()]
    rkw = raenge(p, wk)
    wert = {f: bewerte(portfolio(p, rkw[f])) for f in wk}
    # Bilanzqualitaet: einzeln und als Erweiterung der Gruppe Bilanz-Scores in der Gesamt-Rangfolge (mit / ohne)
    bk = [f for f in BETRUG_FAKTOREN if f in p and p[f].notna().any()]
    rkb2 = pd.concat([rk, raenge(p, [f for f in bk if f not in rk])], axis=1)
    betrug = {f: bewerte(portfolio(p, rkb2[f])) for f in bk}
    alle = {**{f: v for f, v in FAKTOREN.items() if f not in BETRUG_FAKTOREN}, **BETRUG_FAKTOREN}
    ohne = {f: v for f, v in FAKTOREN.items() if f not in BETRUG_FAKTOREN}
    betrug_vergleich = {"mit": bewerte(portfolio(p, gruppen_score(rkb2, list(GRUPPEN), alle))),
                        "ohne": bewerte(portfolio(p, gruppen_score(rkb2, list(GRUPPEN), ohne))),
                        "in_rangfolge": BETRUG_IN_RANGFOLGE} if bk else None
    varianten = (len(einzel) + len(kombis) + len(regeln) + len(branche) + len(modelle) + len(lang["varianten"]) + len(wert)
                 + len(betrug) + (1 if bk else 0))
    from scipy.stats import norm
    schwelle = float(norm.ppf(1 - 0.05 / (2 * varianten)))
    # Auswahl NUR nach der Lernphase (Sharpe Long-Short netto); die Pruefphase entscheidet nichts
    def lern_sharpe(v):
        return (v.get("lern", {}).get("ls", {}) or {}).get("sharpe") or -9
    beste = max(kombis, key=lambda k: lern_sharpe(kombis[k]))

    def belastbar(v):          # Pruefphase: Long-Short oder Kauf-minus-Markt ueber der Mehrfachtest-Schwelle
        pr = v.get("pruef", {})
        return any(((pr.get(k) or {}).get("t") or 0) > schwelle for k in ("ls", "long_minus_markt"))
    belastbare = [k for grp in (einzel, kombis, regeln, modelle, wert, betrug) for k, v in grp.items() if belastbar(v)]
    belastbare += ["Branche: " + k for k, v in branche.items() if belastbar(v)]
    belastbare += ["Lang ab 1990: " + k for k, v in lang["varianten"].items() if belastbar(v)]
    return {"einzel": einzel, "kombis": kombis, "regeln": regeln, "branche": branche, "modelle": modelle, "wert": wert,
            "betrug": betrug, "betrug_vergleich": betrug_vergleich,
            "lang": lang, "ff_aktien": ff_zusammenfassung(p), "ff_portfolios": _portfolio_tests(),
            "wertpapierlinie": wertpapierlinie(panel),
            "varianten": varianten,
            "schwelle_t": round(schwelle, 2), "auswahl": beste, "gesamt": " + ".join(GRUPPEN),
            "belastbar": belastbare, "lern_ende": LERN_ENDE, "start": START, "groesste": GROESSTE_JE_MONAT,
            "firmen_je_monat": int(p.groupby("monat")["t"].count().median())}


# ------------------------------------------------------------------ Faktormodell, Gradient Boosting, langer Rueckblick
FF_RANG = ["fv_dcf", "ff_er", "ff_alpha"]          # Rangfolge "Faktormodell": Mittel dieser Perzentile (mind. 2)
LANG_START, LANG_LERN_ENDE = "1990-01", "2007-12"   # langer Rueckblick nur mit Kursen (Faktormodell, Momentum)
LANG_FAKTOREN = ["ff_er", "ff_alpha", "mom"]
ML_MIN_MONATE = 36                                 # Gradient Boosting: erst ab 3 Jahren Lerndaten
ML_PARAM = {"max_iter": 200, "learning_rate": 0.05, "max_leaf_nodes": 15, "min_samples_leaf": 200,
            "l2_regularization": 1.0, "random_state": 0}   # fest vorab gewaehlt, nicht optimiert
_ML: dict = {}


def ff_rang_score(rk: pd.DataFrame) -> pd.Series:
    sp = [f for f in FF_RANG if f in rk]
    if not sp:
        return pd.Series(np.nan, index=rk.index)
    return rk[sp].mean(axis=1).where(rk[sp].notna().sum(axis=1) >= 2)


def ml_score(p: pd.DataFrame, rk: pd.DataFrame, fk: list[str]) -> pd.Series:
    """Gradient Boosting (sklearn HistGradientBoostingRegressor) auf die Perzentile aller Kennzahlen; Ziel = Rang der
    Rendite des Folgemonats im selben Monat. Jedes Jahr neu gelernt NUR mit Monaten, deren Folgerendite zu Jahresbeginn
    bekannt war (bis November des Vorjahres), dann fuer die 12 Monate des Jahres vorhergesagt (Walk-forward).
    Das zuletzt gelernte Modell (alle bekannten Monate) bleibt fuer die heutige Einordnung in _ML."""
    from sklearn.ensemble import HistGradientBoostingRegressor
    y = p.groupby("monat")["ret"].rank(pct=True) - 0.5
    X = rk[fk].to_numpy()
    mon = p["monat"]
    jahr = mon.dt.year
    out = pd.Series(np.nan, index=p.index)
    def spalten(tr: np.ndarray) -> list[int]:     # Kennzahlen ohne Werte in den Lerndaten (z. B. Insider vor 2006) weglassen
        return [i for i in range(X.shape[1]) if np.isfinite(X[tr, i]).sum() >= 1000]

    for j in sorted(jahr.unique()):
        tr = ((mon <= pd.Period(f"{j - 1}-11", "M")) & y.notna()).to_numpy()
        if mon[tr].nunique() < ML_MIN_MONATE:
            continue
        sp = spalten(tr)
        mdl = HistGradientBoostingRegressor(**ML_PARAM).fit(X[tr][:, sp], y[tr])
        sel = (jahr == j).to_numpy()
        out[sel] = mdl.predict(X[sel][:, sp])
    tr = y.notna().to_numpy()
    if mon[tr].nunique() >= ML_MIN_MONATE:
        sp = spalten(tr)
        _ML["modell"] = HistGradientBoostingRegressor(**ML_PARAM).fit(X[tr][:, sp], y[tr])
        _ML["fk"], _ML["bis"] = [fk[i] for i in sp], str(mon[tr].max())
    return out


def ff_zusammenfassung(p: pd.DataFrame) -> dict:
    """Wie viel erklaeren CAPM, FF3 und FF5 von den Monatsrenditen einzelner Aktien (Median des R² ueber die Aktien,
    zuletzt und im Mittel aller Monate), und wie oft ist das Alpha |t| > 2 (zufaellig erwartet: rund 5 %)."""
    q = p[p["ff_n"] >= fm.MIN_MONATE]
    if q.empty:
        return {}
    letzter = q["monat"].max()
    jetzt = q[q["monat"] == letzter]

    def med(x: pd.DataFrame) -> dict:
        return {m: round(float(x[f"ff_r2_{m}"].median()), 3) for m in fm.MODELLE} | \
               {f"{m}_adj": round(float(x[f"ff_r2a_{m}"].median()), 3) for m in fm.MODELLE}
    zeit = q.groupby("monat")[[f"ff_r2_{m}" for m in fm.MODELLE]].median().mean()
    return {"monat": str(letzter), "n": int(len(jetzt)), "jetzt": med(jetzt),
            "mittel_monate": {m: round(float(zeit[f"ff_r2_{m}"]), 3) for m in fm.MODELLE},
            "alpha_sig": round(float((jetzt["ff_alpha"].abs() > 2).mean()) * 100, 1),
            "alpha_sig_pos": round(float((jetzt["ff_alpha"] > 2).mean()) * 100, 1)}


def rueckblick_lang(panel: pd.DataFrame) -> dict:
    """Langer Rueckblick ab LANG_START nur mit Kennzahlen aus Kursen (Fama-French-Erwartungsrendite, Alpha, Momentum):
    alle US-Firmen mit Kursen. ACHTUNG Survivorship Bias: vor 2010 nur Firmen, die heute noch gelistet sind."""
    p = panel[(panel["monat"] >= pd.Period(LANG_START, "M")) & panel["us"]].reset_index(drop=True)
    fk = [f for f in LANG_FAKTOREN if f in p]
    rk = raenge(p, fk)
    out = {f: bewerte(portfolio(p, rk[f]), LANG_LERN_ENDE) for f in fk}
    sp = [f for f in ("ff_er", "ff_alpha") if f in rk]
    out["Faktormodell"] = bewerte(portfolio(p, rk[sp].mean(axis=1).where(rk[sp].notna().all(axis=1))), LANG_LERN_ENDE)
    return {"varianten": out, "start": LANG_START, "lern_ende": LANG_LERN_ENDE,
            "firmen_je_monat": int(p.dropna(subset=["ff_er"]).groupby("monat")["t"].count().median()) if len(p) else 0}


WPL_GRUPPEN = 5
WPL_PERIODEN = (("1990–2009", "1990-01", "2009-12"), ("2010–heute", "2010-01", None), ("1990–heute", "1990-01", None))


def wertpapierlinie(panel: pd.DataFrame) -> dict | None:
    """Test der Wertpapierlinie (CAPM) mit US-Aktien: jeden Monat Beta aus den 60 Monaten davor (ff_beta, nur
    Vergangenheit), dann Rendite im Folgemonat. (a) Fuenf Beta-Gruppen: mittleres Beta und mittlere Ueberrendite
    (% p. a.) gegen die Vorhersage Beta x Marktpraemie; (b) Fama-MacBeth: je Monat Querschnitts-Regression der
    Ueberrendite auf Beta, Mittel der Steigungen gegen die Marktpraemie (CAPM: gleich, Achsenabschnitt 0). Literatur:
    Black/Jensen/Scholes (1972), Fama/MacBeth (1973), Frazzini/Pedersen (2014): Linie flacher als vom CAPM erwartet.
    ACHTUNG Survivorship Bias vor 2010 (nur heute gelistete Firmen); ab 2010 nur die damals groessten (wie Rueckblick)."""
    f = ff_faktoren("us")
    if f is None or "ff_beta" not in panel:
        return None
    q = panel[panel["us"] & panel["ff_beta"].notna() & panel["ret"].notna() & (panel["ff_n"] >= fm.MIN_MONATE)]
    q = q[["monat", "t", "ff_beta", "ret", "mcap"]].copy()
    nxt = q["monat"] + 1                                          # ret = Rendite von Monat m nach m+1
    q["rf"] = nxt.map(f["RF"])
    q["mkt"] = nxt.map(f["Mkt-RF"])
    q = q.dropna(subset=["rf", "mkt"])
    q["ex"] = q["ret"] - q["rf"]
    if q.empty:
        return None
    gross = q[q["monat"] >= pd.Period(START, "M")]
    rang = gross.groupby("monat")["mcap"].rank(ascending=False)
    q = pd.concat([q[q["monat"] < pd.Period(START, "M")], gross[rang <= GROESSTE_JE_MONAT]])
    out = {}
    for name, von, bis in WPL_PERIODEN:
        z = q[(q["monat"] >= pd.Period(von, "M")) & ((q["monat"] <= pd.Period(bis, "M")) if bis else True)]
        n_m = z.groupby("monat")["t"].transform("count")
        z = z[n_m >= MIN_FIRMEN].copy()
        if z.empty:
            continue
        z["g"] = z.groupby("monat")["ff_beta"].transform(lambda b: pd.qcut(b.rank(method="first"), WPL_GRUPPEN, labels=False))
        mon = z.groupby(["monat", "g"]).agg(beta=("ff_beta", "mean"), ex=("ex", "mean"))
        mkt = z.groupby("monat")["mkt"].first()
        grp = mon.groupby("g").mean()
        rows = []
        for g, r in grp.iterrows():
            s_ex = mon.xs(g, level="g")["ex"]
            rows.append({"beta": round(float(r["beta"]), 3), "rendite": round(float(r["ex"]) * 1200, 2),
                         "capm": round(float(r["beta"] * mkt.mean()) * 1200, 2),
                         "t": round(float(s_ex.mean() / (s_ex.std() / math.sqrt(len(s_ex)))), 2)})

        def fmb(g: pd.DataFrame) -> pd.Series:
            x, y = g["ff_beta"], g["ex"]
            b = ((x - x.mean()) * (y - y.mean())).sum() / ((x - x.mean()) ** 2).sum()
            return pd.Series({"b": b, "a": y.mean() - b * x.mean()})
        fm_ = z.groupby("monat")[["ff_beta", "ex"]].apply(fmb)
        d = fm_["b"] - mkt.reindex(fm_.index)
        tt = lambda s: round(float(s.mean() / (s.std() / math.sqrt(len(s)))), 2)   # noqa: E731
        out[name] = {"von": str(z["monat"].min()), "bis": str(z["monat"].max()), "monate": int(z["monat"].nunique()),
                     "firmen_je_monat": int(z.groupby("monat")["t"].count().median()), "gruppen": rows,
                     "steigung": round(float(fm_["b"].mean()) * 1200, 2), "steigung_t": tt(fm_["b"]),
                     "markt": round(float(mkt.mean()) * 1200, 2), "markt_t": tt(mkt),
                     "diff_t": tt(d), "achse": round(float(fm_["a"].mean()) * 1200, 2), "achse_t": tt(fm_["a"])}
    return out or None


def _portfolio_tests() -> dict | None:
    try:
        return fm.portfolio_tests()
    except Exception as e:
        print(f"Fama-French-Testportfolios nicht verfuegbar: {type(e).__name__}: {e}", flush=True)
        return None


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
def wert_ausgabe(panel: pd.DataFrame) -> dict:
    """Fuer die Seite je Firma: Jahreswerte (j = Geschaeftsjahresende) und heute (juengster Monat, Kurs von heute,
    zuletzt bekannte Bilanz) mit Perzentil unter allen Firmen desselben Monats (p: 0 = niedrigster, 100 = hoechster
    Wert). Einheiten: Mrd. in Berichtswaehrung, je Aktie in Kurswaehrung, Prozent."""
    letzter = panel["monat"].max()
    p = panel[panel["monat"] == letzter].set_index("t")
    def r(v, n=3):
        return None if v is None or not np.isfinite(v) else round(float(v), n)
    jetzt_p = {k: p[k].rank(pct=True) * 100 for k in WERT_FAKTOREN if k in p}
    jahres = ("eva", "mva", "q", "wacc", "ke", "roic", "eva_sp", "nopat", "ic", "eq", "bv_ps", "tbv_ps", "ncav_ps", "px")
    if _WERT_FEHLER:
        print(f"  ! Wertschoepfung (EVA/MVA): {len(_WERT_FEHLER)} Firmen mit Rechenfehler, z. B. {_WERT_FEHLER[0]}")
    out = {}
    for t, y in _WERT.items():
        if t not in p.index:
            continue
        y = y[y[["eq", "px"]].notna().all(axis=1)].tail(20)
        if y.empty:
            continue
        row = p.loc[t]
        if isinstance(row, pd.DataFrame):
            row = row.iloc[-1]
        # Kurs nur zeigen, wenn Kurs- und Berichtswaehrung zusammenpassen (sonst Vergleich je Aktie sinnlos, z. B. ADR)
        y = y.assign(px=y["px"].where(y["passt"] > 0))
        jt = {k: r(row.get(k), 4) for k in WERT_FAKTOREN} | {"px": r(row.get("px"), 4) if y["passt"].iloc[-1] > 0 else None}
        jt["p"] = {k: (round(float(v.get(t))) if pd.notna(v.get(t)) else None) for k, v in jetzt_p.items()}
        out[t] = {"j": [str(i.date()) for i in y.index], **{k: [r(v) for v in y[k]] for k in jahres if k in y},
                  "kd_ok": [int(v) if pd.notna(v) else None for v in y["kd_ok"]],
                  "jetzt": jt, "fin": bool(row.get("sek") == FINANZ_SEKTOR)}
    return out


# 10-jaehrige Staatsanleihe je Kurswaehrung (FRED; USD taeglich, sonst OECD-Monatswerte) als risikoloser Zins der
# Diskontierungsmodelle; HKD (an den US-Dollar gebunden) mit der US-Rendite
RF_REIHE = {"USD": "DGS10", "EUR": "IRLTLT01DEM156N", "GBP": "IRLTLT01GBM156N", "CHF": "IRLTLT01CHM156N",
            "JPY": "IRLTLT01JPM156N", "SEK": "IRLTLT01SEM156N", "DKK": "IRLTLT01DKM156N", "NOK": "IRLTLT01NOM156N",
            "HKD": "DGS10"}
_RF: dict = {}


def risikoloser_zins(cur: str) -> tuple[float, str, str] | None:
    """(Rendite %, Datum, FRED-Reihe) der juengsten Beobachtung oder None."""
    sid = RF_REIHE.get(cur)
    if not sid:
        return None
    if sid not in _RF:
        try:
            import data_sources as ds
            s = ds.fred(sid).dropna()
            _RF[sid] = (float(s.iloc[-1]), str(s.index[-1].date()), sid) if len(s) else None
        except Exception as e:
            print(f"  ! risikoloser Zins {sid} nicht verfuegbar: {type(e).__name__}")
            _RF[sid] = None
    return _RF[sid]


def bewertung_eingaben(x: dict, row: pd.Series, y: pd.DataFrame, rf: tuple | None = None) -> dict | None:
    """Eingaben der Diskontierungsmodelle (bewertung.modelle) aus dem juengsten Geschaeftsjahr der Firmendatei und dem
    Kurs von heute. Mrd. in Berichtswaehrung, je Aktie in Kurswaehrung (nur wenn beide passen, Waehrungsprobe wie EVA).
    FCFF-Basis = NOPAT des letzten Jahres x (1 - Reinvestitionsquote); Reinvestitionsquote = Summe (NOPAT - FCFF) /
    Summe NOPAT der letzten bis zu 3 Jahre mit FCFF (glaettet schwankende Investitionen und Working Capital), mindestens 0.
    Wachstum Phase 1 = Mittel aus Umsatzwachstum 3 Jahre p. a. und fundamentalem Wachstum (Reinvestitionsquote x ROIC),
    begrenzt auf bewertung.G_SPANNE. Dividendenwachstum = Wachstum der Dividende je Aktie p. a. (bis zu 5 Jahre).
    Banken und Versicherungen ohne operatives Ergebnis: Stichtag = letzter Buchwert, nur Netto-Verfahren."""
    import bewertung as bw
    m = x.get("m") or {}
    if y.empty or not (y["passt"].iloc[-1] > 0):
        return None
    rg = fm.region(x["t"], us_firma(x))
    if rf is None:     # sonst vorgegeben (Rueckblick: Zins des damaligen Monats)
        rf = risikoloser_zins(rg[1]) if rg else None
    js = {k: _jahresreihe(m.get(k)) for k in ("nopat", "fcff", "fcf", "da", "capex", "nwc", "rev", "shares", "debt",
                                               "cash", "sec", "nci", "pref", "int", "tax_r", "ebit", "dps", "payout",
                                               "roe", "roic", "bv_ps", "lease", "pens")}
    nop = js["nopat"].dropna()
    basis = nop if len(nop) else js["bv_ps"].dropna()        # Banken ohne operatives Ergebnis: nur Netto-Verfahren
    if basis.empty:
        return None
    e = basis.index[-1]
    def am(k):          # Wert zum letzten Geschaeftsjahresende (sonst keiner - keine Mischung verschiedener Stichtage)
        s = js[k]
        return float(s.loc[e]) if e in s.index and pd.notna(s.loc[e]) else None
    def zuletzt(k):     # juengster Wert bis zum Stichtag, hoechstens ein Geschaeftsjahr aelter
        s = js[k].loc[:e].dropna()
        return float(s.iloc[-1]) if len(s) and (e - s.index[-1]).days <= 400 else None
    f3 = pd.concat([js["nopat"], js["fcff"]], axis=1, keys=["n", "f"]).dropna().loc[:e].tail(3)
    rr = None
    if len(f3) and f3["n"].sum() > 0:
        rr = max(float((f3["n"] - f3["f"]).sum() / f3["n"].sum()), 0.0)
    nopat0 = float(nop.iloc[-1]) if len(nop) else None
    fcff0 = nopat0 * (1 - rr) if rr is not None and nopat0 is not None else None
    dps = js["dps"].loc[:e].dropna()
    g_div = None          # Dividendenwachstum je Aktie p. a. ueber bis zu 5 Jahre (mindestens 3)
    if len(dps) >= 4 and dps.iloc[-1] > 0:
        a = dps.iloc[-6:] if len(dps) >= 6 else dps
        jahre = (a.index[-1] - a.index[0]).days / 365.25
        if a.iloc[0] > 0 and jahre >= 2.7:
            g_div = ((a.iloc[-1] / a.iloc[0]) ** (1 / jahre) - 1) * 100
    rev = js["rev"].dropna()
    g_rev = None
    if len(rev) >= 4 and rev.iloc[-1] > 0 and rev.iloc[-4] > 0 and 2.7 * 365 <= (rev.index[-1] - rev.index[-4]).days <= 3.3 * 365:
        g_rev = ((rev.iloc[-1] / rev.iloc[-4]) ** (1 / 3) - 1) * 100
    roic = zuletzt("roic")
    g_fund = rr * roic if rr is not None and roic is not None else None
    gs = [g for g in (g_rev, g_fund) if g is not None and math.isfinite(g)]
    g1 = float(np.clip(np.mean(gs), *bw.G_SPANNE)) if gs else None
    debt = am("debt")
    dm = js["debt"].loc[:e].tail(2).mean() if len(js["debt"].loc[:e]) else None
    intr = am("int")
    kd_ist = intr / dm * 100 if intr is not None and dm is not None and dm > 0 else None
    pe = _monatsreihe(m.get("pe")).dropna()
    fpe = _jahresreihe(m.get("fpe")).dropna()
    px = float(row["px"]) if pd.notna(row.get("px")) and row["px"] > 0 else None
    B = {"px": px, "sh": am("shares"), "debt": debt, "cash": am("cash"), "sec": am("sec"), "nci": am("nci"),
         "pref": am("pref"), "nopat": nopat0, "ebit": am("ebit"), "int": intr, "kd_ist": kd_ist, "tax": am("tax_r"),
         "roic": roic, "rr": rr * 100 if rr is not None else None, "fcff0": fcff0, "g_rev": g_rev, "g_fund": g_fund,
         "g1": g1, "rf": rf[0] if rf else None, "beta_roh": float(row["ff_beta"]) if pd.notna(row.get("ff_beta")) else None,
         "ke_ff": float(row["ff_er"]) if pd.notna(row.get("ff_er")) else None, "dps": am("dps"), "g_div": g_div,
         "payout": am("payout"), "roe": zuletzt("roe"), "bv": am("bv_ps"),
         "pe": float(pe.iloc[-1]) if len(pe) else None, "fpe": float(fpe.iloc[-1]) if len(fpe) else None,
         "fin": bool(row.get("sek") == FINANZ_SEKTOR), "fy": str(e.date()), "cur": rg[1] if rg else None,
         "rf_d": rf[1] if rf else None, "rf_q": rf[2] if rf else None,
         "lease": zuletzt("lease"), "pens": zuletzt("pens"),
         "ff_b": {k: float(row[f"ff_b_{k}"]) for k in fm.FAKTOREN if pd.notna(row.get(f"ff_b_{k}"))} or None,
         "ff_t": {k: float(row[f"ff_t_{k}"]) for k in fm.FAKTOREN if pd.notna(row.get(f"ff_t_{k}"))} or None,
         "ff_reg": row.get("ff_reg") if isinstance(row.get("ff_reg"), str) else (rg[0] if rg else None),
         "sek": row.get("sek")}
    return B


# Marktpraemie je Markt: Index, dessen Firmen die Praemie liefern, und Waehrung des risikolosen Zinses
PRAEMIE_INDEX = {"SPX": "USD", "DAX": "EUR", "SX5E": "EUR", "N225": "JPY", "HSI": "HKD"}
PRAEMIE_G1 = (-10.0, 25.0)   # Gewinnwachstum der Indexfirmen in den naechsten 12 Monaten laut Analysten, % (Grenzen)
_PRAEMIEN: dict = {}


def _jahre_bis_fpe(x: dict) -> float | None:
    """Jahre vom Stichtag des 12-Monats-Gewinns (KGV) bis zum Ende des Geschaeftsjahrs, fuer das das erwartete KGV gilt
    (Yahoo '+1y' = zwei Geschaeftsjahre nach dem letzten Jahresabschluss)."""
    d, fy = ((x.get("meta") or {}).get("pe") or {}).get("d"), x.get("fy")
    if not d or not fy:
        return None
    h = ((pd.Timestamp(fy) + pd.DateOffset(years=2)) - pd.Timestamp(d)).days / 365.25
    return h if 0.5 <= h <= 3 else None


def marktpraemien(firmen: list[dict]) -> dict:
    """Implizite Marktrisikopraemie je Index aus den Kursen von heute (bewertung.marktpraemie): Free-Cashflow-Rendite
    des Index = boersenwertgewichtetes Mittel der Free-Cashflow-Renditen (ohne Banken und Versicherungen),
    Wachstum im ersten Jahr = erwartetes Gewinnwachstum der naechsten 12 Monate laut Analysten (Summe der Gewinne zum
    erwarteten KGV / Summe zum KGV der letzten 12 Monate - 1, begrenzt), dann 9 Jahre Uebergang und ewige Rente."""
    import bewertung as bw
    out = {}
    for ix, cur in PRAEMIE_INDEX.items():
        w = y = e0 = e1 = hs = wh = 0.0
        n = 0
        for x in firmen:
            if ix not in (x.get("x") or []) or x.get("s") == FINANZ_SEKTOR or not (x.get("mcap") or 0) > 0:
                continue
            m = x.get("m") or {}
            fy, pe, fpe = (_monatsreihe(m.get(k)).dropna() if k != "fpe" else _jahresreihe(m.get(k)).dropna()
                           for k in ("fcf_y", "pe", "fpe"))
            if not len(fy):
                continue
            mc = float(x["mcap"])
            w += mc
            y += mc * float(fy.iloc[-1])
            n += 1
            h = _jahre_bis_fpe(x)
            if len(pe) and len(fpe) and pe.iloc[-1] > 0 and fpe.iloc[-1] > 0 and h:
                e0 += mc / float(pe.iloc[-1])
                e1 += mc / float(fpe.iloc[-1])
                hs += mc * h
                wh += mc
        rf = risikoloser_zins(cur)
        if n < 10 or not w or not rf:
            continue
        fcf_r = y / w
        # erwartetes KGV = naechstes Geschaeftsjahr nach dem laufenden ('+1y'), bis zu 2 Jahre nach dem letzten
        # 12-Monats-Gewinn -> Wachstum auf ein Jahr umrechnen (Jahre = boersenwertgewichteter Abstand)
        hj = hs / wh if wh else None
        g1 = float(np.clip(((e1 / e0) ** (1 / hj) - 1) * 100, *PRAEMIE_G1)) if e0 > 0 and hj else bw.G_EWIG
        erp = bw.marktpraemie(fcf_r, g1, rf[0])
        out[ix] = {"erp": round(erp, 2) if erp is not None else None, "fcf_r": round(fcf_r, 2), "g1": round(g1, 1), "jahre": round(hj, 2) if hj else None,
                   "rf": rf[0], "n": n, "cur": cur}
    return out


DAMODARAN = "https://pages.stern.nyu.edu/~adamodar"
DAMODARAN_ERP = DAMODARAN + "/pc/implprem/ERPbymonth.xlsx"                         # monatlich, S&P 500
DAMODARAN_LAND = DAMODARAN + "/New_Home_Page/datafile/ctryprem.html"               # jaehrlich (Januar), Laender
# Endung des Tickers -> Land (Schreibweise wie bei Damodaran); ohne Endung: USA
LAND_ENDUNG = {"": "United States", "DE": "Germany", "PA": "France", "L": "United Kingdom", "MI": "Italy", "MC": "Spain",
               "AS": "Netherlands", "SW": "Switzerland", "ST": "Sweden", "CO": "Denmark", "OL": "Norway", "HE": "Finland",
               "BR": "Belgium", "VI": "Austria", "LS": "Portugal", "IR": "Ireland", "WA": "Poland", "AT": "Greece",
               "T": "Japan", "HK": "Hong Kong"}
_DAMO: dict = {}


def damodaran() -> dict:
    """Marktrisikopraemie nach Damodaran (NYU Stern): implizite Praemie des S&P 500 zum Monatsanfang (Datei
    ERPbymonth.xlsx, Spalte "ERP (T12m)", Invers-DCF mit Dividenden und Rueckkaeufen der letzten 12 Monate, 5 Jahre
    Analystenwachstum, dann Wachstum = risikoloser Zins) und Laenderaufschlag je Land (ctryprem.html, Spalte "Country
    Risk Premium": Ausfallaufschlag aus dem Moody's-Rating x Schwankung Aktien/Anleihen). Zwischenspeicher 7 bzw. 30
    Tage; ist die Seite nicht erreichbar, gilt der gespeicherte Stand. Rueckgabe {} wenn nichts vorliegt."""
    if _DAMO:
        return _DAMO
    import io

    import data_sources as ds
    h = {"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"}
    try:
        x = pd.read_excel(io.BytesIO(ds._cached("damodaran_erp_monat.xlsx", DAMODARAN_ERP, False, 24 * 7, h)),
                          sheet_name="Historical ERP")
        x = x[pd.to_datetime(x.iloc[:, 0], errors="coerce").notna()]
        sp = next(c for c in x.columns if str(c).strip() == "ERP (T12m)")
        v = pd.to_numeric(x[sp], errors="coerce")
        i = v.last_valid_index()
        _DAMO.update(erp_us=round(float(v[i]) * 100, 2), monat=str(pd.Timestamp(x.loc[i].iloc[0]).date()))
    except Exception as e:
        _WERT_FEHLER.append(f"Damodaran-Praemie: {type(e).__name__} {e}")
    try:
        path = ds.CACHE / "damodaran_laender.html"     # HTML-Seite: eigener Zwischenspeicher (ds._cached nimmt kein HTML)
        if not path.exists() or time.time() - path.stat().st_mtime > 30 * 86400:
            try:
                neu = ds._download(DAMODARAN_LAND, headers=h)
                if b"Country Risk" not in neu:
                    raise ValueError("Laendertabelle fehlt")
                ds._write(path, neu)
            except Exception as e:
                if not path.exists():
                    raise
                ds.note_fallback(path, e)
        raw = path.read_bytes()
        T = max(pd.read_html(io.StringIO(raw.decode("latin-1"))), key=lambda t: t.size)
        crp = {}
        for _, r in T.iterrows():
            land, wert = str(r.iloc[0]).strip(), str(r.iloc[3]).strip()
            if wert.endswith("%"):
                try:
                    crp[land] = float(wert.rstrip("%"))
                except ValueError:
                    pass
        import re
        st = re.search(r"updated:?\s*([A-Z][a-z]+ \d{1,2}, \d{4})", raw.decode("latin-1"))
        if len(crp) > 100 and "United States" in crp:
            _DAMO.update(crp=crp, stand_land=st.group(1) if st else None)
    except Exception as e:
        _WERT_FEHLER.append(f"Damodaran-Laender: {type(e).__name__} {e}")
    return _DAMO


def land_fuer(t: str) -> str | None:
    """Land der Boerse nach der Endung des Tickers (z. B. SAP.DE -> Germany)."""
    return LAND_ENDUNG.get(t.rsplit(".", 1)[1] if "." in t else "")


def markt_fuer(t: str, cur: str | None, x: dict) -> str | None:
    """Index, dessen Marktpraemie fuer die Firma gilt: deutsche Firmen DAX, uebriger Euroraum und andere europaeische
    Waehrungen Euro Stoxx 50 (Naeherung), USA S&P 500, Japan Nikkei 225, Hongkong Hang Seng."""
    if t.endswith(".DE") or "DAX" in (x.get("x") or []):
        return "DAX"
    return {"USD": "SPX", "EUR": "SX5E", "JPY": "N225", "HKD": "HSI"}.get(cur or "", "SX5E" if cur else None)


def branchen_betas(BB: dict) -> dict:
    """Median der Betas ohne Verschuldung je Branche (mindestens 5 Firmen); Banken/Versicherungen: Median der Betas."""
    import bewertung as bw
    je: dict = {}
    for B in BB.values():
        if not bw.ok(B.get("beta_roh")) or not B.get("sek"):
            continue
        mc = B["px"] * B["sh"] if bw.ok(B.get("px"), B.get("sh")) else None
        t = B["tax"] if bw.ok(B.get("tax")) else bw.STEUER_ERSATZ
        bu = B["beta_roh"] if B.get("fin") else bw.beta_unlevered(B["beta_roh"], bw.schulden(B), mc, t) if mc else None
        if bu is not None:
            je.setdefault(B["sek"], []).append(bu)
    return {k: (float(np.median(v)), len(v)) for k, v in je.items() if len(v) >= 5}


def bewertung_ausgabe(panel: pd.DataFrame, firmen: list[dict], haupt: list[dict] | None = None) -> dict:
    """Je Firma die Diskontierungsmodelle (bewertung.py) fuer die Seite: Eingaben (in), Jahrestabelle FCFF gegenueber
    gemeldetem Free Cashflow (j) und Ergebnisse. Nur Anzeige - geht nicht in Rangfolge oder Rueckblick ein.
    haupt: Firmen der 7 Indizes fuer die Marktpraemien (Standard: firmen)."""
    import bewertung as bw
    letzter = panel["monat"].max()
    p = panel[panel["monat"] == letzter].drop_duplicates("t", keep="last").set_index("t")
    if not _PRAEMIEN:
        try:
            _PRAEMIEN.update(marktpraemien(haupt if haupt is not None else firmen))
        except Exception as e:
            _WERT_FEHLER.append(f"Marktpraemien: {type(e).__name__} {e}")
    lam = {}
    out, BB, X = {}, {}, {}
    def r(v, n=4):
        return None if v is None or not isinstance(v, (int, float)) or not math.isfinite(v) else round(float(v), n)
    for x in firmen:
        t = x["t"]
        if t not in p.index or t not in _WERT:
            continue
        try:
            B = bewertung_eingaben(x, p.loc[t], _WERT[t])
        except Exception as e:
            _WERT_FEHLER.append(f"{t} (Bewertung): {type(e).__name__} {e}")
            continue
        if B is None:
            continue
        mk = markt_fuer(t, B.get("cur"), x)
        P = _PRAEMIEN.get(mk) if mk else None
        land, Dm = land_fuer(t), damodaran()
        if Dm.get("erp_us") is not None and Dm.get("crp") and land in Dm["crp"]:
            # Hauptwert: US-Praemie nach Damodaran + Laenderaufschlag (Aufschlag der USA herausgerechnet)
            B["crp"] = round(Dm["crp"][land] - Dm["crp"]["United States"], 2)
            B["erp"], B["erp_markt"], B["land"] = round(Dm["erp_us"] + B["crp"], 2), "damodaran", land
        else:   # Ersatz: eigene Indexrechnung
            B["erp"], B["erp_markt"] = (P["erp"], mk) if P and P.get("erp") is not None else (None, None)
        B["erp_index"], B["erp_index_markt"] = (P["erp"], mk) if P else (None, mk)
        reg = B.get("ff_reg")
        if reg and reg not in lam:
            f = ff_faktoren(reg)
            lam[reg] = [float(v) for v in fm.praemien(f).iloc[-1] * 1200] if f is not None else None
        B["ff_lam"] = lam.get(reg) if reg else None
        BB[t], X[t] = B, x
    bb = branchen_betas(BB)
    for t, B in BB.items():
        x = X[t]
        mc = B["px"] * B["sh"] if bw.ok(B.get("px"), B.get("sh")) else None
        tx = B["tax"] if bw.ok(B.get("tax")) else bw.STEUER_ERSATZ
        if B.get("sek") in bb and mc:
            bu, nb = bb[B["sek"]]
            B["beta_u"], B["beta_n"] = bu, nb
            B["beta_branche"] = bu if B.get("fin") else bw.beta_relevered(bu, bw.schulden(B), mc, tx)
        try:
            res = bw.modelle(B)
        except Exception as e:
            _WERT_FEHLER.append(f"{t} (Bewertung): {type(e).__name__} {e}")
            continue
        m = x.get("m") or {}
        tab = pd.concat({k: _jahresreihe(m.get(k)) for k in ("nopat", "da", "capex", "nwc", "fcff", "fcf", "ocf")},
                        axis=1, sort=True).dropna(how="all").tail(6)
        tab["dnwc"] = tab["nwc"].diff()
        tab = tab.tail(5)
        def rin(v):
            if isinstance(v, dict):
                return {k: r(w) for k, w in v.items()}
            if isinstance(v, list):
                return [r(w) for w in v]
            return r(v) if not isinstance(v, (bool, str)) and v is not None else v
        out[t] = {"in": {k: rin(v) for k, v in B.items()},
                  "j": {"d": [str(i.date()) for i in tab.index],
                        **{k: [r(v, 3) for v in tab[k]] for k in ("nopat", "da", "capex", "dnwc", "fcff", "fcf", "ocf")}},
                  **res}
    return out


def bewertung_parameter() -> dict:
    import bewertung as bw
    return {"mrp": bw.MRP, "ge": bw.G_EWIG, "n1": bw.N1, "n2": bw.N2, "h": bw.H_JAHRE, "ri": bw.RI_JAHRE,
            "g_spanne": list(bw.G_SPANNE), "phase": [bw.PHASE_WACHSTUM, bw.PHASE_REIFE], "kd_spanne": list(bw.KD_SPANNE),
            "rating": [[a, b, c, d] for a, b, c, d in bw.RATING[:-1]], "rf": {k: v for k, v in _RF.items() if v},
            "praemien": dict(_PRAEMIEN), "ff_t_min": bw.FF_T_MIN, "ff_anteil": bw.FF_PRAEMIE_ANTEIL, "damodaran": {k: v for k, v in _DAMO.items() if k != "crp"},
            "laender": {v: _DAMO["crp"][v] for v in set(LAND_ENDUNG.values()) if v in _DAMO.get("crp", {})}, "erp_spanne": list(bw.ERP_SPANNE), "faktoren": bw.FF_FAKTOREN}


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
    sf = ff_rang_score(rk).rank(pct=True)                    # Rangfolge Faktormodell (DCF, erwartete Rendite, Alpha)
    sm = pd.Series(np.nan, index=p.index)                    # Rangfolge Gradient Boosting (zuletzt gelerntes Modell)
    if _ML.get("modell") is not None and all(f in rk for f in _ML["fk"]):
        sm = pd.Series(_ML["modell"].predict(rk[_ML["fk"]].to_numpy()), index=p.index).where(sc.notna()).rank(pct=True)
    # Ist-Renditen mit Dividenden (Gesamtrendite: Monatsrendite ret = Kursrendite split-bereinigt + damals bekannte
    # Dividendenrendite / 12) ueber 1, 3, 12 Monate und 5 Jahre p. a.; ret des Monats m reicht von m bis m+1
    rr = panel[(panel["monat"] >= letzter - 60) & (panel["monat"] < letzter)]
    rr = rr.pivot_table(index="t", columns="monat", values="ret", aggfunc="last")
    gesamt = {}
    for k in (1, 3, 12, 60):
        sp = [m for m in rr.columns if m >= letzter - k]
        teil = rr[sp]
        wert = (1 + teil).prod(axis=1, min_count=1).where(teil.notna().sum(axis=1) == k)
        gesamt[k] = (wert ** (12 / k) - 1) if k == 60 else (wert - 1)
    lam = {}
    for reg in p["ff_reg"].dropna().unique():
        f = ff_faktoren(reg)
        if f is not None:
            pr = fm.praemien(f).iloc[-1] * 1200
            lam[reg] = {"lam": [round(float(pr[k]), 2) for k in fm.FAKTOREN], "rf": round(float(f["RF"].iloc[-1] * 1200), 2),
                        "bis": str(f.index[-1]), "ab": str(f.index[0])}

    def rnd(v, n=2):
        return None if v is None or pd.isna(v) else round(float(v), n)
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
        ff = None
        if pd.notna(row.get("ff_n")) and row["ff_n"] >= fm.MIN_MONATE:
            ff = {"reg": row["ff_reg"], "n": int(row["ff_n"]),
                  "r2": [rnd(row[f"ff_r2_{m}"] * 100, 1) for m in fm.MODELLE],
                  "r2a": [rnd(row[f"ff_r2a_{m}"] * 100, 1) for m in fm.MODELLE],
                  "beta": rnd(row["ff_beta"]), "b": [rnd(row[f"ff_b_{k}"]) for k in fm.FAKTOREN],
                  "z": [rnd(row[f"ff_z_{k}"], 1) for k in fm.FAKTOREN], "ist": rnd(row["ff_ist"], 1),
                  "a": rnd(row["ff_alpha_pa"], 1), "at": rnd(row["ff_alpha"]), "ke": rnd(row["ff_er"], 1),
                  "dcf": rnd(row.get("dcf")), "fvd": rnd(row.get("fv_dcf"), 1)}
        ret = {str(k): round(float(v[t]) * 100, 1) for k, v in gesamt.items() if t in v.index and pd.notna(v[t])}
        out[t] = {"s": round(float(sc.iloc[i]) * 100, 1), "q": round(q * 100), "r": int(platz.iloc[i]), "sig": sig,
                  "sf": rnd(sf.iloc[i] * 100, 0), "sm": rnd(sm.iloc[i] * 100, 0), "ff": ff, "ret": ret,
                  "regel": regel,
                  "gr": {g: (round(float(v.iloc[i]) * 100) if pd.notna(v.iloc[i]) else None) for g, v in gr.items()},
                  "why": gruende, "x": info.get(t, {}).get("x", ["SPX"])}
    return {"monat": str(letzter), "n": n_ok, "firmen": out, "ff_lam": lam, "ff_faktoren": fm.FAKTOREN,
            "ml_bis": _ML.get("bis"), "n_sf": int(sf.notna().sum()), "n_sm": int(sm.notna().sum())}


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
            "rueckblick": rb, "jetzt": jetzt, "hist": historie(panel, gruppen), "wert": wert_ausgabe(panel),
            "bew": bewertung_ausgabe(panel, firmen), "bew_param": bewertung_parameter(),
            "wert_faktoren": {k: {"lab": v[2], "unit": v[3], "dir": v[1]} for k, v in {**WERT_FAKTOREN, **BETRUG_FAKTOREN}.items()}}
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
                "universum": "alle US-Aktien", "rueckblick": rb, "jetzt": jetzt, "hist": historie(panel, gruppen),
                "wert": wert_ausgabe(panel), "bew": bewertung_ausgabe(panel, firmen),
                "bew_param": bewertung_parameter(),
                "wert_faktoren": {k: {"lab": v[2], "unit": v[3], "dir": v[1]} for k, v in WERT_FAKTOREN.items()}}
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


def _haupt_firmen(out: Path) -> list[dict]:
    """Firmen der 7 Indizes (output/firmen) - Grundlage der Marktpraemien auch fuer Europa."""
    firmen = []
    for f in sorted((out / "firmen").glob("*.json")):
        firmen += json.loads(f.read_text())["firms"]
    return firmen


# ------------------------------------------------------------------ Momentum Europa (seit 30.12.2026)
# Eigene Rangfolge nur fuer Europa, NICHT in der Kennzahl-Rangfolge (die bleibt unveraendert). Regeln vorab festgelegt
# und am 29./30.12.2026 einmal getestet (Lern-/Pruefhaelften ueber Kreuz, 3 Bloecke, gleitende Auswahl; Gegenprobe mit
# dem Momentum-Faktor Europa von French): Kursentwicklung 12 Monate ohne den letzten, bestes Zehntel, jede Monatskohorte
# 3 Monate gehalten (Jegadeesh/Titman), ohne Pennystocks (Kurs < 1 oder Schwankung 12 Monate > 100 % p. a., beides
# damals bekannt), Kosten wie kleine US-Werte.
MOM_EU = {"anteil": 0.10, "halten": 3, "kosten_seite": 0.005, "leihe_jahr": 0.03, "px_min": 1.0, "vola_max": 1.0, "start": "2004-01"}
MOM_EU_PHASEN = (("2004–2014", "2004-01", "2014-12"), ("2015–heute", "2015-01", None), ("2004–2011", "2004-01", "2011-12"),
                 ("2012–2018", "2012-01", "2018-12"), ("2019–heute", "2019-01", None))
MOM_FRENCH_PHASEN = (("1990–1998", "1990-01", "1998-12"), ("1999–2008", "1999-01", "2008-12"), ("2009–2017", "2009-01", "2017-12"),
                     ("2018–heute", "2018-01", None))


def mom_filter(panel: pd.DataFrame) -> pd.Series:
    """True = Firma zaehlt im Monat fuer Momentum Europa: Kurs >= px_min und Schwankung der letzten 12 Monatsrenditen
    (annualisiert) <= vola_max. Nur Kurse bis zu diesem Monat."""
    p = panel.sort_values(["t", "monat"])
    lp = np.log(p["px"].where(p["px"] > 0))
    r1 = np.exp(lp - lp.groupby(p["t"]).shift(1)) - 1
    vol = r1.groupby(p["t"]).transform(lambda s: s.rolling(12, min_periods=10).std()) * math.sqrt(12)
    ok = (p["px"] >= MOM_EU["px_min"]) & (vol <= MOM_EU["vola_max"])
    return ok.reindex(panel.index).fillna(False)


def kohorten_portfolio(panel: pd.DataFrame, score: pd.Series, halten: int, anteil: float, kosten: float, leihe: float) -> pd.DataFrame:
    """Ueberlappende Kohorten: jeden Monat bestes/schlechtestes Zehntel nach score, jede Kohorte 'halten' Monate mit
    Gewicht 1/halten (gleich gewichtet innerhalb). Kosten je Seite auf den Gewichtswechsel. Spalten wie portfolio():
    long (nach Kosten), short, markt (alle mit Rendite), ls (nach Kosten und Leihe), turn. ret = Folgemonat."""
    d = pd.DataFrame({"monat": panel["monat"], "t": panel["t"], "s": score, "ret": panel["ret"]})
    alle = {m: g.set_index("t")["ret"].dropna() for m, g in d.groupby("monat")}
    kl, ks, rows, wl_alt, ws_alt = [], [], [], {}, {}

    def gewichte(koh: list) -> dict:
        ww, teil = {}, koh[-halten:]
        for c in teil:
            for x in c:
                ww[x] = ww.get(x, 0.0) + 1 / (len(teil) * len(c))
        return ww

    def rendite(ww: dict, rr: pd.Series) -> float:       # Firmen ohne Rendite im Monat fallen heraus (Rest neu gewichtet)
        v = {x: a for x, a in ww.items() if x in rr.index}
        return sum(a * rr[x] for x, a in v.items()) / sum(v.values()) if v else np.nan

    def wechsel(neu: dict, alt: dict) -> float:
        return sum(abs(neu.get(x, 0) - alt.get(x, 0)) for x in set(neu) | set(alt)) / 2 if alt else 1.0

    for mo, g in d.dropna(subset=["s"]).groupby("monat", sort=True):
        if len(g) < MIN_FIRMEN:
            continue
        k = max(5, int(len(g) * anteil))
        g = g.sort_values("s")
        kl.append(list(g.tail(k)["t"]))
        ks.append(list(g.head(k)["t"]))
        wl, ws = gewichte(kl), gewichte(ks)
        rr = alle.get(mo, pd.Series(dtype=float))
        rl, rs = rendite(wl, rr), rendite(ws, rr)
        tl, ts = wechsel(wl, wl_alt), wechsel(ws, ws_alt)
        rows.append({"monat": mo, "long": rl - 2 * kosten * tl, "short": rs, "markt": rr.mean() if len(rr) else np.nan,
                     "ls": rl - 2 * kosten * tl - (rs + 2 * kosten * ts) - leihe / 12, "turn": (tl + ts) / 2})
        wl_alt, ws_alt = wl, ws
    return pd.DataFrame(rows).set_index("monat") if rows else pd.DataFrame()


def _phase(s: pd.Series, von: str, bis: str | None) -> pd.Series:
    s = s[s.index >= pd.Period(von, "M")]
    return s[s.index <= pd.Period(bis, "M")] if bis else s


def momentum_eu(panel: pd.DataFrame) -> tuple[dict, dict | None]:
    """Rangfolge Momentum Europa im juengsten Monat und Rueckblick der festen Regel. Rueckgabe: (je Firma {mo, mo_k},
    Ausgabe). mo = Perzentil 0-100 der Kursentwicklung 12-1 (nur zulaessige Firmen); mo_k = in wie vielen der letzten
    'halten' Monatskohorten die Firma im besten Zehntel stand (0-3) = Anteil an der getesteten Kaufliste."""
    p = panel[panel["monat"] >= pd.Period(MOM_EU["start"], "M")].reset_index(drop=True)
    if p.empty or "mom" not in p:
        return {}, None
    ok = mom_filter(p)
    s = p["mom"].where(ok)
    pf = kohorten_portfolio(p, s, MOM_EU["halten"], MOM_EU["anteil"], MOM_EU["kosten_seite"], MOM_EU["leihe_jahr"])
    letzter = p["monat"].max()
    pct = s.groupby(p["monat"]).rank(pct=True)
    jetzt = p[p["monat"] == letzter].index
    koh = {}
    for m in [letzter - i for i in range(MOM_EU["halten"])]:
        idx = p.index[(p["monat"] == m) & s.notna()]
        if len(idx) >= MIN_FIRMEN:
            for t in p.loc[idx[pct[idx] > 1 - MOM_EU["anteil"]], "t"]:
                koh[t] = koh.get(t, 0) + 1
    firmen = {p.at[i, "t"]: {"mo": round(float(pct[i]) * 100, 1), "mo_k": koh.get(p.at[i, "t"], 0)} for i in jetzt if pd.notna(pct[i])}
    if pf.empty:
        return firmen, None
    km = pf["long"] - pf["markt"]
    test = {lab: {"kauf_minus_markt": kennzahlen(_phase(km, a, b)), "ls": kennzahlen(_phase(pf["ls"], a, b)),
                  "von": str(_phase(km, a, b).index.min()), "bis": str(_phase(km, a, b).index.max())} for lab, a, b in MOM_EU_PHASEN}
    french = None
    try:
        w = fm._datei("Europe_Mom_Factor_CSV.zip", False, "WML").iloc[:, 0]
        french = {"phasen": {lab: kennzahlen(_phase(w, a, b)) for lab, a, b in MOM_FRENCH_PHASEN}, "bis": str(w.index.max())}
    except Exception as e:                      # Gegenprobe ist nur Anzeige
        print(f"Momentum-Faktor Europa (French) nicht verfuegbar: {type(e).__name__}: {e}", flush=True)
    aus = {"regel": MOM_EU, "monat": str(letzter), "n": int(s[jetzt].notna().sum()), "kaufliste": int(sum(1 for v in koh.values() if v)),
           "test": test, "gesamt": {"kauf_minus_markt": kennzahlen(km), "ls": kennzahlen(pf["ls"]), "von": str(km.index.min()), "bis": str(km.index.max()),
                                    "umschlag": round(float(pf["turn"].mean()) * 100, 1)},
           "firmen_je_monat": int(s.notna().groupby(p["monat"]).sum().median()), "french": french}
    return firmen, aus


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
    mo_firmen, momentum = momentum_eu(panel)      # eigene Rangfolge Momentum (nur Anzeige, nicht in der Kennzahl-Rangfolge)
    for t, v in mo_firmen.items():
        if t in jetzt["firmen"]:
            jetzt["firmen"][t].update(v)
    jetzt["n_mo"] = sum(1 for v in jetzt["firmen"].values() if v.get("mo") is not None)
    data = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "gruppen": gruppen,
            "faktoren": {k: {"g": v[0], "dir": v[1], "lab": v[2], "unit": v[3]} for k, v in FAKTOREN.items()},
            "regeln_text": {k: v[0] for k, v in REGELN.items()},
            "parameter": {"verzug_monate": VERZOEGERT_MONATE, "anteil": ANTEIL, "min_firmen": MIN_FIRMEN},
            "universum": "Europa", "rueckblick": None, "momentum": momentum, "jetzt": jetzt, "hist": historie(panel, gruppen),
            "wert": wert_ausgabe(panel), "bew": bewertung_ausgabe(panel, firmen, _haupt_firmen(out)), "bew_param": bewertung_parameter(),
            "wert_faktoren": {k: {"lab": v[2], "unit": v[3], "dir": v[1]} for k, v in WERT_FAKTOREN.items()}}
    import data_sources as ds
    (ziel or out / "aktien_signal_eu.json").write_text(ds.to_json(data), encoding="utf-8")
    print(f"Aktien-Einordnung Europa: {jetzt['n']} Firmen im Monat {jetzt['monat']} (ohne Rueckblick: Yahoo-Zahlen nur ca. 5 Jahre)")
    if momentum:
        g = momentum["test"]
        print(f"Momentum Europa: {jetzt['n_mo']} Firmen eingeordnet ({len(mo_firmen) - jetzt['n_mo']} ohne Kennzahl-Einordnung nicht gezeigt), "
              f"Kaufliste {momentum['kaufliste']}; Rueckblick Kauf minus Durchschnitt " +
              ", ".join(f"{k} {v['kauf_minus_markt'].get('rendite_pa')} % p. a. (t {v['kauf_minus_markt'].get('t')})" for k, v in g.items() if k in ("2004–2014", "2015–heute")))
    else:
        print("Momentum Europa: nicht gerechnet (zu wenige Kurse)")
    return 0


if __name__ == "__main__":
    if "--eu" in sys.argv:
        sys.exit(main_eu())
    if "--us" in sys.argv:
        sys.exit(main_us())
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT, Path(sys.argv[2]) if len(sys.argv) > 2 else None))
