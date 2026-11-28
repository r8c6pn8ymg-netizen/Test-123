"""Reiter "Unternehmensbewertung (Mikro)": Kennzahlen aller S&P-500-Firmen aus den offiziellen SEC-Daten (XBRL).

Quellen:
  * S&P-500-Liste mit Branche und CIK: Wikipedia "List of S&P 500 companies"
  * Geschaeftszahlen: SEC (data.sec.gov companyfacts), nur Jahresberichte (10-K), je Geschaeftsjahr der zuletzt
    eingereichte Wert. Die SEC verlangt eine Kennung mit Kontaktadresse (SEC_UA).
  * Kurse und Aktiensplits: Yahoo Finance (yfinance), Monatsschlusskurse (split-bereinigt, nicht dividenden-bereinigt)

Gegen Fehler:
  * Bewertungskennzahlen (KGV usw.) nutzen eine Jahreszahl erst ab dem Einreichungsdatum des Berichts (kein Blick in
    die Zukunft).
  * Aktienzahlen werden mit den Splits NACH dem Einreichungsdatum auf die heutige Aktienzahl umgerechnet, damit
    Kurs und Aktienzahl zusammenpassen.
  * Fehlt eine Kennzahl (z. B. Bruttomarge bei Banken), bleibt sie leer statt geschaetzt.

Ausgabe: output/firmen_index.json und output/firmen/<Buchstabe>.json
Aufruf aus makro_ml/:  python3 firmen.py [--cache]    (--cache: SEC-Daten nur neu laden, wenn aelter als 6 Tage)
"""
from __future__ import annotations

import io
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

import data_sources as ds

OUT = Path(__file__).parent / "output"
SEC_DIR = ds.CACHE / "sec"
SEC_UA = "makro-ml-cockpit dominikm2002@icloud.com"
SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
SEC_MAX_AGE_DAYS = 6
CACHE_VERSION = 10  # 10 = Bank-Umsatz auch fuer 12 Monate; 9 = letzte 12 Monate aus Quartalsberichten; 8 = Umsatzposten laut GuV des Jahresberichts; 7 = mit Abschreibungen (EBITDA); Zwischenspeicher-Format (2 = Erstveroeffentlichung, 3 = Basis-Aktienzahl, 4/5 = Posten, 6 = Jahresberichte)

# Kennzahl-Bausteine: Name -> XBRL-Konzepte in Reihenfolge der Bevorzugung (je Geschaeftsjahr der erste vorhandene)
DUR = {  # Zeitraum-Groessen (Geschaeftsjahr)
    "rev": ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax",
            "SalesRevenueNet", "SalesRevenueGoodsNet", "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense"],
    "cogs": ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfServices"],
    "gross": ["GrossProfit"],
    "ebit": ["OperatingIncomeLoss"],
    "ni": ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"],
    "eps": ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"],
    "ocf": ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "da": ["DepreciationDepletionAndAmortization", "DepreciationAndAmortization", "DepreciationAmortizationAndAccretionNet",
           "Depreciation"],
    "div": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
               "WeightedAverageNumberOfSharesOutstandingBasic"],
}
INST = {  # Stichtags-Groessen (Bilanz am Geschaeftsjahresende)
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "assets": ["Assets"],
    "ca": ["AssetsCurrent"],
    "cl": ["LiabilitiesCurrent"],
    "ltd": ["LongTermDebt"],
    "ltd_nc": ["LongTermDebtNoncurrent"],
    "ltd_c": ["LongTermDebtCurrent", "DebtCurrent"],
    "std": ["ShortTermBorrowings", "CommercialPaper"],
    "cash": ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents"],
}

# Angezeigte Kennzahlen: id, Titel, Einheit, Art (jahr = je Geschaeftsjahr, monat = Bewertung mit Monatskurs), Erklaerung
METRICS = [
    ("rev", "Umsatz", "Mrd. $", "jahr",
     "Der Umsatz ist alles, was das Unternehmen im Geschäftsjahr mit seinen Produkten und Leistungen eingenommen hat. "
     "Berechnung: Umsatzerlöse laut Jahresbericht (10-K). Beispiel: 400 Mrd. $ heißt, Kunden haben in dem Jahr Waren und "
     "Dienste für 400 Mrd. $ gekauft. Wichtig ist der Trend: stetig wachsender Umsatz zeigt eine wachsende Nachfrage."),
    ("rev_g", "Umsatzwachstum", "%", "jahr",
     "Wie stark der Umsatz gegenüber dem Vorjahr gewachsen ist. Berechnung: Umsatz ÷ Umsatz Vorjahr − 1. Beispiel: von 100 "
     "auf 110 Mrd. $ = +10 %. Hohes, stabiles Wachstum rechtfertigt meist eine höhere Bewertung."),
    ("gm", "Bruttomarge", "%", "jahr",
     "Anteil des Umsatzes, der nach den direkten Herstellkosten übrig bleibt. Berechnung: (Umsatz − Herstellkosten) ÷ Umsatz. "
     "Beispiel: 45 % heißt, von 100 $ Umsatz bleiben 45 $ für Forschung, Vertrieb, Verwaltung und Gewinn. Hohe Bruttomargen "
     "deuten auf Preissetzungsmacht hin (z. B. Software). Bei Banken und Versicherungen nicht sinnvoll, dann leer."),
    ("om", "Operative Marge", "%", "jahr",
     "Anteil des Umsatzes, der als Gewinn aus dem laufenden Geschäft übrig bleibt (vor Zinsen und Steuern). Berechnung: "
     "operatives Ergebnis ÷ Umsatz. Beispiel: 30 % heißt, 30 $ von 100 $ Umsatz sind operativer Gewinn. Steigende Marge = "
     "das Geschäft wird effizienter."),
    ("ebit", "EBIT (operatives Ergebnis)", "Mrd. $", "jahr",
     "Gewinn aus dem laufenden Geschäft vor Zinsen und Steuern. Berechnung: operatives Ergebnis laut Gewinn- und "
     "Verlustrechnung im Jahresbericht (Umsatz minus alle betrieblichen Kosten). Beispiel: 30 Mrd. $ = so viel bleibt aus "
     "dem Kerngeschäft, bevor Zinsen an Kreditgeber und Steuern an den Staat gehen. Banken und Versicherungen weisen es "
     "meist nicht aus."),
    ("nm", "Nettomarge", "%", "jahr",
     "Anteil des Umsatzes, der am Ende als Gewinn bleibt (nach Zinsen und Steuern). Berechnung: Nettogewinn ÷ Umsatz. "
     "Beispiel: 25 % heißt, von 100 $ Umsatz bleiben 25 $ Gewinn für die Aktionäre."),
    ("ni", "Nettogewinn", "Mrd. $", "jahr",
     "Der Gewinn nach allen Kosten, Zinsen und Steuern im Geschäftsjahr. Berechnung: Jahresüberschuss laut 10-K. "
     "Negative Werte sind Verluste."),
    ("eps", "Gewinn je Aktie (EPS)", "$", "jahr",
     "Nettogewinn geteilt durch die Zahl der Aktien (verwässert, also inklusive möglicher Aktien aus Optionen). Hier auf die "
     "heutige Aktienzahl umgerechnet (split-bereinigt), damit alte Jahre vergleichbar sind. Beispiel: EPS 6 $ und Kurs 180 $ "
     "ergibt ein KGV von 30."),
    ("fcf", "Free Cashflow", "Mrd. $", "jahr",
     "Das Geld, das nach den Investitionen in Anlagen übrig bleibt und für Dividenden, Aktienrückkäufe oder Schuldenabbau "
     "frei ist. Berechnung: operativer Cashflow − Investitionen in Sachanlagen (Capex). Aussagekräftiger als der Gewinn, "
     "weil Buchhaltungseffekte herausfallen."),
    ("fcf_m", "Free-Cashflow-Marge", "%", "jahr",
     "Anteil des Umsatzes, der als freies Geld übrig bleibt. Berechnung: Free Cashflow ÷ Umsatz. Beispiel: 20 % heißt, "
     "aus 100 $ Umsatz bleiben 20 $ frei verfügbar."),
    ("roe", "Eigenkapitalrendite (ROE)", "%", "jahr",
     "Wie viel Gewinn das Unternehmen auf das Geld der Aktionäre erwirtschaftet. Berechnung: Nettogewinn ÷ Eigenkapital "
     "(Jahresende). Beispiel: 20 % = 20 $ Gewinn auf 100 $ Eigenkapital. Vorsicht: Durch Aktienrückkäufe kann das "
     "Eigenkapital sehr klein oder negativ werden, dann ist der Wert verzerrt bzw. leer."),
    ("roa", "Gesamtkapitalrendite (ROA)", "%", "jahr",
     "Gewinn im Verhältnis zu allem, was dem Unternehmen gehört (Bilanzsumme). Berechnung: Nettogewinn ÷ Bilanzsumme. "
     "Robuster als die ROE, weil Schulden die Zahl nicht aufblähen. Banken haben typisch nur 1 %."),
    ("de", "Verschuldungsgrad", "x", "jahr",
     "Schulden im Verhältnis zum Eigenkapital. Berechnung: Finanzschulden (lang- und kurzfristig) ÷ Eigenkapital. Beispiel: "
     "1,5 heißt, auf 1 $ Eigenkapital kommen 1,50 $ Schulden. Bei negativem Eigenkapital leer."),
    ("cr", "Liquidität (Current Ratio)", "x", "jahr",
     "Ob kurzfristige Schulden durch kurzfristige Mittel gedeckt sind. Berechnung: Umlaufvermögen ÷ kurzfristige "
     "Verbindlichkeiten. Über 1 = gedeckt. Bei Banken nicht ausgewiesen, dann leer."),
    ("shares", "Aktienanzahl (verwässert)", "Mrd.", "jahr",
     "Durchschnittliche Zahl der Aktien im Jahr, auf heutige Splits umgerechnet. Sinkt die Zahl, kauft das Unternehmen "
     "eigene Aktien zurück – jeder Aktionär besitzt dann einen größeren Anteil."),
    ("payout", "Ausschüttungsquote", "%", "jahr",
     "Welcher Teil des Gewinns als Dividende ausgezahlt wird. Berechnung: gezahlte Dividenden ÷ Nettogewinn. Beispiel: 40 % "
     "heißt, 40 $ von 100 $ Gewinn gehen als Dividende an die Aktionäre. Über 100 % = Dividende größer als der Gewinn."),
    ("pe", "KGV (Kurs-Gewinn-Verhältnis)", "x", "monat",
     "Wie viele Jahresgewinne der Aktienkurs kostet. Berechnung: Börsenwert ÷ Nettogewinn der letzten 12 Monate "
     "(Börsenwert = Kurs × Aktienanzahl; letzte 12 Monate = letztes Geschäftsjahr + laufendes Jahr bis zum jüngsten "
     "Quartalsbericht − gleicher Zeitraum im Vorjahr, aus den Quartals- und Jahresberichten bei der SEC, jeweils ab dem Tag "
     "der Veröffentlichung). Beispiel: KGV 25 = Anleger zahlen das 25-Fache des Jahresgewinns. "
     "Im Vergleich zur eigenen Bandbreite: oben = historisch teuer, unten = historisch günstig. Bei Verlust leer."),
    ("fpe", "Erwartetes KGV (nächstes Geschäftsjahr)", "x", "tag",
     "KGV mit dem Gewinn, den Analysten für das nächste Geschäftsjahr erwarten (Forward-KGV). Berechnung: heutiger Kurs ÷ "
     "erwarteter Gewinn je Aktie (Durchschnitt der Analystenschätzungen, Quelle Yahoo Finance). Beispiel: Kurs 100 $, "
     "erwartet 5 $ Gewinn je Aktie = 20. Liegt es unter dem normalen KGV, erwarten die Analysten steigende Gewinne. "
     "Ein Verlauf ist nirgends frei verfügbar – das Cockpit zeichnet den Wert deshalb seit dem 27.11.2026 täglich auf; die 90 Tage davor stammen aus Yahoos Verlauf der Analystenschätzungen (Stand vor 7, 30, 60 und 90 Tagen) mit dem Kurs des jeweiligen Tages."),
    ("cape", "Shiller-KGV (CAPE)", "x", "monat",
     "KGV auf Basis des durchschnittlichen Gewinns der letzten 10 Geschäftsjahre, um die Inflation bereinigt (nach Robert "
     "Shiller). Glättet Ausreißer wie Rekord- oder Krisenjahre. Berechnung: Kurs ÷ Durchschnitt der 10 letzten Gewinne je Aktie "
     "(verwässert, laut Jahresbericht, auf die heutige Aktienbasis umgerechnet), jeder Gewinn mit dem US-Verbraucherpreisindex "
     "(CPI, FRED) auf heutige Kaufkraft gebracht. Gibt es erst ab 10 Jahren Gewinnhistorie (SEC-Daten ab 2009), deshalb "
     "beginnt der Verlauf etwa 2019."),
    ("ps", "KUV (Kurs-Umsatz-Verhältnis)", "x", "monat",
     "Börsenwert im Verhältnis zum Jahresumsatz. Berechnung: Börsenwert ÷ Umsatz der letzten 12 Monate (Quartalsberichte). Nützlich, wenn "
     "der Gewinn schwankt oder negativ ist."),
    ("ev_ebitda", "EV/EBITDA", "x", "monat",
     "Unternehmenswert im Verhältnis zum operativen Gewinn vor Abschreibungen der letzten 12 Monate. Unabhängig davon, wie stark die Firma mit "
     "Schulden finanziert ist – gut zum Vergleich mit anderen Firmen. Berechnung: Enterprise Value (Börsenwert + "
     "Finanzschulden − Kasse, laut jüngster Bilanz) ÷ EBITDA (operatives Ergebnis + Abschreibungen der letzten 12 Monate, "
     "Quartals- und Jahresberichte). Beispiel: "
     "12 = der Unternehmenswert entspricht 12 Jahren operativem Gewinn vor Abschreibungen. Bei Banken und Versicherungen "
     "nicht sinnvoll."),
    ("fcf_y", "Free-Cashflow-Rendite", "%", "monat",
     "Wie viel freies Geld das Unternehmen im Verhältnis zu seinem Börsenwert erwirtschaftet – wie eine Verzinsung. "
     "Berechnung: Free Cashflow der letzten 12 Monate ÷ Börsenwert. Beispiel: 4 % heißt, für 100 $ Börsenwert fallen 4 $ freies Geld im Jahr an. "
     "Höher = günstiger bewertet."),
    ("pb", "KBV (Kurs-Buchwert-Verhältnis)", "x", "monat",
     "Börsenwert im Verhältnis zum Eigenkapital laut Bilanz. Berechnung: Börsenwert ÷ Eigenkapital laut jüngster Bilanz (Quartalsbericht). Wichtig vor allem bei "
     "Banken und Versicherungen. Bei negativem Eigenkapital leer."),
    ("short", "Leerverkaufsquote (Short-Quote)", "%", "tag",
     "Anteil der Aktien, die gerade leerverkauft sind – also von Anlegern, die auf fallende Kurse setzen. Berechnung: "
     "leerverkaufte Aktien laut FINRA (US-Börsenaufsicht, Meldung der Broker zweimal im Monat) ÷ ausstehende Aktien laut "
     "Jahresbericht. Beispiel: 12 % = jede achte Aktie ist leerverkauft. Ab etwa 10–15 % gilt sie als hoch: Steigt der Kurs, "
     "müssen viele Leerverkäufer gleichzeitig zurückkaufen, was den Kurs weiter treiben kann (Short Squeeze). Werte seit 12/2017."),
    ("dtc", "Tage zum Eindecken (Days to Cover)", "Tage", "tag",
     "Wie viele Handelstage die Leerverkäufer bräuchten, um alle leerverkauften Aktien zurückzukaufen. Berechnung (FINRA): "
     "leerverkaufte Aktien ÷ durchschnittliches tägliches Handelsvolumen. Beispiel: 8 Tage = bei normalem Handel dauert das "
     "Eindecken über eine Woche. Hohe Werte (über 5–10 Tage) zusammen mit hoher Short-Quote erhöhen die Gefahr eines Short Squeeze."),
    ("dy", "Dividendenrendite", "%", "monat",
     "Gezahlte Dividenden im Verhältnis zum Börsenwert. Berechnung: gezahlte Dividenden der letzten 12 Monate ÷ Börsenwert. "
     "Beispiel: 2 % = 2 $ Dividende je 100 $ angelegtem Geld pro Jahr."),
]


# ------------------------------------------------------------------ Abruf
def _get(url: str, ua: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Encoding": "identity"})
    for i in range(4):
        try:
            return urllib.request.urlopen(req, timeout=timeout).read()
        except Exception:
            if i == 3:
                raise
            time.sleep(2 * (i + 1))
    raise RuntimeError(url)


def sp500(refresh: bool) -> pd.DataFrame:
    path = ds.CACHE / "sp500_wiki.html"
    if refresh or not path.exists() or time.time() - path.stat().st_mtime > 86400:
        try:
            path.write_bytes(_get(SP500_URL, "Mozilla/5.0 (compatible; makro-ml-cockpit)"))
        except Exception:
            if not path.exists():
                raise
    t = pd.read_html(io.StringIO(path.read_text(encoding="utf-8")), attrs={"id": "constituents"})[0]
    t = t.rename(columns={"Symbol": "ticker", "Security": "name", "GICS Sector": "sector", "GICS Sub-Industry": "industry"})
    t["cik"] = t["CIK"].astype(int)
    return t[["ticker", "name", "sector", "industry", "cik"]]


def _annual(facts: dict, concepts: list[str], instant: bool, fy_ends: set | None = None) -> pd.DataFrame:
    """Je Geschaeftsjahresende (end) ein Wert aus 10-K, Dauer ~1 Jahr (bzw. Stichtag); Konzepte nach Bevorzugung.
    Spalten: val/filed = zuletzt eingereichter (ggf. korrigierter) Wert, val0/filed0 = Wert der ERSTVEROEFFENTLICHUNG
    (fuer die Bewertung ueber die Zeit: nur das, was Anleger damals wissen konnten)."""
    rows = {}
    g = facts.get("us-gaap", {})
    for prio, c in enumerate(concepts):
        if c not in g:
            continue
        for unit, vals in g[c]["units"].items():
            if unit not in ("USD", "USD/shares", "shares"):
                continue
            for x in vals:
                if not str(x.get("form", "")).startswith("10-K"):
                    continue
                end = x.get("end")
                if instant:
                    if fy_ends is not None and end not in fy_ends:
                        continue
                else:
                    if not x.get("start"):
                        continue
                    days = (pd.Timestamp(end) - pd.Timestamp(x["start"])).days
                    if not 340 <= days <= 380:
                        continue
                fl, val = x["filed"], float(x["val"])
                cur = rows.get(end)
                if cur is None or prio < cur["p"]:  # bevorzugtes Konzept ersetzt schlechteres
                    rows[end] = {"p": prio, "filed": fl, "val": val, "filed0": fl, "val0": val}
                elif prio == cur["p"]:
                    if fl > cur["filed"]:
                        cur["filed"], cur["val"] = fl, val
                    if fl < cur["filed0"]:
                        cur["filed0"], cur["val0"] = fl, val
    if not rows:
        return pd.DataFrame(columns=["val", "filed", "val0", "filed0"])
    d = pd.DataFrame([(k, v["val"], v["filed"], v["val0"], v["filed0"]) for k, v in rows.items()],
                     columns=["end", "val", "filed", "val0", "filed0"]).set_index("end").sort_index()
    d.index = pd.to_datetime(d.index)
    d["filed"] = pd.to_datetime(d["filed"])
    d["filed0"] = pd.to_datetime(d["filed0"])
    return d


# Neue Holding mit neuer SEC-Nummer: die Jahresberichte davor stehen unter der alten Nummer (wird zusammengefuehrt)
# Firmen, deren SEC-Aktienzahl/EPS sich auf eine andere Aktiengattung bezieht als der Kurs: SEC-Aktienzahl NICHT nutzen,
# stattdessen die Gesamt-Aktienzahl von Yahoo (alle Gattungen in die gehandelte Aktie umgerechnet)
SEC_OTHER_CLASS = {"BRK.B": "die SEC-Zahlen je A-Aktie gemeldet werden (1 A-Aktie = 1.500 B-Aktien), der Kurs aber der B-Aktie gilt"}
PREDECESSOR = {2115436: 34088}  # ExxonMobil Holdings Corp (2026) <- Exxon Mobil Corp


def _facts(cik: int) -> dict:
    facts = json.loads(_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", SEC_UA))["facts"]
    if cik in PREDECESSOR:
        old = json.loads(_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{PREDECESSOR[cik]:010d}.json", SEC_UA))["facts"]
        g = facts.setdefault("us-gaap", {})
        for c, v in old.get("us-gaap", {}).items():
            tgt = g.setdefault(c, {"units": {}})["units"]
            for unit, vals in v["units"].items():
                tgt.setdefault(unit, []).extend(vals)
    return facts


def _prefer(*frames: pd.DataFrame) -> pd.DataFrame:
    """Je Geschaeftsjahr den Wert aus der ersten Tabelle, die ihn hat (Reihenfolge = Vorrang)."""
    out = frames[0]
    for f in frames[1:]:
        out = pd.concat([out, f.loc[f.index.difference(out.index)]]).sort_index()
    return out


def _combine(a: pd.DataFrame, b: pd.DataFrame, sign: int = 1) -> pd.DataFrame:
    """a + b (sign=1) bzw. a - b (sign=-1) je Geschaeftsjahr, nur wo beide vorliegen; bekannt ab der spaeteren Meldung."""
    idx = a.index.intersection(b.index)
    out = pd.DataFrame(index=idx, columns=["val", "filed", "val0", "filed0"])
    for v, fl in (("val", "filed"), ("val0", "filed0")):
        out[v] = a.loc[idx, v].astype(float) + sign * b.loc[idx, v].astype(float)
        out[fl] = pd.concat([a.loc[idx, fl], b.loc[idx, fl]], axis=1).max(axis=1)
    return out


def _add_opt(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """a + b, wo beide vorliegen; sonst der vorhandene Wert (z. B. Anlagen + separat gemeldete Bauinvestitionen)."""
    return _prefer(_combine(a, b), a, b)


def _report_rev_concept(cik: int) -> str | None:
    """Welcher Umsatz-Posten steht in der Gewinn- und Verlustrechnung des juengsten Jahresberichts? Bei mehreren
    Umsatzzeilen die Gesamtzeile (groesster Wert). Manche Firmen melden im Datensatz zusaetzlich einen anderen
    'Revenues'-Wert aus dem Anhang (z. B. Republic Services 19,0 statt 16,6 Mrd. $) - massgeblich ist die GuV."""
    try:
        import berichte
        reps = berichte.annual_reports(cik)
        if not reps:
            return None
        rows = berichte.statements(reps[-1].get("cik", cik), reps[-1]["acc"]).get("is", {}).get("rows", [])
    except Exception:
        return None
    # Bank-Aufbau (Zinsueberschuss + uebrige Ertraege): Umsatz = Summe beider, nicht eine einzelne Gebuehren-Zeile
    els = {r["el"] for r in rows}
    if {"us-gaap_InterestIncomeExpenseNet", "us-gaap_NoninterestIncome"} & els and "us-gaap_Revenues" not in els \
            and "us-gaap_RevenuesNetOfInterestExpense" not in els:
        return None
    cand = [(abs(next(iter(r["vals"].values()))), r["el"][len("us-gaap_"):]) for r in rows
            if r["el"].startswith("us-gaap_") and r["el"][len("us-gaap_"):] in DUR["rev"] and r["vals"]]
    return max(cand)[1] if cand else None


def _report_capex(cik: int, need: set[str], fy_all: list) -> pd.DataFrame:
    """Investitionen aus den Jahresberichten (berichte.py) fuer die Geschaeftsjahre ohne Standardposten, auf das
    Geschaeftsjahresende von companyfacts gelegt (Abweichung bis 10 Tage); Fehler beim Abruf -> keine Angabe."""
    try:
        import berichte
        got = berichte.capex_by_year(cik, need=need)
    except Exception:
        return pd.DataFrame(columns=["val", "filed", "val0", "filed0"])
    rows = []
    for d, v in got.items():
        e = next((x for x in fy_all if abs((x - pd.Timestamp(d)).days) <= 10), None)
        if e is not None and str(e.date()) in need:
            rows.append((e, v["val"], pd.Timestamp(v["filed"]), v["val0"], pd.Timestamp(v["filed0"])))
    if not rows:
        return pd.DataFrame(columns=["val", "filed", "val0", "filed0"])
    return pd.DataFrame(rows, columns=["end", "val", "filed", "val0", "filed0"]).set_index("end").sort_index()


_EMPTY = ["val", "filed", "val0", "filed0"]


def _rows(facts: dict, concept: str, units=("USD",)) -> pd.DataFrame:
    """Alle Meldungen eines Postens aus Quartals- und Jahresberichten: Beginn, Ende, Wert, Einreichung."""
    g = facts.get("us-gaap", {}).get(concept)
    if not g:
        return pd.DataFrame(columns=["s", "e", "v", "f"])
    rows = [(x.get("start"), x["end"], float(x["val"]), x["filed"]) for u, vals in g["units"].items() if u in units
            for x in vals if str(x.get("form", "")).startswith(("10-Q", "10-K"))]
    d = pd.DataFrame(rows, columns=["s", "e", "v", "f"])
    for c in ("s", "e", "f"):
        d[c] = pd.to_datetime(d[c])
    return d


def _ttm(facts: dict, concepts: list[str]) -> pd.DataFrame:
    """Werte der letzten 12 Monate je Quartalsende, aus den SEC-Meldungen der Quartals- (10-Q) und Jahresberichte (10-K):
    am Geschaeftsjahresende = Jahreswert; sonst letztes Geschaeftsjahr + laufendes Jahr bis zum Quartal - gleicher
    Zeitraum des Vorjahres. Bekannt ab Einreichung des Quartalsberichts (nur damals bereits gemeldete Werte)."""
    best: dict = {}
    for prio, c in enumerate(concepts):
        d = _rows(facts, c)
        if d.empty or d["s"].isna().all():
            continue
        d = d.dropna(subset=["s"])
        d["dur"] = (d["e"] - d["s"]).dt.days
        fy = d[d["dur"].between(340, 380)]
        ytd = d[d["dur"].between(80, 300)]
        cand = []
        for e, grp in fy.groupby("e"):
            r = grp.sort_values("f").iloc[0]
            cand.append((e, r["v"], r["f"]))
        for (st, e), grp in ytd.groupby(["s", "e"]):
            r = grp.sort_values("f").iloc[0]                      # Erstveroeffentlichung
            fyp = fy[((fy["e"] - (st - pd.Timedelta(days=1))).dt.days.abs() <= 7) & (fy["f"] <= r["f"])]
            prev = ytd[((ytd["e"] - (e - pd.DateOffset(years=1))).dt.days.abs() <= 10) &
                       ((ytd["dur"] - (e - st).days).abs() <= 10) & (ytd["f"] <= r["f"])]
            if fyp.empty or prev.empty:
                continue
            cand.append((e, fyp.sort_values("f").iloc[-1]["v"] + r["v"] - prev.sort_values("f").iloc[-1]["v"], r["f"]))
        for e, v, f in cand:
            cur = best.get(e)
            if cur is None or prio < cur[0] or (prio == cur[0] and f < cur[2]):
                best[e] = (prio, v, f)
    if not best:
        return pd.DataFrame(columns=_EMPTY)
    out = pd.DataFrame([(e, v, f, v, f) for e, (_, v, f) in best.items()], columns=["end"] + _EMPTY).set_index("end").sort_index()
    return out


def _qinst(facts: dict, concepts: list[str], ends) -> pd.DataFrame:
    """Bilanzwerte (Stichtag) an den Quartalsenden, Erstveroeffentlichung."""
    best: dict = {}
    for prio, c in enumerate(concepts):
        d = _rows(facts, c)
        if d.empty:
            continue
        d = d[d["s"].isna() & d["e"].isin(ends)]
        for e, grp in d.groupby("e"):
            r = grp.sort_values("f").iloc[0]
            cur = best.get(e)
            if cur is None or prio < cur[0]:
                best[e] = (prio, r["v"], r["f"])
    if not best:
        return pd.DataFrame(columns=_EMPTY)
    return pd.DataFrame([(e, v, f, v, f) for e, (_, v, f) in best.items()], columns=["end"] + _EMPTY).set_index("end").sort_index()


def _qshares(facts: dict) -> pd.DataFrame:
    """Verwaesserte Aktienanzahl je Quartal (3-Monats-Durchschnitt), Erstveroeffentlichung."""
    best: dict = {}
    for prio, c in enumerate(DUR["shares"]):
        d = _rows(facts, c, units=("shares",)).dropna(subset=["s"])
        if d.empty:
            continue
        d = d[(d["e"] - d["s"]).dt.days.between(80, 100)]
        for e, grp in d.groupby("e"):
            r = grp.sort_values("f").iloc[0]
            cur = best.get(e)
            if cur is None or prio < cur[0]:
                best[e] = (prio, r["v"], r["f"])
    if not best:
        return pd.DataFrame(columns=_EMPTY)
    return pd.DataFrame([(e, v, f, v, f) for e, (_, v, f) in best.items()], columns=["end"] + _EMPTY).set_index("end").sort_index()


def fundamentals(cik: int, refresh: bool) -> dict | None:
    """Jahreszahlen einer Firma (aus dem SEC-Zwischenspeicher, sonst neu von der SEC)."""
    SEC_DIR.mkdir(parents=True, exist_ok=True)
    path = SEC_DIR / f"{cik}.json"
    if path.exists() and time.time() - path.stat().st_mtime < SEC_MAX_AGE_DAYS * 86400 and not refresh:
        cached = json.loads(path.read_text())
        if cached.get("_v") == CACHE_VERSION:
            return cached
    try:
        facts = _facts(cik)
    except Exception:
        return json.loads(path.read_text()) if path.exists() else None
    out = {}
    A = lambda cs, inst=False, fy=None: _annual(facts, cs, instant=inst, fy_ends=fy)  # noqa: E731
    for k, cs in DUR.items():
        out[k] = A(cs)
    # Posten, die je nach Branche aus mehreren SEC-Angaben bestehen (richtiger Posten statt eines Teilpostens):
    # Umsatz von Banken ohne Umsatz-Summe = Zinsueberschuss + uebrige Ertraege (sonst waeren es nur die Gebuehren)
    rev_std = _prefer(A(["Revenues"]), A(["RevenuesNetOfInterestExpense"]),
                      _combine(A(["InterestIncomeExpenseNet"]), A(["NoninterestIncome"])), A(DUR["rev"]))
    rc = _report_rev_concept(cik)   # Umsatzposten, der tatsaechlich in der GuV steht, hat Vorrang
    out["rev"] = _prefer(A([rc]), rev_std) if rc else rev_std
    # Nettogewinn der Aktionaere: ohne Anteil Dritter, falls nur der Gesamtgewinn gemeldet ist
    out["ni"] = _prefer(A(["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"]),
                        _combine(A(["ProfitLoss"]), A(["NetIncomeLossAttributableToNoncontrollingInterest"]), -1), A(["ProfitLoss"]))
    # Investitionen: Sachanlagen-Posten; fehlt er, die Einzelposten, unter denen die Firma investiert (sonstige Sachanlagen,
    # Oel/Gas-Anlagen, Immobilien-Entwicklung, Verbesserungen ...), ohne Ueberschneidung summiert; Immobilien-/Firmenkaeufe
    # zaehlen nicht. Dazu separat gemeldete Bauinvestitionen (v. a. Versorger).
    oil = _prefer(A(["PaymentsToAcquireOilAndGasPropertyAndEquipment"]), A(["PaymentsToExploreAndDevelopOilAndGasProperties"]),
                  A(["PaymentsToAcquireOilAndGasProperty"]))
    parts = oil
    for c in ("PaymentsToAcquireOtherPropertyPlantAndEquipment", "PaymentsToAcquireOtherProductiveAssets", "PaymentsForCapitalImprovements",
              "PaymentsToDevelopRealEstateAssets", "PaymentsToAcquireMachineryAndEquipment", "PaymentsToAcquireBuildings",
              "PaymentsToDevelopSoftware"):
        parts = _add_opt(parts, A([c]))
    # Plausibilitaet der Ersatzposten: unter 30 % der Abschreibungen ist die Zeile offensichtlich unvollstaendig (Hauptposten
    # unter firmeneigenem Namen) -> verworfen, lieber keine Angabe als ein zu hoher Free Cashflow
    dep = A(["Depreciation", "DepreciationDepletionAndAmortization", "DepreciationAndAmortization",
             "DepreciationAmortizationAndAccretionNet"])
    dv = dep["val"].reindex(parts.index).astype(float)
    parts = parts[~(parts["val"].astype(float).abs() < 0.3 * dv.abs())]
    std, cip = A(DUR["capex"]), A(["PaymentsForConstructionInProcess"])
    std_full = _prefer(_combine(std, cip), std)
    # fehlt der Standardposten: Investitionszeile direkt aus dem Jahresbericht (auch firmeneigene Posten), nur wenn eindeutig
    fy_all = sorted(set(out["rev"].index) | set(out["ni"].index))
    need = {str(e.date()) for e in fy_all if e not in std_full.index and e.year >= 2009}
    rep_df = _report_capex(cik, need, fy_all) if need else std.iloc[:0]
    out["capex"] = _prefer(std_full, rep_df, _prefer(_combine(parts, cip), parts, cip))
    fy_ends = set(str(x.date()) for k in ("rev", "ni") for x in out[k].index)
    for k, cs in INST.items():
        out[k] = A(cs, True, fy_ends)
    # Eigenkapital der Aktionaere: falls nur inkl. Anteil Dritter gemeldet, diesen Anteil abziehen
    out["equity"] = _prefer(A(["StockholdersEquity"], True, fy_ends),
                            _combine(A(["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], True, fy_ends),
                                     A(["MinorityInterest"], True, fy_ends), -1),
                            A(["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], True, fy_ends))
    # Letzte 12 Monate (Quartalsberichte) fuer die Bewertung ueber die Zeit und heute
    # Umsatz der letzten 12 Monate in derselben Rangfolge wie der Jahreswert (GuV-Posten, Revenues, Bank-Formel, Rest)
    out["t_rev"] = _prefer(*([_ttm(facts, [rc])] if rc else []), _ttm(facts, ["Revenues"]), _ttm(facts, ["RevenuesNetOfInterestExpense"]),
                           _combine(_ttm(facts, ["InterestIncomeExpenseNet"]), _ttm(facts, ["NoninterestIncome"])),
                           _ttm(facts, DUR["rev"]))
    for k, cs in (("ni", ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss"]),
                  ("ocf", DUR["ocf"]), ("capex", DUR["capex"]), ("cip", ["PaymentsForConstructionInProcess"]),
                  ("div", DUR["div"]), ("ebit", DUR["ebit"]), ("da", DUR["da"])):
        out["t_" + k] = _ttm(facts, cs)
    q_ends = set(out["t_ni"].index) | set(out["t_rev"].index)
    for k in ("ltd", "ltd_nc", "ltd_c", "std", "cash"):
        out["q_" + k] = _qinst(facts, INST[k], q_ends)
    out["q_equity"] = _prefer(_qinst(facts, ["StockholdersEquity"], q_ends),
                              _combine(_qinst(facts, ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], q_ends),
                                       _qinst(facts, ["MinorityInterest"], q_ends), -1))
    out["q_shares"] = _qshares(facts)
    ser = {k: {"end": [str(x.date()) for x in d.index], "val": d["val"].tolist(), "filed": [str(x.date()) for x in d["filed"]],
               "val0": d["val0"].tolist(), "filed0": [str(x.date()) for x in d["filed0"]]} for k, d in out.items()}
    ser["_v"] = CACHE_VERSION
    path.write_text(json.dumps(ser))
    time.sleep(0.15)  # SEC: hoechstens 10 Abfragen je Sekunde
    return ser


def prices(tickers: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """Monatsschlusskurse (split-bereinigt), Splits je Tag, letzter Tageskurs und dessen Datum."""
    import yfinance as yf
    yt = [t.replace(".", "-") for t in tickers]
    m = yf.download(yt, period="max", interval="1mo", auto_adjust=False, actions=True, progress=False, threads=True, group_by="column")
    close = m["Close"].copy()
    splits = m["Stock Splits"].copy() if "Stock Splits" in m else pd.DataFrame(index=close.index, columns=close.columns)
    dly = yf.download(yt, period="10d", interval="1d", auto_adjust=False, progress=False, threads=True, group_by="column")["Close"]
    last = dly.ffill().iloc[-1]
    last_d = dly.apply(lambda c: c.last_valid_index())
    for f in (close, splits):
        f.columns = [c.replace("-", ".") for c in f.columns]
        f.index = pd.DatetimeIndex(f.index).tz_localize(None) if getattr(f.index, "tz", None) else pd.DatetimeIndex(f.index)
    last.index = [c.replace("-", ".") for c in last.index]
    last_d.index = [c.replace("-", ".") for c in last_d.index]
    return close, splits, last, last_d


# ------------------------------------------------------------------ Kennzahlen
def _s(f: dict, k: str) -> pd.DataFrame:
    x = f.get(k) or {"end": [], "val": [], "filed": [], "val0": [], "filed0": []}
    d = pd.DataFrame({"val": x["val"], "filed": pd.to_datetime(x["filed"]), "val0": x.get("val0", x["val"]),
                      "filed0": pd.to_datetime(x.get("filed0", x["filed"]))}, index=pd.to_datetime(x["end"]))
    return d[~d.index.duplicated(keep="last")].sort_index()


def split_factor(splits: pd.Series, after: pd.Timestamp) -> float:
    """Produkt der Splits NACH einem Datum (z. B. 4:1 -> 4). Aktienzahl x Faktor = heutige Aktienbasis."""
    if splits is None or not len(splits):
        return 1.0
    s = splits[(splits.index > after) & (splits > 0)]
    return float(np.prod(s.values)) if len(s) else 1.0


def checked_shares(shares: pd.Series, ni: pd.Series, eps: pd.Series) -> pd.Series:
    """Aktienzahl gegen Nettogewinn / EPS pruefen: fehlt sie oder weicht sie um mehr als Faktor 2 ab
    (z. B. falsche Einheit in der SEC-Meldung), wird Nettogewinn / EPS verwendet."""
    implied = (ni / eps.where(eps.abs() >= 0.01)).where(lambda x: x > 0)
    ratio = shares / implied
    bad = shares.isna() | (shares <= 0) | ((ratio < 0.5) | (ratio > 2)).fillna(False)
    return shares.where(~bad, implied)


def yahoo_shares(ticker: str, splits: pd.Series) -> pd.Series | None:
    """Gesamt-Aktienzahl ueber die Zeit von Yahoo (alle Aktiengattungen, in die gehandelte Aktie umgerechnet), auf die
    heutige Split-Basis gebracht. Einzelne Ausreisser (> 50 % vom gleitenden Median) werden verworfen."""
    import yfinance as yf
    try:
        h = yf.Ticker(ticker.replace(".", "-")).get_shares_full(start="2009-01-01")
    except Exception:
        return None
    if h is None or not len(h):
        return None
    h = pd.Series(h.values, index=pd.DatetimeIndex(h.index).tz_localize(None) if h.index.tz else pd.DatetimeIndex(h.index)).astype(float)
    h = h[h > 0].sort_index()
    h = h[~h.index.normalize().duplicated(keep="last")]
    med = h.rolling(7, center=True, min_periods=1).median()
    h = h[(h / med).between(0.5, 1.5)]
    if not len(h):
        return None
    return h * pd.Series([split_factor(splits, d) for d in h.index], index=h.index)


def ttm_base(f: dict, base_fy: pd.DataFrame, splits: pd.Series) -> pd.DataFrame:
    """Bewertungsgrundlage je Quartalsbericht: Gewinn, Umsatz, Cashflows, Dividenden, EBITDA der letzten 12 Monate,
    Bilanz zum Quartalsende, Aktienanzahl des Quartals - jeweils ab Einreichung des Berichts. Fehlt ein Wert im
    Quartal, gilt der zuletzt bekannte Wert (hoechstens 4 Meldungen alt); ohne Quartalsdaten bleibt es beim
    Geschaeftsjahr. Spalten wie base_fy."""
    t = {k: _s(f, "t_" + k) for k in ("rev", "ni", "ocf", "capex", "cip", "div", "ebit", "da")}
    q = {k: _s(f, "q_" + k) for k in ("equity", "ltd", "ltd_nc", "ltd_c", "std", "cash", "shares")}
    ends = sorted(set(t["ni"].index) | set(t["rev"].index))
    if not ends:
        return base_fy
    idx = pd.DatetimeIndex(ends)
    v = lambda d: d["val0"].reindex(idx).astype(float)  # noqa: E731
    filed = pd.concat([t[k]["filed0"].reindex(idx) for k in ("rev", "ni")], axis=1).min(axis=1)
    capex = v(t["capex"]).add(v(t["cip"]), fill_value=0).where(v(t["capex"]).notna() | v(t["cip"]).notna())
    debt = v(q["ltd"]).fillna(v(q["ltd_nc"]).fillna(0) + v(q["ltd_c"]).fillna(0)).add(v(q["std"]).fillna(0), fill_value=0)
    debt[v(q["ltd"]).isna() & v(q["ltd_nc"]).isna() & v(q["ltd_c"]).isna() & v(q["std"]).isna()] = np.nan
    fac = pd.Series([split_factor(splits, fd if pd.notna(fd) else e) for e, fd in zip(idx, filed)], index=idx)
    qb = pd.DataFrame({"ni": v(t["ni"]), "rev": v(t["rev"]), "fcf": v(t["ocf"]) - capex, "eq": v(q["equity"]),
                       "div": v(t["div"]).abs(), "ebitda": v(t["ebit"]) + v(t["da"]), "debt": debt,
                       "cash": v(q["cash"]), "shares": v(q["shares"]) * fac, "filed": filed}).dropna(subset=["filed"])
    qb["eps"] = np.nan
    # Plausibilitaet der Quartals-Aktienzahl gegen die (gepruefte) Jahres-Aktienzahl; Ausreisser -> Jahreswert
    fy_sh = base_fy["shares"].astype(float)
    if fy_sh.notna().any():
        p_ = base_fy["filed"].searchsorted(qb["filed"], side="right") - 1
        ref = pd.Series([fy_sh.iloc[i] if i >= 0 else np.nan for i in p_], index=qb.index)
        bad = ((qb["shares"] / ref) < 0.5) | ((qb["shares"] / ref) > 2)
        qb.loc[bad.fillna(False), "shares"] = np.nan
    both = pd.concat([qb, base_fy[~base_fy.index.isin(qb.index)]]).sort_values("filed")
    cols = ["ni", "rev", "fcf", "eq", "div", "ebitda", "debt", "cash", "shares"]
    both[cols] = both[cols].astype(float).ffill(limit=4)
    return both


def compute(f: dict, close: pd.Series, splits: pd.Series, alt_shares: pd.Series | None = None,
            sec_shares: bool = True, cpi: pd.Series | None = None) -> dict:
    """Kennzahlen einer Firma. alt_shares: Ersatz-Aktienzahl (heutige Split-Basis) fuer Monate ohne passende
    SEC-Aktienzahl; sec_shares=False: SEC-Aktienzahl gar nicht verwenden (andere Aktiengattung)."""
    v = {k: _s(f, k) for k in list(DUR) + list(INST)}
    ends = sorted(set(v["rev"].index) | set(v["ni"].index))
    if not ends:
        return {}
    idx = pd.DatetimeIndex(ends)
    col = lambda k: v[k]["val"].reindex(idx)  # noqa: E731
    filed = pd.concat([v[k]["filed"].reindex(idx) for k in ("rev", "ni")], axis=1).max(axis=1)
    rev, ni, ebit, ocf = col("rev"), col("ni"), col("ebit"), col("ocf")
    gross = col("gross").fillna(rev - col("cogs"))
    capex = col("capex")
    # Free Cashflow nur, wenn Investitionen gemeldet sind (fehlender Wert != 0, sonst viel zu hoher FCF)
    fcf = ocf - capex
    eq, assets, ca, cl = col("equity"), col("assets"), col("ca"), col("cl")
    debt = col("ltd").fillna(col("ltd_nc").fillna(0) + col("ltd_c").fillna(0)).add(col("std").fillna(0), fill_value=0)
    debt[(col("ltd").isna()) & (col("ltd_nc").isna()) & (col("ltd_c").isna()) & (col("std").isna())] = np.nan
    # Split-Umrechnung je Geschaeftsjahr: Splits nach dem Einreichungsdatum
    fac = pd.Series([split_factor(splits, fd if pd.notna(fd) else e) for e, fd in zip(idx, filed)], index=idx)
    shares = checked_shares(col("shares"), ni, col("eps")) * fac
    eps = col("eps") / fac
    div = col("div").abs()
    pos = lambda s: s.where(s > 0)  # noqa: E731
    yearly = {
        "rev": rev / 1e9, "rev_g": rev.pct_change(fill_method=None) * 100, "gm": gross / pos(rev) * 100, "om": ebit / pos(rev) * 100,
        "nm": ni / pos(rev) * 100, "ni": ni / 1e9, "eps": eps, "fcf": fcf / 1e9, "fcf_m": fcf / pos(rev) * 100,
        "roe": ni / pos(eq) * 100, "roa": ni / pos(assets) * 100, "de": debt / pos(eq), "cr": ca / pos(cl),
        "shares": shares / 1e9, "payout": div / pos(ni) * 100, "ebit": ebit / 1e9,
    }
    # Umsatzwachstum nur zwischen aufeinanderfolgenden Geschaeftsjahren (~1 Jahr Abstand)
    gap = pd.Series(idx, index=idx).diff().dt.days
    yearly["rev_g"] = yearly["rev_g"].where(gap.between(330, 400))
    # Bewertung je Monat: Werte der ERSTVEROEFFENTLICHUNG, gueltig ab deren Einreichungsdatum (kein Blick in die Zukunft)
    monthly = {}
    c = close.dropna()
    col0 = lambda k: v[k]["val0"].reindex(idx)  # noqa: E731
    filed0 = pd.concat([v[k]["filed0"].reindex(idx) for k in ("rev", "ni")], axis=1).min(axis=1)
    if len(c) and filed0.notna().any():
        fac0 = pd.Series([split_factor(splits, fd if pd.notna(fd) else e) for e, fd in zip(idx, filed0)], index=idx)
        ocf0, capex0 = col0("ocf"), col0("capex")
        fcf0 = ocf0 - capex0
        debt0 = col0("ltd").fillna(col0("ltd_nc").fillna(0) + col0("ltd_c").fillna(0)).add(col0("std").fillna(0), fill_value=0)
        base = pd.DataFrame({"ni": col0("ni"), "rev": col0("rev"), "fcf": fcf0, "eq": col0("equity"), "div": col0("div").abs(),
                             "ebitda": col0("ebit") + col0("da"), "debt": debt0, "cash": col0("cash").fillna(0),
                             "eps": col0("eps") / fac0,
                             "shares": checked_shares(col0("shares"), col0("ni"), col0("eps")) * fac0, "filed": filed0}).dropna(subset=["filed"])
        base = base.sort_values("filed")
        base_fy = base   # Geschaeftsjahre (fuer das Shiller-KGV)
        base = ttm_base(f, base, splits)   # Bewertung: letzte 12 Monate je Quartalsbericht, sonst Geschaeftsjahr
        lb = base.iloc[-1]                 # juengste Meldung -> heutige Bewertung
        lastq = {k: (float(lb[k]) if pd.notna(lb[k]) else None) for k in ("ni", "rev", "fcf", "eq", "div", "ebitda", "debt", "cash", "shares")}
        lastq["end"] = str(base.index[-1].date())
        m_idx = c.index
        pos_ = base["filed"].searchsorted(m_idx + pd.offsets.MonthEnd(0), side="right") - 1
        rows = [base.iloc[p] if p >= 0 else None for p in pos_]
        ok = [r is not None for r in rows]
        if any(ok):
            mi = m_idx[ok]
            r = pd.DataFrame([x for x in rows if x is not None], index=mi)
            # Aktienzahl der Jahresmeldung, umgerechnet auf heutige Splits -> mit split-bereinigtem Kurs multiplizierbar;
            # fehlt sie (oder passt die Gattung nicht), Ersatz-Aktienzahl zum Monatsende (nur bereits bekannte Werte)
            sh_m = pd.to_numeric(r["shares"], errors="coerce") if sec_shares else pd.Series(np.nan, index=mi)
            if alt_shares is not None and len(alt_shares):
                me = mi + pd.offsets.MonthEnd(0)
                pos_a = alt_shares.index.searchsorted(me, side="right") - 1
                asof = pd.Series([alt_shares.iloc[q] if q >= 0 else np.nan for q in pos_a], index=mi)
                sh_m = sh_m.fillna(asof)
            mcap = c.reindex(mi) * sh_m
            monthly = {
                "pe": mcap / pos(r["ni"]), "ps": mcap / pos(r["rev"]), "fcf_y": r["fcf"] / mcap * 100,
                "pb": mcap / pos(r["eq"]), "dy": r["div"] / mcap * 100,
            }
            monthly["dy"] = monthly["dy"].where(r["div"].notna())
            # EV/EBITDA: Enterprise Value = Boersenwert + Finanzschulden - Kasse (Bilanz des letzten Jahresberichts)
            ev = mcap + pd.to_numeric(r["debt"], errors="coerce").fillna(0) - pd.to_numeric(r["cash"], errors="coerce").fillna(0)
            monthly["ev_ebitda"] = ev / pos(pd.to_numeric(r["ebitda"], errors="coerce"))
            # Shiller-KGV: Kurs / Mittel der 10 zuletzt veroeffentlichten Jahres-EPS, inflationsbereinigt (CPI des Vormonats,
            # weil der CPI eines Monats erst im Folgemonat erscheint) - nur bei gleicher Aktiengattung wie der Kurs
            if cpi is not None and len(cpi) and sec_shares:
                cape = {}
                eps_b = base_fy[["eps", "filed"]].copy()
                eps_b["end"] = eps_b.index
                pos_fy = base_fy["filed"].searchsorted(mi + pd.offsets.MonthEnd(0), side="right") - 1
                for m, p_ in zip(mi, pos_fy):
                    last10 = eps_b.iloc[max(0, p_ - 9):p_ + 1]
                    if len(last10) < 10 or last10["eps"].isna().any():
                        continue
                    c_now = cpi.asof(m - pd.offsets.MonthBegin(1))
                    real = [e * c_now / cpi.asof(pd.Timestamp(end).to_period("M").to_timestamp()) for e, end in zip(last10["eps"], last10["end"])]
                    avg = float(np.mean(real))
                    if avg > 0 and np.isfinite(avg):
                        cape[m] = float(c.loc[m]) / avg
                if cape:
                    monthly["cape"] = pd.Series(cape)
    out = {}
    for k, s in yearly.items():
        s = s.replace([np.inf, -np.inf], np.nan).dropna()
        out[k] = {"d": [str(x.date()) for x in s.index], "v": [round(float(x), 4) for x in s.values]}
    for k, s in monthly.items():
        s = s.replace([np.inf, -np.inf], np.nan).dropna()
        out[k] = {"d": [str(x.date())[:7] for x in s.index], "v": [round(float(x), 4) for x in s.values]}
    # aktuelle Bewertung mit dem heutigen Kurs
    # heutige Bewertung nur mit der Aktienzahl des letzten Geschaeftsjahres (sonst veraltet)
    last_shares = shares.dropna() if sec_shares else shares.iloc[:0]
    out["_mcap_shares"] = float(last_shares.iloc[-1]) if len(last_shares) and last_shares.index[-1] == idx[-1] else None
    # letzte ueberhaupt gemeldete Aktienzahl (Ersatz, wenn die aktuelle fehlt): Wert, Geschaeftsjahresende, Einreichung
    out["_shares_any"] = ((float(last_shares.iloc[-1]), last_shares.index[-1], filed.get(last_shares.index[-1]))
                          if len(last_shares) else None)
    out["_last"] = {k: (float(s.dropna().iloc[-1]) if s.dropna().size else None) for k, s in
                    (("ni", ni), ("rev", rev), ("fcf", fcf), ("eq", eq), ("div", div))}
    # heutige EV/EBITDA und CAPE: Werte des letzten Geschaeftsjahres
    ebitda = ebit + col("da")
    out["_last"]["ebitda"] = float(ebitda.iloc[-1]) if pd.notna(ebitda.iloc[-1]) else None
    out["_last"]["debt"] = float(debt.iloc[-1]) if pd.notna(debt.iloc[-1]) else 0.0
    out["_last"]["cash"] = float(col("cash").iloc[-1]) if pd.notna(col("cash").iloc[-1]) else 0.0
    if "lastq" in locals():   # letzte 12 Monate (juengster Quartalsbericht) statt Geschaeftsjahr
        for k in ("ni", "rev", "fcf", "eq", "div", "ebitda"):
            out["_last"][k] = lastq[k]
        out["_last"]["debt"] = lastq["debt"] if lastq["debt"] is not None else 0.0
        out["_last"]["cash"] = lastq["cash"] if lastq["cash"] is not None else 0.0
        out["_ttm_end"] = lastq["end"]
        if sec_shares and lastq["shares"]:
            out["_mcap_shares"] = lastq["shares"]
    out["_cape_eps"] = None
    if cpi is not None and len(cpi) and sec_shares:
        e10 = eps.dropna().iloc[-10:]
        if len(e10) == 10 and e10.index[-1] == idx[-1]:
            c_now = float(cpi.iloc[-1])
            avg = float(np.mean([e * c_now / cpi.asof(d.to_period("M").to_timestamp()) for d, e in e10.items()]))
            out["_cape_eps"] = avg if avg > 0 else None
    out["_fy"] = str(idx[-1].date())
    return out


def _sig(x, n: int = 4):
    """Auf n signifikante Stellen runden (Anzeige braucht nicht mehr; spart Platz)."""
    return None if x is None or not np.isfinite(x) else float(f"{x:.{n}g}")


def pack(m: dict, kinds: dict) -> dict:
    """Ausgabeformat: Jahresreihen mit Datum je Wert (d, v); Monatsreihen kompakt als Startmonat m0 und
    lueckenlose Werteliste v (fehlende Monate = null)."""
    out = {}
    for k, s in m.items():
        if not s["d"]:
            continue
        if kinds.get(k) == "monat":
            per = pd.PeriodIndex(s["d"], freq="M")
            full = pd.period_range(per[0], per[-1], freq="M")
            vals = pd.Series(s["v"], index=per)
            vals = vals[~vals.index.duplicated(keep="last")].reindex(full)
            out[k] = {"m0": str(full[0]), "v": [None if pd.isna(x) else _sig(x) for x in vals]}
        else:
            out[k] = {"d": s["d"], "v": [_sig(x) for x in s["v"]]}
    return out


def forward_eps(tickers: list[str]) -> dict[str, float]:
    """Erwarteter Gewinn je Aktie fuer das naechste Geschaeftsjahr (Durchschnitt der Analystenschaetzungen, Yahoo
    'forwardEps'). Fehlende Werte werden ausgelassen."""
    import yfinance as yf
    from concurrent.futures import ThreadPoolExecutor

    def one(t):
        for _ in range(2):
            try:
                v = yf.Ticker(t.replace(".", "-")).info.get("forwardEps")
                return t, float(v) if v is not None and np.isfinite(float(v)) else None
            except Exception:
                time.sleep(2)
        return t, None
    with ThreadPoolExecutor(4) as ex:
        return {t: v for t, v in ex.map(one, tickers) if v is not None}


FINRA_DIR = ds.CACHE / "finra"
FINRA_URL = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"


def finra_short(ticker: str, max_age_days: float = 3) -> list[dict]:
    """Leerverkaufte Aktien (Short Interest) einer Aktie laut FINRA, zweimal im Monat seit 12/2017:
    [{"d": Stichtag, "q": Stueck, "dtc": Tage zum Eindecken}]. Zwischenspeicher 3 Tage."""
    import urllib.request
    FINRA_DIR.mkdir(parents=True, exist_ok=True)
    path = FINRA_DIR / f"{ticker}.json"
    if path.exists() and time.time() - path.stat().st_mtime < max_age_days * 86400:
        return json.loads(path.read_text())
    out = []
    for sym in dict.fromkeys([ticker, ticker.replace(".", "/"), ticker.replace(".", " "), ticker.replace(".", "")]):
        body = json.dumps({"limit": 5000, "compareFilters": [{"compareType": "EQUAL", "fieldName": "symbolCode", "fieldValue": sym}]}).encode()
        req = urllib.request.Request(FINRA_URL, data=body, headers={"Content-Type": "application/json", "Accept": "application/json"})
        try:
            rows = json.loads(urllib.request.urlopen(req, timeout=60).read() or b"[]")
        except Exception:
            if path.exists():
                return json.loads(path.read_text())
            raise
        if rows:
            out = sorted(({"d": r["settlementDate"], "q": r["currentShortPositionQuantity"], "dtc": r.get("daysToCoverQuantity")}
                          for r in rows if r.get("currentShortPositionQuantity") is not None), key=lambda x: x["d"])
            break
    path.write_text(json.dumps(out))
    return out


def short_series(rows: list[dict], shares: pd.Series, splits: pd.Series) -> tuple[dict, dict] | None:
    """Short-Quote (% der ausstehenden Aktien) und Tage zum Eindecken je FINRA-Stichtag. shares: Aktienanzahl
    (heutige Split-Basis) je Datum; die FINRA-Stueckzahl wird ebenfalls auf die heutige Split-Basis gebracht."""
    if not rows or shares is None or not len(shares.dropna()):
        return None
    sh = shares.dropna().sort_index()
    d, q, t = [], [], []
    for r in rows:
        dt = pd.Timestamp(r["d"])
        k = sh.index.searchsorted(dt, side="right") - 1
        base = sh.iloc[max(k, 0)]
        if not base or base <= 0:
            continue
        d.append(r["d"])
        # FINRA-Stichtag = Split-Tag: die Meldung zaehlt noch die Aktien vor dem Split -> Split ab diesem Tag einrechnen
        q.append(r["q"] * split_factor(splits, dt - pd.Timedelta(days=1)) / base * 100)
        t.append(r["dtc"])
    if not d:
        return None
    short = {"d": d, "v": q}
    dd = [x for x, y in zip(d, t) if y is not None]
    dtc = {"d": dd, "v": [y for y in t if y is not None]}
    return short, dtc


FPE_HIST = ds.CACHE / "forward_pe.json"


def backfill_fpe(tickers: list[str], hist: dict, today: str) -> int:
    """Verlauf des erwarteten KGV fuer die letzten 90 Tage nachtragen, wo er fehlt: Yahoo speichert die
    Analystenschaetzung fuer das naechste Geschaeftsjahr ('+1y') von heute und vor 7, 30, 60 und 90 Tagen; geteilt durch
    den Schlusskurs des jeweiligen Tages (split-bereinigt). Nur echte, damals gueltige Schaetzungen - nichts geschaetzt."""
    import yfinance as yf
    from concurrent.futures import ThreadPoolExecutor
    need = [t for t in tickers if len(hist.get(t, {})) < 3]
    if not need:
        return 0

    def trend(t):
        try:
            tr = yf.Ticker(t.replace(".", "-")).eps_trend
            return t, tr.loc["+1y"] if tr is not None and "+1y" in tr.index else None
        except Exception:
            return t, None
    with ThreadPoolExecutor(4) as ex:
        tr = dict(ex.map(trend, need))
    px = yf.download([t.replace(".", "-") for t in need], period="6mo", interval="1d", auto_adjust=False,
                     progress=False, threads=True, group_by="column")["Close"]
    if isinstance(px, pd.Series):
        px = px.to_frame(need[0].replace(".", "-"))
    px.index = pd.DatetimeIndex(px.index).tz_localize(None) if px.index.tz else pd.DatetimeIndex(px.index)
    n = 0
    for t in need:
        row, col = tr.get(t), t.replace(".", "-")
        if row is None or col not in px:
            continue
        c = px[col].dropna()
        for k, days in (("7daysAgo", 7), ("30daysAgo", 30), ("60daysAgo", 60), ("90daysAgo", 90)):
            eps = row.get(k)
            d = pd.Timestamp(today) - pd.Timedelta(days=days)
            c_d = c[c.index <= d]
            if eps is None or not np.isfinite(float(eps)) or float(eps) <= 0 or c_d.empty:
                continue
            day = str(c_d.index[-1].date())      # letzter Handelstag bis zu diesem Datum
            if day not in hist.setdefault(t, {}):
                hist[t][day] = round(float(c_d.iloc[-1]) / float(eps), 3)
                n += 1
    return n   # taeglich aufgezeichnetes erwartetes KGV je Aktie (kein freier Verlauf verfuegbar)


def main(refresh: bool = True) -> int:
    t0 = time.time()
    sp = sp500(refresh)
    close, splits, last, last_d = prices(sp["ticker"].tolist())
    try:   # US-Verbraucherpreise fuer das inflationsbereinigte Shiller-KGV
        cpi = ds.fred("CPIAUCSL", refresh).dropna()
        cpi.index = pd.DatetimeIndex(cpi.index).to_period("M").to_timestamp()
    except Exception as e:
        print(f"  ! CPI nicht verfügbar, ohne Shiller-KGV: {e}")
        cpi = None
    fwd = forward_eps(sp["ticker"].tolist())
    print(f"  Analystenschätzungen: {len(fwd)} Firmen · {time.time() - t0:.0f} s", flush=True)
    try:
        hist = json.loads(FPE_HIST.read_text()) if FPE_HIST.exists() else {}
    except Exception:
        hist = {}
    today = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    try:
        print(f"  Verlauf erwartetes KGV nachgetragen: {backfill_fpe(sp['ticker'].tolist(), hist, today)} Werte", flush=True)
    except Exception as e:
        print(f"  ! Nachtrag erwartetes KGV: {type(e).__name__}: {e}")
    index, chunks, failed = [], {}, []
    KINDS = {k: kind for k, _t, _u, kind, _e in METRICS}
    for i, r in enumerate(sp.itertuples()):
        try:
            f = fundamentals(r.cik, refresh=False)  # Zwischenspeicher bis 6 Tage, danach neu (s. fundamentals)
            if f is None:
                raise ValueError("keine SEC-Daten")
            cs = close[r.ticker] if r.ticker in close else pd.Series(dtype=float)
            sps = splits[r.ticker].fillna(0) if r.ticker in splits else pd.Series(dtype=float)
            sps = sps[sps > 0]
            sec_ok = r.ticker not in SEC_OTHER_CLASS
            m = compute(f, cs, sps, sec_shares=sec_ok, cpi=cpi)
            if not m:
                raise ValueError("keine Jahreszahlen")
            hint = None
            ys = None
            if m["_mcap_shares"] is None:
                # Aktienzahl fehlt im letzten Jahresbericht oder gilt fuer eine andere Gattung -> Ersatz
                ys = yahoo_shares(r.ticker, sps)
                why = SEC_OTHER_CLASS.get(r.ticker) or "der letzte SEC-Jahresbericht enthält keine passende Aktienzahl (z. B. Meldung je Aktiengattung)"
                if ys is not None:
                    m = compute(f, cs, sps, alt_shares=ys, sec_shares=sec_ok, cpi=cpi)
                    m["_mcap_shares"] = float(ys.iloc[-1])
                    hint = (f"Börsenwert und Bewertung mit der Gesamt-Aktienzahl von Yahoo (alle Aktiengattungen umgerechnet, "
                            f"Stand {ys.index[-1]:%d.%m.%Y}), weil {why}")
                elif m["_shares_any"] is not None:
                    val, fy_end, fd = m["_shares_any"]
                    alt = pd.Series([val], index=[fd if pd.notna(fd) else fy_end])
                    m = compute(f, cs, sps, alt_shares=alt, sec_shares=sec_ok, cpi=cpi)
                    m["_mcap_shares"] = val
                    hint = (f"Aktienzahl aus dem Jahresbericht für das Geschäftsjahr bis {fy_end:%d.%m.%Y} (neuere nicht verfügbar) – "
                            f"Bewertung entsprechend ungenauer; wird mit dem nächsten passenden Bericht aktualisiert")
                else:
                    hint = f"keine passende Aktienzahl verfügbar ({why}) – ohne Börsenwert und Bewertung"
            if not sec_ok:
                for k in ("eps", "shares"):   # je A-Aktie gemeldet -> wuerde mit dem B-Kurs verwechselt
                    m.pop(k, None)
            m.pop("_shares_any", None)
            px = float(last.get(r.ticker)) if pd.notna(last.get(r.ticker)) else None
            sh = m.pop("_mcap_shares")
            lastv = m.pop("_last")
            cape_eps = m.pop("_cape_eps", None)
            ttm_end = m.pop("_ttm_end", None)
            fy = m.pop("_fy")
            mcap = px * sh if px and sh else None
            now = {}
            if mcap:
                now = {"pe": mcap / lastv["ni"] if lastv["ni"] and lastv["ni"] > 0 else None,
                       "ps": mcap / lastv["rev"] if lastv["rev"] and lastv["rev"] > 0 else None,
                       "fcf_y": lastv["fcf"] / mcap * 100 if lastv["fcf"] is not None else None,
                       "pb": mcap / lastv["eq"] if lastv["eq"] and lastv["eq"] > 0 else None,
                       "dy": lastv["div"] / mcap * 100 if lastv["div"] is not None else None,
                       "ev_ebitda": (mcap + lastv["debt"] - lastv["cash"]) / lastv["ebitda"] if lastv["ebitda"] and lastv["ebitda"] > 0 else None}
            if px and cape_eps:
                now["cape"] = px / cape_eps
            fe = fwd.get(r.ticker)
            if px and fe and fe > 0:   # Yahoo-Schaetzung gilt je gehandelter Aktie
                now["fpe"] = px / fe
                hist.setdefault(r.ticker, {})[today] = round(now["fpe"], 3)
            if r.ticker in hist:   # aufgezeichneter Verlauf des erwarteten KGV
                h = sorted(hist[r.ticker].items())
                m["fpe"] = {"d": [d for d, _ in h], "v": [x for _, x in h]}
            # Leerverkaeufe (FINRA): Aktienanzahl aus Yahoo (mehrere Gattungen) bzw. Jahresbericht, heutige Split-Basis
            try:
                shs = ys if ys is not None else (pd.Series([x * 1e9 for x in m["shares"]["v"]], index=pd.to_datetime(m["shares"]["d"]))
                                                 if m.get("shares", {}).get("d") else None)
                sr = short_series(finra_short(r.ticker), shs, sps)
                if sr:
                    m["short"], m["dtc"] = sr
                    now["short"] = sr[0]["v"][-1]
                    if sr[1]["v"]:
                        now["dtc"] = sr[1]["v"][-1]
            except Exception as e:
                print(f"  ! Leerverkäufe {r.ticker}: {type(e).__name__}", flush=True)
            rec = {"t": r.ticker, "n": r.name, "s": r.sector, "i": r.industry, "px": _sig(px, 6) if px else None,
                   "pxd": str(last_d.get(r.ticker).date()) if pd.notna(last_d.get(r.ticker)) else None,
                   "mcap": _sig(mcap / 1e9) if mcap else None, "fy": fy, "now": {k: _sig(v) for k, v in now.items()},
                   "hint": hint, "ttm": ttm_end,
                   "m": pack(m, KINDS)}
            ch = r.ticker[0].upper()
            chunks.setdefault(ch, []).append(rec)
            index.append({"t": r.ticker, "n": r.name, "s": r.sector, "c": ch, "fy": fy, "mcap": rec["mcap"]})
        except Exception as e:
            failed.append(f"{r.ticker} ({type(e).__name__})")
            # trotzdem in die Liste (Kurschart ist da); Kennzahlen folgen mit dem ersten Jahresbericht
            px = float(last.get(r.ticker)) if pd.notna(last.get(r.ticker)) else None
            rec = {"t": r.ticker, "n": r.name, "s": r.sector, "i": r.industry, "px": _sig(px, 6) if px else None,
                   "pxd": str(last_d.get(r.ticker).date()) if pd.notna(last_d.get(r.ticker)) else None,
                   "mcap": None, "fy": None, "now": {}, "m": {},
                   "hint": "noch kein Jahresbericht (10-K) bei der SEC, z. B. weil neu abgespalten oder neu gelistet – "
                           "Kennzahlen erscheinen automatisch mit dem ersten Jahresbericht"}
            ch = r.ticker[0].upper()
            chunks.setdefault(ch, []).append(rec)
            index.append({"t": r.ticker, "n": r.name, "s": r.sector, "c": ch, "fy": None, "mcap": None})
        if i % 50 == 0:
            print(f"  {i}/{len(sp)} … {time.time() - t0:.0f} s", flush=True)
    if len(index) - len(failed) < 450:   # zu wenige Firmen: alten Stand NICHT ueberschreiben
        print(f"FEHLER: nur {len(index) - len(failed)} Firmen mit Daten – Dateien nicht geschrieben")
        return 1
    try:
        FPE_HIST.write_text(json.dumps(hist))
    except Exception as e:
        print(f"  ! Verlauf erwartetes KGV nicht gespeichert: {e}")
    (OUT / "firmen").mkdir(parents=True, exist_ok=True)
    for ch, recs in chunks.items():
        (OUT / "firmen" / f"{ch}.json").write_text(ds.to_json({"firms": recs}), encoding="utf-8")
    meta = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"), "firms": index, "failed": failed,
            "metrics": [{"id": k, "title": t, "unit": u, "kind": kind, "explain": e} for k, t, u, kind, e in METRICS],
            "sources": "SEC (Jahresberichte 10-K, XBRL), Kurse Yahoo Finance, S&P-500-Liste Wikipedia"}
    (OUT / "firmen_index.json").write_text(ds.to_json(meta), encoding="utf-8")
    print(f"{len(index)} Firmen, {len(failed)} ohne Daten" + (f": {', '.join(failed)}" if failed else "") + f" · {time.time() - t0:.0f} s")
    return 1 if len(index) - len(failed) < 450 else 0


if __name__ == "__main__":
    sys.exit(main(refresh="--cache" not in sys.argv))
