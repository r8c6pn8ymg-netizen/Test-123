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
import re
import sys
import time
import urllib.request
import zlib
from pathlib import Path

import data_sources as ds
import numpy as np
import pandas as pd

OUT = Path(__file__).parent / "output"
SEC_DIR = ds.CACHE / "sec"
SEC_UA = "makro-ml-cockpit dominikm2002@icloud.com"
SP500_URL = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
SEC_MAX_AGE_DAYS = 6
CACHE_VERSION = 23  # 23 = Umsatz auch fuer Jahre aus aelteren Berichten als beide Nachbarjahre laut GuV, Gegenprobe gegen jede gemeldete Jahresangabe (_jahreswerte), Umsatzwachstum aus einem Bericht (_rev_wachstum), Jahre fremder Vorgaenger nach umgekehrter Fusion entfernt (FREMD_BIS); 22 = Umsatz je Geschaeftsjahr laut GuV des Jahres (_guv_rev_jahr), GuV-Rangfolge (_guv_rev_pick), REIT-/Versorger-Posten, Gegenprobe gegen Teilposten (_rev_teilposten, z. B. General Mills); 21 = Beneish M-Score (Forderungen, Sachanlagen, Nutzungsrechte je Quartal, Vertriebs- und Verwaltungskosten sowie nicht-operatives Ergebnis 12 Monate); 17-20 = Altman Z-Score (Gewinnruecklagen, Verbindlichkeiten je Quartal, Gewinn vor Steuern und Zinsaufwand 12 Monate, Ersatzposten); 16 = Quartalsreihen fuer den Piotroski F-Score (Bilanzsumme, Umlaufvermoegen, kurzfr. Verbindlichkeiten, Leasing, Bruttogewinn 12 Monate); 12-15 = Gewinn der Muttergesellschaft ohne Minderheiten (ProfitLoss nur mit EPS-Probe derselben Basis und Einreichung); 11 = Bilanzposten je Stichtag, 12-Monats-EPS, Deckblatt-Aktien (Audit 2); 10 = 10 = Bank-Umsatz auch fuer 12 Monate; 9 = letzte 12 Monate aus Quartalsberichten; 8 = Umsatzposten laut GuV des Jahresberichts; 7 = mit Abschreibungen (EBITDA); Zwischenspeicher-Format (2 = Erstveroeffentlichung, 3 = Basis-Aktienzahl, 4/5 = Posten, 6 = Jahresberichte)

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
    "div": ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock", "PaymentsOfOrdinaryDividends"],  # z. B. JNJ nur Ordinary
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted",
               "WeightedAverageNumberOfSharesOutstandingBasic"],
    # EVA/MVA (seit 27.12.2026, ohne neue Zwischenspeicher-Version: fehlt ein Posten in einer aelteren Datei, bleibt er
    # leer, bis die Datei nach spaetestens SEC_MAX_AGE_DAYS neu geladen wird)
    "pretax": ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
               "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"],
    "tax": ["IncomeTaxExpenseBenefit"],
    "int": ["InterestExpenseNonoperating", "InterestExpense", "InterestAndDebtExpense", "InterestExpenseDebt"],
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
    # Substanz- und Liquidationswert, Tobins Q (seit 27.12.2026, wie oben ohne neue Zwischenspeicher-Version)
    "liab": ["Liabilities"],
    "gw": ["Goodwill"],
    "intang": ["IntangibleAssetsNetExcludingGoodwill", "FiniteLivedIntangibleAssetsNet"],
}

PIO_Q = {  # Bilanzposten je Quartalsende fuer den Piotroski F-Score
    "assets": ["Assets"], "ca": ["AssetsCurrent"], "cl": ["LiabilitiesCurrent"],
    "ltd_nc2": ["LongTermDebtNoncurrent"], "ltdcl": ["LongTermDebtAndCapitalLeaseObligations"], "ltd2": ["LongTermDebt"],
    "ltd_c2": ["LongTermDebtCurrent"], "oll": ["OperatingLeaseLiabilityNoncurrent"], "fll": ["FinanceLeaseLiabilityNoncurrent"],
    # Altman Z-Score: Gewinnruecklagen, Verbindlichkeiten (sonst Bilanzsumme der Passivseite - Eigenkapital inkl. Dritter)
    "re": ["RetainedEarningsAccumulatedDeficit", "RetainedEarningsUnappropriated"], "liab": ["Liabilities"], "le": ["LiabilitiesAndStockholdersEquity"],
    "eqt": ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], "eqp": ["StockholdersEquity"],
    "mi": ["MinorityInterest"],
    # Beneish M-Score: Forderungen, Sachanlagen, Nutzungsrechte aus operativem Leasing
    "rec": ["AccountsReceivableNetCurrent", "ReceivablesNetCurrent", "AccountsNotesAndLoansReceivableNetCurrent"],
    "ppe": ["PropertyPlantAndEquipmentNet",
            "PropertyPlantAndEquipmentAndFinanceLeaseRightOfUseAssetAfterAccumulatedDepreciationAndAmortization"],
    "rou": ["OperatingLeaseRightOfUseAsset"],
    # Dechow F-Score (seit 27.12.2026, ohne neue Zwischenspeicher-Version): Vorraete
    "inv": ["InventoryNet"],
}
# Dechow F-Score: Ausgabe von Aktien bzw. Schulden im Jahr (Mittelzufluss laut Kapitalflussrechnung, 12 Monate)
DS_ISS_EQ = ["ProceedsFromIssuanceOfCommonStock", "ProceedsFromStockOptionsExercised", "ProceedsFromIssuanceOrSaleOfEquity"]
DS_ISS_DEBT = ["ProceedsFromIssuanceOfLongTermDebt", "ProceedsFromIssuanceOfDebt", "ProceedsFromIssuanceOfSeniorLongTermDebt",
               "ProceedsFromIssuanceOfUnsecuredDebt", "ProceedsFromConvertibleDebt", "ProceedsFromIssuanceOfCommercialPaper"]
MS_SGA = ["SellingGeneralAndAdministrativeExpense"]
MS_SGA_PARTS = (["GeneralAndAdministrativeExpense"], ["SellingAndMarketingExpense", "SellingExpense", "MarketingExpense"])
MS_NOI = ["NonoperatingIncomeExpense"]
AZ_PRETAX = ["IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
             "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"]
AZ_INT = ["InterestExpenseNonoperating", "InterestExpense", "InterestAndDebtExpense", "InterestExpenseDebt", "InterestExpenseBorrowings"]
AZ_INTN = ["InterestIncomeExpenseNonoperatingNet", "InterestIncomeExpenseNet"]   # nur Zinssaldo gemeldet (negativ = Aufwand)

# ------------------------------------------------------------------ Schulden- und EV-Posten (Audit 2, Plan 2.1 und 2.3)
# Familien langfristiger Schulden: (Gesamt inkl. faelliger Teile, Teil langfristig, Teil faellig). Empirisch belegt
# (Stichprobe 120 Firmen): Gesamt = Teil langfristig + Teil faellig. LongTermDebt ohne, ...CapitalLease... mit
# Finanzierungsleasing.
DEBT_FAM = {"LTD": ("LongTermDebt", "LongTermDebtNoncurrent", "LongTermDebtCurrent"),
            "CLO": ("LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities", "LongTermDebtAndCapitalLeaseObligations",
                    "LongTermDebtAndCapitalLeaseObligationsCurrent")}
DEBT_ALL = "DebtLongtermAndShorttermCombinedAmount"   # Gesamtsumme aller Finanzschulden: nur Gegenpruefung
DEBT_CUR = "DebtCurrent"                              # Gesamt kurzfristig: faellige Teile + kurzfristige Kredite + CP
ST_BOR, ST_CP = "ShortTermBorrowings", "CommercialPaper"   # CP ist Teil der kurzfristigen Kredite
DEBT_AMBIG = ["NotesAndLoansPayable", "ConvertibleNotesPayable", "ConvertibleNotesPayableCurrent"]  # nur mit Bilanzbeleg
BAL_TAGS = [DEBT_ALL, DEBT_CUR, ST_BOR, ST_CP, *[t for f in DEBT_FAM.values() for t in f], *DEBT_AMBIG]
EV_TAGS = {"cash": INST["cash"], "nci": ["MinorityInterest"], "pref": ["PreferredStockValue"],
           "sec": ["MarketableSecuritiesCurrent", "ShortTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesCurrent"],
           "oplease": ["OperatingLeaseLiability"], "finlease": ["FinanceLeaseLiability"],
           # Diskontierungsmodelle (seit 28.12.2026, ohne neue Zwischenspeicher-Version: kommen mit der naechsten
           # Aktualisierung einer Firmendatei, bis dahin fehlt der Schluessel und der Wert bleibt leer statt 0)
           "oplease_nc": ["OperatingLeaseLiabilityNoncurrent"], "oplease_c": ["OperatingLeaseLiabilityCurrent"],
           "pens_fs": ["DefinedBenefitPlanFundedStatusOfPlan"],
           "pens_bil": ["PensionAndOtherPostretirementDefinedBenefitPlansLiabilitiesNoncurrent",
                        "DefinedBenefitPensionPlanLiabilitiesNoncurrent"]}
# Aktiengattungen mit anderem Verhaeltnis als 1:1 (kuratiert, mit Quelle): EPS je Aktie der Gattung "eps_per",
# 1 Aktie dieser Gattung = "ratio" gehandelte Aktien
CLASS_RATIO = {"BRK.B": {"eps_per": "BRK.A", "ratio": 1500.0,
                         "quelle": "Berkshire Hathaway 10-K: eine Class-B-Aktie hat 1/1.500 der wirtschaftlichen Rechte einer "
                                   "Class-A-Aktie; der Gewinn je Aktie wird je Class-A-Äquivalent gemeldet"}}
# Finanzierungssparte: getrennte Schuldenbloecke in der Bilanz, Blockname zeigt Finanzierungsgeschaeft (Plan Phase 7)
FIN_ARM = re.compile(r"(financ|\bcredit\b|captive|leasing)", re.I)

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
    ("fscore", "Piotroski F-Score", "Punkte", "jahr",
     "Finanzielle Gesundheit in 9 Ja/Nein-Fragen nach Joseph Piotroski (2000), je Frage 1 Punkt. Rentabilität: 1 Rendite auf "
     "die Bilanzsumme (ROA) positiv, 2 operativer Cashflow positiv, 3 ROA höher als vor einem Jahr, 4 Cashflow größer als der "
     "Gewinn (Gewinnqualität). Finanzierung: 5 langfristige Schulden inkl. Leasing im Verhältnis zur mittleren Bilanzsumme "
     "nicht gestiegen, 6 Current Ratio gestiegen, 7 Aktienzahl nicht gestiegen. Effizienz: 8 Bruttomarge gestiegen, "
     "9 Kapitalumschlag (Umsatz ÷ Bilanzsumme vor einem Jahr) gestiegen. 7–9 = gut, 4–6 = mittel, 0–3 = schwach. "
     "Gerechnet wie bei GuruFocus: letzte 12 Monate und Bilanz zum Quartalsende, verglichen mit einem Jahr zuvor (Quartals- "
     "und Jahresberichte bei der SEC), ein Wert je Quartal. Meldet eine Firma einen Posten nicht (z. B. Banken: "
     "Umlaufvermögen, Bruttomarge), zählt die Frage nicht mit."),
    ("zscore", "Altman Z-Score", "Punkte", "jahr",
     "Insolvenzgefahr nach Edward Altman (1968) aus 5 Kennzahlen: Z = 1,2 × X1 + 1,4 × X2 + 3,3 × X3 + 0,6 × X4 + 1,0 × X5. "
     "X1 = Working Capital (Umlaufvermögen − kurzfristige Verbindlichkeiten) ÷ Bilanzsumme, X2 = Gewinnrücklagen ÷ "
     "Bilanzsumme, X3 = EBIT (Gewinn vor Steuern + Zinsaufwand, 12 Monate) ÷ Bilanzsumme, X4 = Börsenwert ÷ "
     "Verbindlichkeiten, X5 = Umsatz 12 Monate ÷ Bilanzsumme. Ab 2,99 sicher, 1,81 bis 2,99 Graubereich, bis 1,81 Gefahr. "
     "Gerechnet wie bei GuruFocus: Bilanz zum Quartalsende, 12 Monate aus den Quartals- und Jahresberichten bei der SEC, "
     "Börsenwert im Verlauf zum Monatsschluss des Quartals. Für Banken und Versicherungen nicht gedacht (dort fehlt "
     "meist das Umlaufvermögen, dann kein Wert)."),
    ("mscore", "Beneish M-Score", "Punkte", "jahr",
     "Hinweis auf geschönte Zahlen nach Messod Beneish (1999) aus 8 Kennzahlen, je jüngste 12 Monate bzw. Bilanz zum "
     "Quartalsende verglichen mit einem Jahr zuvor: M = −4,84 + 0,92 × DSRI (Forderungen je Umsatz) + 0,528 × GMI "
     "(Bruttomarge) + 0,404 × AQI (Anteil sonstiger Vermögenswerte) + 0,892 × SGI (Umsatzwachstum) + 0,115 × DEPI "
     "(Abschreibungsquote) − 0,172 × SGAI (Vertriebs- und Verwaltungskosten je Umsatz) + 4,679 × TATA (Gewinn ohne "
     "nicht-operatives Ergebnis minus operativer Cashflow, je Bilanzsumme) − 0,327 × LVGI (Verschuldung). Über −1,78 = "
     "wahrscheinlich Manipulation (Grenze wie GuruFocus), darunter unauffällig. Kein Beweis, nur ein statistischer Hinweis; "
     "starkes Wachstum hebt den Wert. Für Banken und Versicherungen nicht gedacht."),
    ("acc", "Accruals nach Sloan", "%", "jahr",
     "Wie viel des Gewinns nicht als Geld hereingekommen ist (Richard Sloan 1996): (Gewinn − operativer Cashflow) ÷ "
     "mittlere Bilanzsumme, je jüngste 12 Monate zum Quartalsende. Hohe positive Werte heißen: Der Gewinn besteht vor "
     "allem aus Buchungen (mehr Forderungen, Vorräte, Abgrenzungen) – solche Gewinne halten oft nicht, und Firmen mit "
     "den höchsten Accruals hatten in Studien danach schwächere Aktienrenditen. Negativ = mehr Geld als Gewinn (gut). "
     "Kein Beweis für Manipulation, aber das häufigste Warnzeichen. Für Banken und Versicherungen nicht gedacht."),
    ("dscore", "Dechow F-Score", "x", "jahr",
     "Wahrscheinlichkeit einer Bilanzmanipulation im Verhältnis zum Durchschnitt nach Patricia Dechow, Weili Ge, Chad "
     "Larson und Richard Sloan (2011), geschätzt an allen Fällen, in denen die SEC Bilanzmanipulation geahndet hat. "
     "Modell 1 mit 7 Kennzahlen, je 12 Monate bzw. Bilanz zum Quartalsende gegen ein Jahr zuvor: Accruals (Veränderung "
     "Eigenkapital ohne Kasse), Veränderung von Forderungen und Vorräten, Anteil „weicher“ Vermögenswerte (alles außer "
     "Sachanlagen und Kasse), Wachstum der Bareinnahmen, Veränderung der Gesamtkapitalrendite und ob Aktien oder Schulden "
     "ausgegeben wurden. F = 1 heißt durchschnittliches Risiko, über 1 erhöht, ab 1,85 deutlich, ab 2,45 hoch. Neuer und "
     "an mehr Fällen geschätzt als der Beneish M-Score. Kein Beweis, nur ein statistischer Hinweis; Finanzanlagen werden "
     "nicht getrennt gemeldet und hier nicht abgezogen. Für Banken und Versicherungen nicht gedacht."),
    ("shares", "Aktienanzahl (verwässert)", "Mrd.", "jahr",
     "Durchschnittliche Zahl der Aktien im Jahr, auf heutige Splits umgerechnet. Sinkt die Zahl, kauft das Unternehmen "
     "eigene Aktien zurück – jeder Aktionär besitzt dann einen größeren Anteil."),
    ("payout", "Ausschüttungsquote", "%", "jahr",
     "Welcher Teil des Gewinns als Dividende ausgezahlt wird. Berechnung: gezahlte Dividenden ÷ Nettogewinn. Beispiel: 40 % "
     "heißt, 40 $ von 100 $ Gewinn gehen als Dividende an die Aktionäre. Über 100 % = Dividende größer als der Gewinn."),
    ("pe", "KGV (Kurs-Gewinn-Verhältnis)", "x", "monat",
     "Wie viele Jahresgewinne der Aktienkurs kostet. Berechnung: Börsenwert ÷ Nettogewinn der letzten 12 Monate, der den "
     "Aktionären der Muttergesellschaft zusteht (ohne Anteil von Minderheitsgesellschaftern) "
     "(Börsenwert = Kurs × ausstehende Aktien laut Deckblatt des jüngsten Berichts; bei mehreren Aktiengattungen alle "
     "am Gewinn beteiligten Aktien, umgerechnet in gehandelte Aktien und bestätigt über Gewinn ÷ Gewinn je Aktie; letzte 12 Monate = letztes Geschäftsjahr + laufendes Jahr bis zum jüngsten "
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
     "Schulden finanziert ist – gut zum Vergleich mit anderen Firmen. Berechnung: Enterprise Value = Börsenwert + "
     "Finanzschulden (kurz- und langfristig, jeder Posten nur einmal) + Minderheitsanteile + Vorzugsaktien − Kasse − "
     "kurzfristige Wertpapiere, alles zum Stichtag derselben Bilanz; Leasingverbindlichkeiten aus operativem Leasing sind "
     "nicht enthalten. Geteilt durch EBITDA (operatives Ergebnis + Abschreibungen der letzten 12 Monate bis zu diesem "
     "Stichtag). Beispiel: 12 = der Unternehmenswert entspricht 12 Jahren operativem Gewinn vor Abschreibungen. Bei Banken "
     "und Versicherungen nicht sinnvoll; bei Konzernen mit eigener Finanzierungssparte (z. B. Autobanken) nicht "
     "vergleichbar und deshalb nicht ausgewiesen. Fehlt ein Bestandteil oder sind die Schulden nicht eindeutig, bleibt "
     "der Wert leer."),
    ("fcf_y", "Free-Cashflow-Rendite", "%", "monat",
     "Wie viel freies Geld das Unternehmen im Verhältnis zu seinem Börsenwert erwirtschaftet – wie eine Verzinsung. "
     "Berechnung: Free Cashflow der letzten 12 Monate ÷ Börsenwert. Beispiel: 4 % heißt, für 100 $ Börsenwert fallen 4 $ freies Geld im Jahr an. "
     "Höher = günstiger bewertet."),
    ("pb", "KBV (Kurs-Buchwert-Verhältnis)", "x", "monat",
     "Börsenwert im Verhältnis zum Eigenkapital laut Bilanz. Berechnung: Börsenwert ÷ Eigenkapital laut jüngster Bilanz (Quartalsbericht). Wichtig vor allem bei "
     "Banken und Versicherungen. Bei negativem Eigenkapital leer."),
    ("short", "Leerverkaufsquote (Short-Quote)", "%", "tag",
     "Anteil der Aktien, die gerade leerverkauft sind – also von Anlegern, die auf fallende Kurse setzen. Berechnung: "
     "leerverkaufte Aktien laut FINRA (US-Börsenaufsicht, Meldung der Broker zweimal im Monat) ÷ ausstehende Aktien der "
     "gehandelten Gattung laut Deckblatt des jüngsten Berichts vor dem Stichtag (höchstens 135 Tage alt; kein Wert, wenn "
     "sich die Aktienzahl bis zum nächsten Deckblatt um mehr als 10 % ändert). Beispiel: 12 % = jede achte Aktie ist leerverkauft. Ab etwa 10–15 % gilt sie als hoch: Steigt der Kurs, "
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


class _NoUSReport(Exception):
    """Kein US-Jahresbericht (10-K): Firma bleibt mit Kurschart in der Liste."""


# Indizes fuer die Auswahl im Reiter (Reihenfolge = Klickliste). Mitglieder laut Wikipedia wie beim S&P 500.
INDICES = [("SPX", "S&P 500"), ("NDX", "Nasdaq 100"), ("DJI", "Dow Jones"), ("DAX", "DAX"), ("SX5E", "Euro Stoxx 50"),
           ("N225", "Nikkei 225"), ("HSI", "Hang Seng")]
DAX_URL = "https://en.wikipedia.org/wiki/DAX"
# DAX-Firmen mit Jahresbericht bei der SEC (20-F): dort ueber den US-Ticker (ADR/NYSE) mit langer Historie
# (Deutsche Bank nicht: meldet den Gewinn der Aktionaere seit 2024 nicht mehr im SEC-Datensatz -> Yahoo)
DAX_SEC = {"SAP.DE": ("SAP", 1000184), "FME.DE": ("FMS", 1333141), "QIA.DE": ("QGEN", 1015820)}
# Uebrige DAX-Firmen: Zahlen von Yahoo Finance (stimmen in der Stichprobe exakt mit den Geschaeftsberichten ueberein,
# siehe pruefe_dax.py); Pseudo-Nummer statt SEC-CIK
YAHOO_BASE = 9_000_000_000
YAHOO_CIK: dict[int, str] = {}
PRIME_GICS = {"Automotive": "Consumer Discretionary", "Apparel": "Consumer Discretionary", "E-Commerce": "Consumer Discretionary",
              "Consumer goods": "Consumer Staples", "Consumer Goods": "Consumer Staples", "Chemicals": "Materials",
              "Construction Materials": "Materials", "Pharmaceuticals": "Health Care", "Healthcare": "Health Care",
              "Medical Equipment": "Health Care", "Biotech": "Health Care", "Financial Services": "Financials",
              "Insurance": "Financials", "Technology": "Information Technology", "Telecommunication": "Communication Services",
              "Utilities": "Utilities", "Real Estate": "Real Estate", "Logistics": "Industrials", "Industrials": "Industrials",
              "Aerospace & Defence": "Industrials", "Mechanical Engineering": "Industrials", "Distribution": "Industrials",
              "Energy technology": "Industrials"}
SX5E_URL = "https://en.wikipedia.org/wiki/EURO_STOXX_50"
N225_URL = "https://en.wikipedia.org/wiki/Nikkei_225"
HSI_URL = "https://en.wikipedia.org/wiki/Hang_Seng_Index"
# Boersenkuerzel (Yahoo-Endung) -> Handelswaehrung; nur Ticker mit diesen Endungen sind auslaendische Heimatboersen
# (US-Gattungen wie BRK.B haben ebenfalls einen Punkt)
EXCH_CUR = {"DE": "EUR", "PA": "EUR", "AS": "EUR", "MI": "EUR", "MC": "EUR", "BR": "EUR", "HE": "EUR",
            "T": "JPY", "HK": "HKD",
            # weitere europaeische Heimatboersen (alle_eu.py); London notiert meist in Pence (GBp)
            "L": "GBp", "SW": "CHF", "ST": "SEK", "CO": "DKK", "OL": "NOK", "VI": "EUR", "LS": "EUR", "IR": "EUR",
            "WA": "PLN", "AT": "EUR"}
TICKER_CUR: dict[str, str] = {}   # Handelswaehrung je Ticker, wenn sie von der ueblichen der Boerse abweicht (alle_eu.py)
# Nikkei 225: Branchen-Abschnitte der Wikipedia-Liste (Nikkei-Branchen) -> GICS-Sektor
N225_GICS = {"Air transport": "Industrials", "Automotive": "Consumer Discretionary", "Banking": "Financials",
             "Chemicals": "Materials", "Communications": "Communication Services", "Construction": "Industrials",
             "Electric machinery": "Information Technology", "Electric power": "Utilities", "Fishery": "Consumer Staples",
             "Foods": "Consumer Staples", "Gas": "Utilities", "Glass & ceramics": "Materials", "Insurance": "Financials",
             "Land transport": "Industrials", "Machinery": "Industrials", "Marine transport": "Industrials",
             "Mining": "Energy", "Nonferrous metals": "Materials", "Other financial services": "Financials",
             "Other manufacturing": "Industrials", "Petroleum": "Energy", "Pharmaceuticals": "Health Care",
             "Precision instruments": "Health Care", "Pulp & paper": "Materials", "Railway/bus": "Industrials",
             "Real estate": "Real Estate", "Retail": "Consumer Discretionary", "Rubber": "Consumer Discretionary",
             "Securities": "Financials", "Services": "Industrials", "Shipbuilding": "Industrials", "Steel": "Materials",
             "Textiles & apparel": "Consumer Discretionary", "Trading companies": "Industrials"}
# Hang Seng: Teilindex -> GICS; "Commerce & Industry" ist zu grob -> Sektor laut Yahoo (YF_GICS)
HSI_GICS = {"Finance": "Financials", "Properties": "Real Estate", "Utilities": "Utilities"}
YF_GICS = {"Technology": "Information Technology", "Communication Services": "Communication Services",
           "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples",
           "Healthcare": "Health Care", "Financial Services": "Financials", "Industrials": "Industrials",
           "Basic Materials": "Materials", "Energy": "Energy", "Utilities": "Utilities", "Real Estate": "Real Estate"}
NDX_URL = "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"
DJI_URL = "https://en.wikipedia.org/wiki/Template:Dow_Jones_Industrial_Average_companies"
SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
# Branchen der Nasdaq-Liste (ICB) auf die Namen der S&P-Liste (GICS); nur fuer Firmen ausserhalb des S&P 500
ICB_GICS = {"Technology": "Information Technology", "Telecommunications": "Communication Services",
            "Health Care": "Health Care", "Financials": "Financials", "Real Estate": "Real Estate",
            "Consumer Discretionary": "Consumer Discretionary", "Consumer Staples": "Consumer Staples",
            "Industrials": "Industrials", "Basic Materials": "Materials", "Energy": "Energy", "Utilities": "Utilities"}


def _cached_page(name: str, url: str, ua: str, refresh: bool) -> str:
    """Seite mit Tages-Zwischenspeicher; ohne Netz bleibt der letzte Stand (wie sp500)."""
    path = ds.CACHE / name
    if refresh or not path.exists() or time.time() - path.stat().st_mtime > 86400:
        try:
            path.write_bytes(_get(url, ua))
        except Exception:
            if not path.exists():
                raise
    return path.read_text(encoding="utf-8")


def _wiki_links(html: str) -> list[str]:
    """Artikel-Links (ohne Namensraum) in Reihenfolge, HTML-Entities aufgeloest."""
    import html as _h
    import urllib.parse
    out = []
    for x in re.findall(r'href="(?:https://en\.wikipedia\.org)?/wiki/([^"#:]+)"', html):
        x = _h.unescape(urllib.parse.unquote(x))
        if x not in out:
            out.append(x)
    return out


def sp_article_tickers(sp_html: str) -> dict[str, str]:
    """Wikipedia-Artikel -> Ticker aus der S&P-Tabelle (bei zwei Gattungen gilt die erste, z. B. GOOGL vor GOOG)."""
    tb = sp_html[sp_html.find('id="constituents"'):]
    tb = tb[:tb.find("</table>")]
    out: dict[str, str] = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if len(cells) < 2:
            continue
        links = _wiki_links(cells[1])
        if links:
            out.setdefault(links[0], re.sub(r"<[^>]+>", "", cells[0]).strip())
    return out


def ndx_members(html: str) -> pd.DataFrame:
    for t in pd.read_html(io.StringIO(html)):
        if "Ticker" in t.columns and "Company" in t.columns and len(t) >= 90:
            ic = next((c for c in t.columns if str(c).startswith("ICB Industry")), None)
            return pd.DataFrame({"ticker": t["Ticker"].astype(str).str.strip().str.replace(".", "-", regex=False),
                                 "name": t["Company"].astype(str).str.strip(),
                                 "icb": t[ic].astype(str).str.strip() if ic else ""})
    raise ValueError("Nasdaq-100-Tabelle nicht gefunden")


def dji_members(html: str, art2t: dict[str, str]) -> list[str]:
    """Dow-Mitglieder aus der Wikipedia-Navigationsleiste: Artikel -> Ticker ueber die S&P-Tabelle."""
    body = html[html.find("navbox-list"):]
    arts = [a for a in _wiki_links(body) if a in art2t]
    return [art2t[a] for a in arts]


def dax_members(html: str) -> pd.DataFrame:
    """DAX-Mitglieder aus der Wikipedia-Tabelle 'constituents': Yahoo-Ticker (z. B. SIE.DE), Name, Branche."""
    tb = html[html.find('id="constituents"'):]
    tb = tb[:tb.find("</table>")]
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S):
        cells = [_h_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) >= 4 and re.fullmatch(r"[A-Z0-9]{1,6}\.[A-Z]{2}", cells[0]):
            rows.append({"ticker": cells[0], "name": cells[2], "sector": PRIME_GICS.get(cells[3], cells[3] or "–")})
    return pd.DataFrame(rows)


def sx5e_members(html: str) -> pd.DataFrame:
    """Euro-Stoxx-50-Mitglieder aus der Wikipedia-Tabelle 'constituents': Yahoo-Ticker (z. B. ASML.AS), Name, Sektor
    (GICS; 'Communication' -> 'Communication Services')."""
    tb = html[html.find('id="constituents"'):]
    tb = tb[:tb.find("</table>")]
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S):
        cells = [_h_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(cells) >= 6 and re.fullmatch(r"[A-Z0-9-]{1,8}\.[A-Z]{2}", cells[0]):
            sec = cells[5].strip()
            rows.append({"ticker": cells[0], "name": cells[2],
                         "sector": "Communication Services" if sec == "Communication" else (sec or "–")})
    return pd.DataFrame(rows)


def n225_members(html: str) -> pd.DataFrame:
    """Nikkei-225-Mitglieder aus der Wikipedia-Liste (Abschnitt 'Components', je Branche eine Aufzaehlung
    'Name (TYO: 7203)'): Yahoo-Ticker 7203.T, Name, Sektor ueber N225_GICS."""
    i = html.find('id="Components"')
    j = html.find('id="See_also"', i)
    body = html[i:j if j > 0 else None]
    rows, sec = [], "–"
    for m in re.finditer(r'<h[34][^>]*id="([^"]+)"|<li[^>]*>((?:(?!<li[\s>]).)*?)</li>', body, re.S):
        if m.group(1):
            sec = N225_GICS.get(_h_text(m.group(1).replace("_", " ")), "–")
            continue
        t = _h_text(m.group(2))
        c = re.search(r"\(TYO:\s*([0-9][0-9A-Z]{3})\)", t)   # neue Kodes mit Buchstaben (285A)
        if c:
            rows.append({"ticker": c.group(1) + ".T", "name": t[:c.start()].strip(), "sector": sec})
    return pd.DataFrame(rows).drop_duplicates("ticker") if rows else pd.DataFrame(columns=["ticker", "name", "sector"])


def hsi_members(html: str) -> pd.DataFrame:
    """Hang-Seng-Mitglieder aus der Wikipedia-Tabelle 'constituents' ('SEHK: 5' -> Yahoo 0005.HK), Name, Teilindex
    (HSI_GICS; 'Commerce & Industry' -> Sektor spaeter laut Yahoo)."""
    tb = html[html.find('id="constituents"'):]
    tb = tb[:tb.find("</table>")]
    rows = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", tb, re.S):
        cells = [_h_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        m = re.fullmatch(r"SEHK:\s*(\d{1,5})", cells[0]) if cells else None
        if m and len(cells) >= 3:
            rows.append({"ticker": f"{int(m.group(1)):04d}.HK", "name": cells[1], "sector": HSI_GICS.get(cells[2], "")})
    return pd.DataFrame(rows)


def yahoo_sectors(tickers: list[str], refresh: bool) -> dict[str, str]:
    """GICS-Sektor laut Yahoo (info['sector'] ueber YF_GICS) je Ticker; Zwischenspeicher 30 Tage, ohne Netz der letzte
    Stand, sonst '–'."""
    path = ds.CACHE / "yahoo_sector.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    now = time.time()
    need = [t for t in tickers if refresh and now - old.get(t, {}).get("ts", 0) > 30 * 86400 or t not in old]
    if need:
        from concurrent.futures import ThreadPoolExecutor

        import yfinance as yf

        def one(t):
            try:
                return t, yf.Ticker(t).info.get("sector")
            except Exception:
                return t, None
        with ThreadPoolExecutor(4) as ex:
            for t, sec in ex.map(one, need):
                if sec:
                    old[t] = {"s": sec, "ts": now}
        path.write_text(json.dumps(old))
    return {t: YF_GICS.get(old.get(t, {}).get("s"), "–") for t in tickers}


def _h_text(x: str) -> str:
    import html as _h
    return _h.unescape(re.sub(r"<[^>]+>", "", x)).replace("\xa0", " ").strip()


def yahoo_sym(t: str) -> str:
    """Ticker fuer Yahoo: US-Gattungen mit Bindestrich (BRK.B -> BRK-B), Boersenkuerzel bleiben (SIE.DE)."""
    return t if exch(t) else t.replace(".", "-")


def exch(t: str) -> str | None:
    """Boersenkuerzel einer auslaendischen Heimatboerse (SIE.DE -> 'DE', 7203.T -> 'T'), sonst None (US-Ticker)."""
    m = re.search(r"\.([A-Z]{1,2})$", t)
    return m.group(1) if m and m.group(1) in EXCH_CUR else None


def _annual_form(cik: int) -> str | None:
    """Art des juengsten Jahresberichts bei der SEC: 10-K (US-Bilanzierung) oder 20-F/40-F (meist IFRS)."""
    s = json.loads(_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", SEC_UA))
    time.sleep(0.12)
    return next((f for f in s["filings"]["recent"]["form"] if f in ("10-K", "20-F", "40-F")), None)


def universe(refresh: bool) -> tuple[pd.DataFrame, list[str]]:
    """Alle Firmen des Reiters: S&P 500 plus Nasdaq-100-Firmen ausserhalb des S&P 500, Spalte idx = Indizes.
    Faellt eine Mitgliederliste aus, bleibt die Firma nur im S&P 500 (Meldung in missing)."""
    sp = sp500(refresh)
    sp["idx"] = [["SPX"] for _ in range(len(sp))]
    sp["form"] = "10-K"
    missing: list[str] = []
    ua = "Mozilla/5.0 (compatible; makro-ml-cockpit)"
    try:
        art2t = sp_article_tickers((ds.CACHE / "sp500_wiki.html").read_text(encoding="utf-8"))
        dji = dji_members(_cached_page("dji_wiki.html", DJI_URL, ua, refresh), art2t)
        if not 28 <= len(dji) <= 30:
            raise ValueError(f"{len(dji)} statt 30 Mitglieder erkannt")
        for i in sp.index[sp["ticker"].isin(dji)]:
            sp.at[i, "idx"] = sp.at[i, "idx"] + ["DJI"]
    except Exception as e:
        missing.append(f"Dow-Jones-Liste ({type(e).__name__}: {str(e)[:60]})")
    try:
        nd = ndx_members(_cached_page("ndx_wiki.html", NDX_URL, ua, refresh))
        for i in sp.index[sp["ticker"].isin(nd["ticker"])]:
            sp.at[i, "idx"] = sp.at[i, "idx"] + ["NDX"]
        extra = nd[~nd["ticker"].isin(sp["ticker"])]
        path = ds.CACHE / "sec_company_tickers.json"
        if refresh or not path.exists() or time.time() - path.stat().st_mtime > 6 * 86400:
            try:
                path.write_bytes(_get(SEC_TICKERS_URL, SEC_UA))
            except Exception:
                if not path.exists():
                    raise
        t2c = {v["ticker"].replace(".", "-"): int(v["cik_str"]) for v in json.loads(path.read_text()).values()}
        forms_path = ds.CACHE / "sec_annual_form.json"
        forms = json.loads(forms_path.read_text()) if forms_path.exists() else {}
        rows = []
        for r in extra.itertuples():
            cik = t2c.get(r.ticker)
            if cik is None:
                missing.append(f"{r.ticker} ohne SEC-Nummer")
                continue
            if refresh or str(cik) not in forms:
                try:
                    forms[str(cik)] = _annual_form(cik)
                except Exception:
                    forms.setdefault(str(cik), None)
            rows.append({"ticker": r.ticker, "name": r.name, "sector": ICB_GICS.get(r.icb, r.icb or "–"),
                         "industry": "", "cik": cik, "idx": ["NDX"], "form": forms[str(cik)]})
        forms_path.write_text(json.dumps(forms))
        if rows:
            sp = pd.concat([sp, pd.DataFrame(rows)], ignore_index=True)
    except Exception as e:
        missing.append(f"Nasdaq-100-Liste ({type(e).__name__}: {str(e)[:60]})")
    # Auslaendische Indizes: Firma je Heimat-Ticker einmal (z. B. SIE.DE in DAX und Euro Stoxx 50), Zahlen von Yahoo,
    # DAX_SEC-Firmen ueber den US-Ticker mit SEC-Jahresbericht
    foreign = [("DAX", "DAX-Liste", "dax_wiki.html", DAX_URL, dax_members, (38, 40)),
               ("SX5E", "Euro-Stoxx-50-Liste", "sx5e_wiki.html", SX5E_URL, sx5e_members, (48, 50)),
               ("N225", "Nikkei-225-Liste", "n225_wiki.html", N225_URL, n225_members, (220, 225)),
               ("HSI", "Hang-Seng-Liste", "hsi_wiki.html", HSI_URL, hsi_members, (70, 100))]
    for idx, label, fname, url, parse, (lo, hi) in foreign:
        try:
            dx = parse(_cached_page(fname, url, ua, refresh))
            if not lo <= len(dx) <= hi:
                raise ValueError(f"{len(dx)} Mitglieder erkannt (erwartet {lo}–{hi})")
            if (dx["sector"] == "").any():   # Hang Seng 'Commerce & Industry': Sektor laut Yahoo
                ys = yahoo_sectors(dx.loc[dx["sector"] == "", "ticker"].tolist(), refresh)
                dx.loc[dx["sector"] == "", "sector"] = dx.loc[dx["sector"] == "", "ticker"].map(ys)
            rows = []
            for r in sorted(dx.itertuples(), key=lambda x: x.ticker):
                t, form = (DAX_SEC[r.ticker][0], "20-F") if r.ticker in DAX_SEC else (r.ticker, "YAHOO")
                hit = sp.index[sp["ticker"] == t]
                if len(hit):
                    if idx not in sp.at[hit[0], "idx"]:
                        sp.at[hit[0], "idx"] = sp.at[hit[0], "idx"] + [idx]
                    continue
                if form == "20-F":
                    cik = DAX_SEC[r.ticker][1]
                else:
                    cik = YAHOO_BASE + zlib.crc32(t.encode()) % 100_000_000   # fest je Ticker (Zwischenspeicher)
                    YAHOO_CIK[cik] = t
                rows.append({"ticker": t, "name": r.name, "sector": r.sector, "industry": "", "cik": cik,
                             "idx": [idx], "form": form})
            if rows:
                sp = pd.concat([sp, pd.DataFrame(rows)], ignore_index=True)
        except Exception as e:
            missing.append(f"{label} ({type(e).__name__}: {str(e)[:60]})")
    return sp, missing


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
PREDECESSOR = {2115436: 34088,    # ExxonMobil Holdings Corp (2026) <- Exxon Mobil Corp
               2012383: 1364742,  # BlackRock, Inc. (neue Holding 2024) <- BlackRock Finance, Inc. (bis 2023 BlackRock, Inc.)
               1996862: 1144519}  # Bunge Global SA (2023) <- Bunge Ltd
# Umgekehrte Fusion: die SEC-Nummer gehoerte vorher einer anderen Firma, buchhalterischer Vorgaenger ist die
# uebernommene. Jahreswerte, die nur in Berichten vor dem Vollzug stehen, gehoeren der fremden Firma -> keine Angabe.
FREMD_BIS = {1283699: "2013-05-01",   # T-Mobile US: bis 2010 MetroPCS (Vollzug 01.05.2013)
             833444: "2016-09-02",    # Johnson Controls International: bis 2015 Tyco (Vollzug 02.09.2016)
             1418135: "2018-07-09",   # Keurig Dr Pepper: bis 2017 Dr Pepper Snapple (Vollzug 09.07.2018)
             1415404: "2023-12-31"}   # EchoStar: bis 2020 EchoStar allein, ab 2021 mit DISH (Vollzug 31.12.2023)


# ------------------------------------------------------------------ Auslaendische Firmen (SEC-Formular 20-F/40-F)
# Werden in die Form der US-Firmen gebracht: Formular wie 10-K, IFRS-Posten auf die US-GAAP-Namen, Betraege der
# Berichtswaehrung mit Wechselkursen der US-Notenbank (FRED) in Dollar, Aktien je gehandeltem ADS. Nur fuer die Firmen
# in FOREIGN_CIKS (von main gesetzt); US-Firmen bleiben unveraendert. Ohne Wechselkurs entfaellt der Wert (nie geschaetzt).
FOREIGN_CIKS: set[int] = set()
FOREIGN_FORMS = {"20-F": "10-K", "20-F/A": "10-K/A", "40-F": "10-K", "40-F/A": "10-K/A"}
# Waehrung -> (FRED-Reihe, Reihe in Waehrung je Dollar?)
FX_FRED = {"EUR": ("DEXUSEU", False), "GBP": ("DEXUSUK", False), "CNY": ("DEXCHUS", True), "CAD": ("DEXCAUS", True),
           "CHF": ("DEXSZUS", True), "JPY": ("DEXJPUS", True), "AUD": ("DEXUSAL", False), "SEK": ("DEXSDUS", True),
           "DKK": ("DEXDNUS", True), "HKD": ("DEXHKUS", True), "KRW": ("DEXKOUS", True), "INR": ("DEXINUS", True),
           # weitere Berichtswaehrungen von 20-F-Firmen (alle_us.py)
           "TWD": ("DEXTAUS", True), "BRL": ("DEXBZUS", True), "MXN": ("DEXMXUS", True), "ZAR": ("DEXSFUS", True),
           "SGD": ("DEXSIUS", True), "THB": ("DEXTHUS", True), "MYR": ("DEXMAUS", True), "NZD": ("DEXUSNZ", False),
           "NOK": ("DEXNOUS", True), "LKR": ("DEXSLUS", True)}
# Gehandeltes ADS = so viele Stammaktien (Quelle: Deckblatt bzw. Depotbank-Angaben im 20-F)
ADS_RATIO = {1737806: 4.0,   # PDD Holdings: 1 ADS = 4 Stammaktien der Klasse A (20-F, Item 12.D)
             1333141: 0.5}   # Fresenius Medical Care: 2 ADS = 1 Aktie (20-F 2025; SAP 1:1, Qiagen ohne ADS)
# IFRS (ifrs-full) -> US-GAAP-Name, den die Rechnung erwartet (erster vorhandener IFRS-Posten je Ziel gilt)
IFRS_MAP = {
    "Revenues": ["Revenue", "RevenueFromContractsWithCustomers"],
    "CostOfRevenue": ["CostOfSales"],
    "GrossProfit": ["GrossProfit"],
    "OperatingIncomeLoss": ["ProfitLossFromOperatingActivities"],
    "NetIncomeLoss": ["ProfitLossAttributableToOwnersOfParent"],
    "ProfitLoss": ["ProfitLoss"],
    "NetIncomeLossAttributableToNoncontrollingInterest": ["ProfitLossAttributableToNoncontrollingInterests"],
    "EarningsPerShareDiluted": ["DilutedEarningsLossPerShare", "DilutedEarningsLossPerShareFromContinuingOperations"],
    "EarningsPerShareBasic": ["BasicEarningsLossPerShare", "BasicEarningsLossPerShareFromContinuingOperations"],
    "NetCashProvidedByUsedInOperatingActivities": ["CashFlowsFromUsedInOperatingActivities"],
    "PaymentsToAcquirePropertyPlantAndEquipment": ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
                                                   "PurchaseOfPropertyPlantAndEquipment"],
    "DepreciationDepletionAndAmortization": ["DepreciationAndAmortisationExpense", "AdjustmentsForDepreciationAndAmortisationExpense"],
    "PaymentsOfDividends": ["DividendsPaidClassifiedAsFinancingActivities", "DividendsPaid", "DividendsPaidToEquityHoldersOfParentClassifiedAsFinancingActivities"],
    "WeightedAverageNumberOfDilutedSharesOutstanding": ["AdjustedWeightedAverageShares"],
    "WeightedAverageNumberOfSharesOutstandingBasic": ["WeightedAverageShares"],
    "StockholdersEquity": ["EquityAttributableToOwnersOfParent"],
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": ["Equity"],
    "MinorityInterest": ["NoncontrollingInterests"],
    "Assets": ["Assets"], "AssetsCurrent": ["CurrentAssets"], "LiabilitiesCurrent": ["CurrentLiabilities"],
    "Liabilities": ["Liabilities"], "LiabilitiesAndStockholdersEquity": ["EquityAndLiabilities"],
    "CashAndCashEquivalentsAtCarryingValue": ["CashAndCashEquivalents"],
    "RetainedEarningsAccumulatedDeficit": ["RetainedEarnings"],
    "AccountsReceivableNetCurrent": ["CurrentTradeReceivables", "TradeAndOtherCurrentReceivables"],
    "PropertyPlantAndEquipmentNet": ["PropertyPlantAndEquipment"],
    "OperatingLeaseRightOfUseAsset": ["RightofuseAssets"],
    "OperatingLeaseLiability": ["LeaseLiabilities"],
    "LongTermDebtNoncurrent": ["NoncurrentPortionOfNoncurrentBorrowings", "LongtermBorrowings"],
    "LongTermDebtCurrent": ["CurrentPortionOfNoncurrentBorrowings"],
    "ShortTermBorrowings": ["ShorttermBorrowings"],
    "DebtCurrent": ["CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings"],
    "DebtLongtermAndShorttermCombinedAmount": ["Borrowings"],
    "InterestExpense": ["FinanceCosts", "InterestExpense"],
    "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": ["ProfitLossBeforeTax"],
    "SellingGeneralAndAdministrativeExpense": ["SellingGeneralAndAdministrativeExpense"],
    "GeneralAndAdministrativeExpense": ["AdministrativeExpense"],
    "SellingExpense": ["DistributionCosts", "SellingExpense"],
    "IncomeTaxExpenseBenefit": ["IncomeTaxExpenseContinuingOperations"],
    "Goodwill": ["Goodwill"],
    "IntangibleAssetsNetExcludingGoodwill": ["IntangibleAssetsOtherThanGoodwill"],
}
_FX_CACHE: dict[str, pd.Series] = {}
FX_EZB = ("PLN", "CZK", "HUF", "ISK", "RON", "BGN", "TRY", "ILS", "IDR", "PHP")   # nur EZB-Referenzkurse (keine FRED-Tagesreihe)


def gz_pfad(p):
    """Gepackte Fassung von <ordner>/<name>.json: <ordner>_gz/<name>.json."""
    from pathlib import Path
    p = Path(p)
    return p.parent.with_name(p.parent.name + "_gz") / p.name


def schreibe_mit_gz(p, text: str) -> None:
    """JSON-Datei schreiben und dieselbe Datei gzip-gepackt (ohne Zeitstempel, also bei gleichem Inhalt byte-gleich) als
    Base64-Text in einer JSON-Datei unter gz_pfad(p) ({"gzip_base64": ...}). Veroeffentlicht wird die gepackte Fassung
    (Groessengrenze des Artifacts; .gz-Dateien liefert es Besuchern nicht aus); die Seite entpackt im Browser."""
    import base64
    import gzip
    from pathlib import Path
    p = Path(p)
    p.write_text(text, encoding="utf-8")
    g = gz_pfad(p)
    g.parent.mkdir(parents=True, exist_ok=True)
    b = base64.b64encode(gzip.compress(text.encode("utf-8"), 9, mtime=0)).decode("ascii")
    g.write_text(json.dumps({"gzip_base64": b}), encoding="utf-8")


def usd_per(cur: str) -> pd.Series | None:
    """Dollar je Einheit der Waehrung, taeglich (FRED); None ohne Reihe."""
    if cur == "USD":
        return None
    if cur not in _FX_CACHE:
        sid, inv = FX_FRED.get(cur, (None, False))
        if sid is None and cur in FX_EZB:   # ohne FRED-Reihe: EZB-Referenzkurse (Dollar je Euro / Waehrung je Euro)
            try:
                usd, frd = ds.ecb("EXR", "D.USD.EUR.SP00.A"), ds.ecb("EXR", f"D.{cur}.EUR.SP00.A")
                r = (usd / frd.reindex(usd.index)).dropna()
                r.index = pd.DatetimeIndex(r.index)
                _FX_CACHE[cur] = r[r > 0]
            except Exception:
                _FX_CACHE[cur] = pd.Series(dtype=float)
        elif sid is None:
            _FX_CACHE[cur] = pd.Series(dtype=float)
        else:
            s = ds.fred(sid, False).dropna()
            s = s[s > 0]
            s.index = pd.DatetimeIndex(s.index)
            _FX_CACHE[cur] = (1.0 / s) if inv else s
    return _FX_CACHE[cur]


def fx_rate(rate: pd.Series, start: str | None, end: str) -> float | None:
    """Stichtag: letzter Kurs bis 7 Tage vor dem Stichtag; Zeitraum: Durchschnitt der Tageskurse im Zeitraum."""
    if rate is None or rate.empty:
        return None
    e = pd.Timestamp(end)
    if start:
        w = rate[(rate.index >= pd.Timestamp(start)) & (rate.index <= e)]
        return float(w.mean()) if len(w) >= 20 else None
    w = rate[(rate.index <= e) & (rate.index >= e - pd.Timedelta(days=7))]
    return float(w.iloc[-1]) if len(w) else None


def normalize_foreign(facts: dict, ratio: float = 1.0, rates: dict | None = None) -> dict:
    """Bringt die SEC-Daten einer auslaendischen Firma in die Form der US-Firmen (siehe FOREIGN_CIKS).
    Je Bericht (accn) gilt die Waehrung mit den meisten Betraegen; Betraege anderer Waehrungen desselben Berichts
    (z. B. Dollar-Komfortumrechnung) entfallen. rates: Waehrung -> Dollar-je-Einheit-Reihe (Tests), sonst FRED."""
    src = dict(facts.get("us-gaap", {}))
    ifrs = facts.get("ifrs-full", {})
    for tgt, cands in IFRS_MAP.items():
        c = next((c for c in cands if c in ifrs), None)
        if not c:
            continue
        if tgt in src:   # Wechsel von US-GAAP zu IFRS (z. B. Fresenius Medical Care): beide Zeitraeume zusammen
            units = {u: list(xs) for u, xs in src[tgt].get("units", {}).items()}
            for u, xs in ifrs[c].get("units", {}).items():
                units.setdefault(u, []).extend(xs)
            src[tgt] = {"units": units}
        else:
            src[tgt] = ifrs[c]
    money = lambda u: u not in ("shares", "pure") and not u.startswith("shares")   # noqa: E731
    votes: dict[str, dict[str, int]] = {}
    for v in src.values():
        for u, xs in v.get("units", {}).items():
            if money(u):
                cur = u.split("/")[0]
                for x in xs:
                    votes.setdefault(x.get("accn", ""), {}).setdefault(cur, 0)
                    votes[x.get("accn", "")][cur] += 1
    main_cur = {a: max(c, key=c.get) for a, c in votes.items()}
    out: dict = {}
    for name, v in src.items():
        units: dict[str, list] = {}
        for u, xs in v.get("units", {}).items():
            per_share, cur = u.endswith("/shares"), u.split("/")[0]
            for x in xs:
                form = FOREIGN_FORMS.get(x.get("form", ""), x.get("form", ""))
                y = {**x, "form": form}
                if u == "shares":
                    y["val"] = float(x["val"]) / ratio
                    units.setdefault("shares", []).append(y)
                    continue
                if not money(u):
                    units.setdefault(u, []).append(y)
                    continue
                if main_cur.get(x.get("accn", "")) != cur:
                    continue
                if cur != "USD":
                    rate = (rates or {}).get(cur) if rates is not None else usd_per(cur)
                    r = fx_rate(rate, x.get("start"), x["end"])
                    if r is None:
                        continue
                    y["val"] = float(x["val"]) * r
                if per_share:
                    y["val"] = float(y["val"]) * ratio
                units.setdefault("USD/shares" if per_share else "USD", []).append(y)
        if units:
            out[name] = {"units": units}
    res = {k: v for k, v in facts.items() if k not in ("us-gaap", "ifrs-full")}
    res["us-gaap"] = out
    if "dei" in res and ratio != 1.0:
        d = res["dei"].get("EntityCommonStockSharesOutstanding")
        if d:
            res["dei"] = {**res["dei"], "EntityCommonStockSharesOutstanding": {"units": {"shares": [
                {**x, "val": float(x["val"]) / ratio} for x in d.get("units", {}).get("shares", [])]}}}
    return res


# Yahoo-Zeilen -> US-GAAP-Namen (Zeitraum: GuV und Kapitalfluss; Stichtag: Bilanz); Vorzeichen -1 = Auszahlung positiv
Y_DUR = {"Revenues": [("Total Revenue", 1), ("Operating Revenue", 1)], "CostOfRevenue": [("Cost Of Revenue", 1)],
         "GrossProfit": [("Gross Profit", 1)], "OperatingIncomeLoss": [("Operating Income", 1)],
         "NetIncomeLoss": [("Net Income Common Stockholders", 1)], "ProfitLoss": [("Net Income Including Noncontrolling Interests", 1)],
         "NetIncomeLossAttributableToNoncontrollingInterest": [("Minority Interests", -1)],
         "EarningsPerShareDiluted": [("Diluted EPS", 1)], "EarningsPerShareBasic": [("Basic EPS", 1)],
         "WeightedAverageNumberOfDilutedSharesOutstanding": [("Diluted Average Shares", 1)],
         "WeightedAverageNumberOfSharesOutstandingBasic": [("Basic Average Shares", 1)],
         "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest": [("Pretax Income", 1)],
         "IncomeTaxExpenseBenefit": [("Tax Provision", 1)], "InterestExpense": [("Interest Expense", 1)],
         "InterestExpenseNonoperating": [("Interest Expense Non Operating", 1)],
         "SellingGeneralAndAdministrativeExpense": [("Selling General And Administration", 1)],
         "NetCashProvidedByUsedInOperatingActivities": [("Operating Cash Flow", 1)],
         "PaymentsToAcquirePropertyPlantAndEquipment": [("Capital Expenditure", -1)],
         "DepreciationDepletionAndAmortization": [("Depreciation And Amortization", 1), ("Reconciled Depreciation", 1)],
         "PaymentsOfDividends": [("Cash Dividends Paid", -1), ("Common Stock Dividend Paid", -1)],
         "ProceedsFromIssuanceOfCommonStock": [("Common Stock Issuance", 1)],
         "ProceedsFromIssuanceOfLongTermDebt": [("Long Term Debt Issuance", 1), ("Issuance Of Debt", 1)]}
Y_INST = {"StockholdersEquity": "Stockholders Equity", "MinorityInterest": "Minority Interest",
          "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest": "Total Equity Gross Minority Interest",
          "Assets": "Total Assets", "AssetsCurrent": "Current Assets", "LiabilitiesCurrent": "Current Liabilities",
          "Liabilities": "Total Liabilities Net Minority Interest", "LongTermDebtNoncurrent": "Long Term Debt",
          "DebtCurrent": "Current Debt", "CashAndCashEquivalentsAtCarryingValue": "Cash And Cash Equivalents",
          "ShortTermInvestments": "Other Short Term Investments", "RetainedEarningsAccumulatedDeficit": "Retained Earnings",
          "AccountsReceivableNetCurrent": "Accounts Receivable", "PropertyPlantAndEquipmentNet": "Net PPE",
          "Goodwill": "Goodwill", "IntangibleAssetsNetExcludingGoodwill": "Other Intangible Assets",
          "InventoryNet": "Inventory"}
Y_FILE_FY, Y_FILE_Q = 120, 90   # Veroeffentlichung spaetestens: Jahresbericht 4 Monate, Zwischenbericht 3 Monate (WpHG)
YAHOO_DIR = ds.CACHE / "yahoo_fin"


def _yahoo_tables(ticker: str, refresh: bool = False) -> dict:
    """Jahres- und Quartalstabellen von Yahoo (Zwischenspeicher 6 Tage; ohne Netz der letzte Stand)."""
    YAHOO_DIR.mkdir(parents=True, exist_ok=True)
    path = YAHOO_DIR / f"{ticker}.json"
    # Alter gestaffelt 4-6 Tage je Ticker: nach einem Erstabruf vieler Firmen am selben Tag verteilt sich das Neuladen
    # auf mehrere Tage (Laufzeit der Tagesrechnung, Yahoo-Abfragegrenzen)
    max_age = (SEC_MAX_AGE_DAYS - zlib.crc32(ticker.encode()) % 3) * 86400
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < max_age:
        return json.loads(path.read_text())
    try:
        import yfinance as yf
        tk = yf.Ticker(ticker)
        info = tk.info
        out = {"cur": info.get("financialCurrency"), "sector": info.get("sector"), "country": info.get("country"),
               "fetched": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")}
        for k in ("income_stmt", "balance_sheet", "cashflow", "quarterly_income_stmt", "quarterly_balance_sheet",
                  "quarterly_cashflow"):
            df = getattr(tk, k)
            out[k] = {} if df is None or df.empty else {str(c.date()): {r: (None if pd.isna(v) else float(v))
                                                                        for r, v in df[c].items()} for c in df.columns}
        if not out["income_stmt"]:
            raise ValueError("keine Jahreszahlen bei Yahoo")
        path.write_text(json.dumps(out))
        return out
    except Exception:
        if path.exists():
            return json.loads(path.read_text())
        raise


def yahoo_facts(tb: dict) -> dict:
    """Yahoo-Tabellen in die Form der SEC-Daten (us-gaap, Waehrung der Berichte). Jahreswerte als 10-K, Quartale als
    10-Q (3 Monate und aufgelaufen seit Geschaeftsjahresbeginn); eingereicht = gesetzliche Frist nach Stichtag
    (Yahoo liefert kein Datum, die Frist ist die spaeteste Veroeffentlichung -> kein Blick in die Zukunft)."""
    cur = tb.get("cur") or "EUR"
    fetched = pd.Timestamp(tb.get("fetched") or pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d"))
    # veroeffentlicht spaetestens zur gesetzlichen Frist - und sicher schon, wenn Yahoo den Wert beim Abruf hatte
    filed_at = lambda e, lag: str(min(e + pd.Timedelta(days=lag), fetched).date())  # noqa: E731
    g: dict = {}
    add = lambda c, u, x: g.setdefault(c, {"units": {}})["units"].setdefault(u, []).append(x)  # noqa: E731
    unit = lambda c: "shares" if "Shares" in c else (cur + "/shares" if c.startswith("EarningsPerShare") else cur)  # noqa: E731
    day = pd.Timedelta(days=1)
    fy_ends = sorted(pd.Timestamp(e) for e in tb.get("income_stmt", {}))
    for e in fy_ends:
        es = str(e.date())
        start = str((e - pd.DateOffset(years=1) + day).date())
        meta = {"form": "10-K", "fp": "FY", "accn": "YA" + es, "filed": filed_at(e, Y_FILE_FY)}
        for st in ("income_stmt", "cashflow"):
            col = tb.get(st, {}).get(es, {})
            for c, cands in Y_DUR.items():
                v = next(((col[r], sg) for r, sg in cands if col.get(r) is not None), None)
                if v is not None and c not in {k for k, xs in g.items() if any(x["end"] == es and x.get("start") == start
                                                                                  for u in xs["units"].values() for x in u)}:
                    add(c, unit(c), {"start": start, "end": es, "val": v[0] * v[1], **meta})
        col = tb.get("balance_sheet", {}).get(es, {})
        for c, r in Y_INST.items():
            if col.get(r) is not None:
                add(c, cur, {"end": es, "val": col[r], **meta})
    # Quartale: 3 Monate und aufgelaufen seit Beginn des Geschaeftsjahres (nur lueckenlos)
    q = {}
    for st in ("quarterly_income_stmt", "quarterly_cashflow"):
        for es, col in tb.get(st, {}).items():
            q.setdefault(es, {}).update({k: v for k, v in col.items() if v is not None})
    fy_months = {e.month for e in fy_ends}
    for es in sorted(q):
        e = pd.Timestamp(es)
        if e in fy_ends or not fy_ends:
            continue
        fs = max([f for f in fy_ends if f < e] + [e - pd.DateOffset(months=((e.month - max(fy_months)) % 12))])
        qs = [pd.Timestamp(x) for x in sorted(q) if fs < pd.Timestamp(x) <= e]
        meta = {"form": "10-Q", "fp": "Q", "accn": "YQ" + es, "filed": filed_at(e, Y_FILE_Q)}
        for c, cands in Y_DUR.items():
            vals = []
            for qe in qs:
                col = q.get(str(qe.date()), {})
                v = next((col[r] * sg for r, sg in cands if col.get(r) is not None), None)
                vals.append(v)
            if not vals or vals[-1] is None:
                continue
            if "Shares" in c:   # Durchschnittsaktien: nur das Quartal selbst
                add(c, unit(c), {"start": str((e - pd.DateOffset(months=3) + day).date()), "end": es, "val": vals[-1], **meta})
                continue
            add(c, unit(c), {"start": str((e - pd.DateOffset(months=3) + day).date()), "end": es, "val": vals[-1], **meta})
            # letzte 12 Monate = Summe der letzten 4 lueckenlosen Quartale (Yahoo hat zu wenige Quartale fuer den
            # Weg Jahr + laufendes Jahr - Vorjahreszeitraum)
            q4 = [pd.Timestamp(x) for x in sorted(q) if pd.Timestamp(x) <= e][-4:]
            gaps = [(b_ - a_).days for a_, b_ in zip(q4, q4[1:])]
            if len(q4) == 4 and all(85 <= x <= 95 for x in gaps) and c not in ("EarningsPerShareDiluted", "EarningsPerShareBasic"):
                v4 = [next((q[str(x.date())][r] * sg for r, sg in cands if q[str(x.date())].get(r) is not None), None) for x in q4]
                if None not in v4:
                    add(c, unit(c), {"start": str((e - pd.DateOffset(years=1) + day).date()), "end": es, "val": float(sum(v4)), **meta})
            months = round((e - fs).days / 30.44)
            if len(qs) * 3 == months and None not in vals and len(qs) > 1:
                add(c, unit(c), {"start": str((fs + day).date()), "end": es, "val": float(sum(vals)), **meta})
    for es, col in tb.get("quarterly_balance_sheet", {}).items():
        if pd.Timestamp(es) in fy_ends:
            continue
        meta = {"form": "10-Q", "fp": "Q", "accn": "YQ" + es, "filed": filed_at(pd.Timestamp(es), Y_FILE_Q)}
        for c, r in Y_INST.items():
            if col.get(r) is not None:
                add(c, cur, {"end": es, "val": col[r], **meta})
    # Yahoo fuehrt fuer viele europaeische Firmen weder Gewinn je Aktie noch Durchschnittsaktien: dann zaehlen die
    # Aktien im Umlauf am Stichtag laut Bilanz (berichteter Wert; Gewinn je Aktie = Gewinn / diese Aktien)
    sh = "WeightedAverageNumberOfDilutedSharesOutstanding"
    have = {(x.get("start"), x["end"]) for u in g.get(sh, {}).get("units", {}).values() for x in u}
    for st, form, lag, months in (("balance_sheet", "10-K", Y_FILE_FY, 12), ("quarterly_balance_sheet", "10-Q", Y_FILE_Q, 3)):
        for es, col in tb.get(st, {}).items():
            e = pd.Timestamp(es)
            if col.get("Ordinary Shares Number") is None or (form == "10-Q" and e in fy_ends):
                continue
            start = str((e - pd.DateOffset(months=months) + day).date())
            if (start, es) not in have and not any(x_e == es for _s, x_e in have):
                add(sh, "shares", {"start": start, "end": es, "val": col["Ordinary Shares Number"], "form": form,
                                   "fp": "FY" if form == "10-K" else "Q", "accn": ("YA" if form == "10-K" else "YQ") + es,
                                   "filed": filed_at(e, lag)})
    dei = []
    for st, lag in (("balance_sheet", Y_FILE_FY), ("quarterly_balance_sheet", Y_FILE_Q)):
        for es, col in tb.get(st, {}).items():
            if col.get("Ordinary Shares Number") is not None:
                dei.append({"end": es, "val": col["Ordinary Shares Number"], "accn": "YS" + es,
                            "filed": filed_at(pd.Timestamp(es), lag)})
    return {"us-gaap": g, "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": dei}}}}


def _facts(cik: int) -> dict:
    if cik in YAHOO_CIK:
        return normalize_foreign(yahoo_facts(_yahoo_tables(YAHOO_CIK[cik])))
    facts = json.loads(_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", SEC_UA))["facts"]
    if cik in FOREIGN_CIKS:
        return normalize_foreign(facts, ADS_RATIO.get(cik, 1.0))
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


_EPS_BASIS = [("EarningsPerShareDiluted", "WeightedAverageNumberOfDilutedSharesOutstanding"),
              ("EarningsPerShareBasic", "WeightedAverageNumberOfSharesOutstandingBasic"),
              ("EarningsPerShareBasicAndDiluted", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted")]


def _parent_profitloss(facts: dict, tol: float = 0.01) -> dict:
    """facts mit ProfitLoss nur fuer Zeitraeume (Beginn, Ende), in denen er der Gewinn der Muttergesellschaft ist
    (Audit 2, freigegebene Regel 2): kein Gewinnanteil Dritter fuer denselben Zeitraum gemeldet und - falls zum Ende
    ein von 0 verschiedener Minderheitsanteil in der Bilanz steht - bestaetigt durch EPS x gewichtete Aktienzahl AUF
    DERSELBEN BASIS (verwaessert x verwaessert bzw. unverwaessert x unverwaessert), fuer DENSELBEN Zeitraum und aus
    DERSELBEN SEC-Einreichung (accn), auf
    tol genau (|EPS| >= 0,50). 12-Monats-Werte entstehen daraus nur, wenn alle Teilzeitraeume bestaetigt sind."""
    g = facts.get("us-gaap", {})
    if "ProfitLoss" not in g:
        return facts
    key = lambda x: (x.get("start"), x["end"])  # noqa: E731
    fkey = lambda x: (x.get("start"), x["end"], x.get("accn"))  # noqa: E731   Zeitraum + SEC-Einreichung

    def vals(c, unit, kf=key):
        out = {}
        for x in (g.get(c) or {}).get("units", {}).get(unit, []):
            if kf is fkey and not x.get("accn"):
                continue        # ohne Einreichungsnummer keine Zuordnung zu einem Bericht
            out.setdefault(kf(x), float(x["val"]))
        return out
    nci = vals("NetIncomeLossAttributableToNoncontrollingInterest", "USD")
    mi = {x["end"]: float(x["val"]) for x in (g.get("MinorityInterest") or {}).get("units", {}).get("USD", [])}
    # Gewinn, EPS und Aktienzahl nur aus DERSELBEN Einreichung und demselben Zeitraum (spaetere Neudarstellungen
    # werden mit den EPS desselben spaeteren Berichts geprueft)
    pairs = [(vals(e, "USD/shares", fkey), vals(sh, "shares", fkey)) for e, sh in _EPS_BASIS]

    def near(d, k):
        return any(abs((pd.Timestamp(e) - pd.Timestamp(k[1])).days) <= 10 and v for e, v in d.items())

    def nci_same(k):
        return any(a == k[0] or (a and k[0] and abs((pd.Timestamp(a) - pd.Timestamp(k[0])).days) <= 10)
                   for (a, b) in nci if abs((pd.Timestamp(b) - pd.Timestamp(k[1])).days) <= 10)
    keep = {}
    for unit, xs in g["ProfitLoss"]["units"].items():
        kept = []
        for x in xs:
            k, v, fk = key(x), float(x["val"]), fkey(x)
            if k[0] is None or nci_same(k):
                continue
            if near(mi, k):
                ok = bool(fk[2]) and any(fk in ep and fk in sh and abs(ep[fk]) >= 0.5 and v and
                                         abs(ep[fk] * sh[fk] - v) <= tol * abs(v) for ep, sh in pairs)
                if not ok:
                    continue
            kept.append(x)
        keep[unit] = kept
    f2 = dict(facts)
    f2["us-gaap"] = dict(g)
    f2["us-gaap"]["ProfitLoss"] = {**g["ProfitLoss"], "units": keep}
    return f2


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


# Weitere Gesamtumsatz-Posten der GuV: Immobilienfirmen (REITs) mit Mieteinnahmen, z. B. Camden 'Property revenues' =
# OperatingLeaseLeaseIncome 1,57 Mrd. $ (RevenueFromContractWithCustomer... dort nur Verwaltungsgebuehren 13 Mio. $);
# regulierte Versorger, z. B. NiSource 'Total Operating Revenues' = RegulatedOperatingRevenue 6,64 Mrd. $ (Kundenumsatz
# 6,52 + uebrige 0,12). Nur als GuV-Posten (_report_rev_concept, groesste Zeile) und fuer die Gegenprobe (_rev_teilposten).
REV_EXTRA = ["OperatingLeaseLeaseIncome", "RealEstateRevenueNet", "OperatingLeasesIncomeStatementLeaseRevenue",
             "RegulatedOperatingRevenue", "RegulatedAndUnregulatedOperatingRevenue"]


def _rev_teilposten(rev: pd.DataFrame, alle, probe: list[pd.DataFrame]) -> pd.DataFrame:
    """Gegenprobe Umsatz je Zeitraum gegen Teilposten. Die SEC-Meldungen einer Firma fuehren unter verschiedenen
    Umsatz-Posten (Liste alle) oft auch Teilumsaetze; der Vorrang je Jahr (_prefer) kann dann einen Teilposten waehlen.
    Ersetzt wird der gewaehlte Wert nur, wenn er sachlich nicht der Gesamtumsatz sein kann:
    1. Er ist kleiner als positiver Bruttogewinn, positives operatives Ergebnis oder positiver Nettogewinn desselben
       Zeitraums (Liste probe; ein Verlust groesser als der Umsatz ist moeglich, z. B. EQT mit Absicherungsverlusten).
       Dann gilt der groesste Umsatzposten, sofern er mindestens so gross ist wie dieser Gewinn - sonst bleibt der Wert
       (echte Faelle: Veraeusserungs- oder Beteiligungsgewinne ueber dem Umsatz, z. B. Roivant 2024).
       Beispiel General Mills 2019-2024: 'Revenues' 2,0 Mrd. $ (Teilposten) bei operativem Ergebnis 2,5-3,4 Mrd. $,
       Umsatz laut GuV 16,9-20,1 Mrd. $ unter RevenueFromContractWithCustomerExcludingAssessedTax.
    2. Er ist kleiner als ein Viertel des Medians der bis zu zwei Werte davor und danach (Bruch der Reihe), und ein
       anderer Umsatzposten desselben Zeitraums liegt beim Median (Faktor 2): dann gilt dieser Posten (der dem Median
       naechste) - nur bei Gewinn im Zeitraum (ein Verlust kann einen echten Einbruch begleiten, EQT 12 Monate bis
       September 2021: 0,48 Mrd. $ nach Absicherungsverlusten). Beispiel L3Harris 2012/2013: 0,37/0,42 Mrd. $ statt
       5,5/5,1 Mrd. $. Ein echter Einbruch ohne passenden anderen Posten bleibt.
    alle: Liste der Umsatzposten-Tabellen oder eine Funktion, die sie liefert (erst bei Bedarf berechnet)."""
    if rev is None or rev.empty:
        return rev
    rev = rev.copy()
    memo: list = []

    def cands(d):
        if not memo:
            memo.append(alle() if callable(alle) else alle)
        return [x.loc[d] for x in memo[0] if x is not None and d in x.index and pd.notna(x.at[d, "val"]) and x.at[d, "val"] > 0]
    for d in rev.index:
        v = rev.at[d, "val"]
        if not (pd.notna(v) and v > 0):
            continue
        p = [x.at[d, "val"] for x in probe if x is not None and d in x.index and pd.notna(x.at[d, "val"]) and x.at[d, "val"] > 0]
        if p and max(p) > v:
            best = max(cands(d), key=lambda r: r["val"], default=None)
            if best is not None and best["val"] > v and best["val"] >= max(p):
                rev.loc[d, _EMPTY] = best[_EMPTY].values
    vals = rev["val"].tolist()
    for k, d in enumerate(rev.index):
        v = vals[k]
        nb = [x for x in vals[max(0, k - 2):k] + vals[k + 1:k + 3] if pd.notna(x) and x > 0]
        if not (pd.notna(v) and v > 0) or len(nb) < 2:
            continue
        med = float(pd.Series(nb).median())
        if v >= 0.25 * med:
            continue
        gw = [x.at[d, "val"] for x in probe if x is not None and d in x.index and pd.notna(x.at[d, "val"])]
        if not gw or min(gw) <= 0:
            continue   # Verlust im Zeitraum: echter Einbruch moeglich (EQT 3. Quartal 2021, Absicherungsverluste)
        ok = [r for r in cands(d) if med / 2 <= r["val"] <= med * 2]
        if ok:
            best = min(ok, key=lambda r: abs(r["val"] - med))
            rev.loc[d, _EMPTY] = best[_EMPTY].values
    return rev


def _guv_rev_pick(rows: list[dict], datum: str | None = None) -> str | None:
    """Umsatz-Posten einer GuV-Tabelle (Spalte datum, ohne datum die erste Spalte), in dieser Rangfolge:
    1. Steht eine Verbrauchsteuer-Zeile in der GuV, nur Umsatzzeilen danach (Nettoumsatz; Constellation Brands 'Sales'
       10,96, 'Excise taxes', 'Net sales' 10,21 Mrd. $). Steht der Nettoumsatz unter einem eigenen Posten der Firma
       (Constellation 2017: stz_SalesRevenueNetOfExciseTaxes), ist der Posten unbekannt (None, bisherige Auswahl bleibt).
    2. RevenuesNetOfInterestExpense (Nettoertraege nach Zinsaufwand, Broker wie Interactive Brokers 2019: 1,94 statt
       'Total revenues' 2,58 Mrd. $) - wie die Bank-Formel.
    3. Revenues, die Summenzeile (EQT 2021: 'Total revenues' 3,06 Mrd. $ nach Absicherungsverlusten, groesser ist die
       Einzelzeile Erdgasverkauf 6,8 Mrd. $).
    4. sonst die groesste Umsatzzeile (Gesamtzeile).
    Bank-Aufbau (Zinsueberschuss + uebrige Ertraege, ohne Summenzeile): None - Umsatz ist die Summe beider (Bank-Formel)."""
    els = {r["el"] for r in rows}
    if {"us-gaap_InterestIncomeExpenseNet", "us-gaap_NoninterestIncome"} & els and "us-gaap_Revenues" not in els \
            and "us-gaap_RevenuesNetOfInterestExpense" not in els:
        return None
    exc = [k for k, r in enumerate(rows) if r["el"].endswith("ExciseAndSalesTaxes") or re.search(r"excise", r.get("label", ""), re.I)]
    cand = []
    for k, r in enumerate(rows):
        c = r["el"][len("us-gaap_"):] if r["el"].startswith("us-gaap_") else ""
        if c not in DUR["rev"] + REV_EXTRA or not r["vals"]:
            continue
        if datum is None:
            v = next(iter(r["vals"].values()))
        else:
            v = next((x for d_, x in r["vals"].items() if abs((pd.Timestamp(d_) - pd.Timestamp(datum)).days) <= 10), None)
        if v is not None and v != 0:
            cand.append((k, abs(v), c))
    if exc and cand:
        if not any(k > exc[0] for k, _, _ in cand):   # Nettoumsatz unter eigenem Posten der Firma (stz_...): unbekannt
            return None
        cand = [x for x in cand if x[0] > exc[0]]
    names = {c for _, _, c in cand}
    for pref in ("RevenuesNetOfInterestExpense", "Revenues"):
        if pref in names:
            return pref
    return max(cand, key=lambda x: x[1])[2] if cand else None


def _report_rev_concept(cik: int) -> str | None:
    """Welcher Umsatz-Posten steht in der Gewinn- und Verlustrechnung des juengsten Jahresberichts (_guv_rev_pick)?
    Manche Firmen melden im Datensatz zusaetzlich einen anderen 'Revenues'-Wert aus dem Anhang (z. B. Republic Services
    19,0 statt 16,6 Mrd. $) - massgeblich ist die GuV."""
    if cik in YAHOO_CIK:
        return None
    try:
        import berichte
        reps = berichte.annual_reports(cik)
        if not reps:
            return None
        rows = berichte.statements(reps[-1].get("cik", cik), reps[-1]["acc"]).get("is", {}).get("rows", [])
    except Exception:
        return None
    return _guv_rev_pick(rows)


def _jahreswerte(facts: dict, concept: str, datum) -> list[float]:
    """Alle in Jahresberichten (10-K) gemeldeten Werte eines Postens fuer das Geschaeftsjahr mit Ende datum (+-10
    Tage, Dauer ~1 Jahr): Erstmeldung und jede spaetere Anpassung."""
    d = pd.Timestamp(datum)
    out = []
    for unit, vals in facts.get("us-gaap", {}).get(concept, {}).get("units", {}).items():
        if unit != "USD":
            continue
        for x in vals:
            if not str(x.get("form", "")).startswith("10-K") or not x.get("start"):
                continue
            e = pd.Timestamp(x["end"])
            if abs((e - d).days) <= 10 and 340 <= (e - pd.Timestamp(x["start"])).days <= 380:
                out.append(abs(float(x["val"])))
    return out


def _jahre_zusammen(out: dict, keys: list[str]) -> None:
    """Ein Geschaeftsjahr mit zwei Stichtagen wenige Tage auseinander (Tyson 2009: 30.09. und 03.10.; Yum 2015:
    26.12. und nach Umstellung 31.12.) wird EIN Jahr: Stichtag, den die meisten Posten nutzen (bei Gleichstand der
    spaetere), Wert der juengsten Meldung, Erstmeldung der fruehesten. Sonst stuende das Jahr doppelt in den Grafiken."""
    ends = sorted({e for k in keys if k in out for e in out[k].index})
    gruppen, cur = [], []
    for e in ends:
        if cur and (e - cur[0]).days > 20:
            gruppen.append(cur)
            cur = []
        cur.append(e)
    if cur:
        gruppen.append(cur)
    for g in (g for g in gruppen if len(g) > 1):
        zahl = {e: sum(1 for k in keys if k in out and e in out[k].index) for e in g}
        ziel = max(g, key=lambda e: (zahl[e], e))
        for k in keys:
            d = out.get(k)
            if d is None or d.empty:
                continue
            rows = d.loc[[e for e in g if e in d.index]]
            if len(rows) == 0 or (len(rows) == 1 and rows.index[0] == ziel):
                continue
            neu = rows.loc[rows["filed"].idxmax()].copy() if len(rows) > 1 else rows.iloc[0].copy()
            erst = rows.loc[rows["filed0"].idxmin()] if len(rows) > 1 else rows.iloc[0]
            neu["val0"], neu["filed0"] = erst["val0"], erst["filed0"]
            d = d.drop(index=rows.index)
            d.loc[ziel] = neu
            out[k] = d.sort_index()


def _rev_wachstum(facts: dict, rev: pd.DataFrame, concepts: list[str]) -> pd.DataFrame:
    """Umsatzwachstum je Geschaeftsjahr auf EINER Grundlage: beide Jahre aus demselben Jahresbericht und Posten
    (juengster Bericht mit beiden Jahren, dessen Wert fuer das Jahr dem angezeigten Umsatz entspricht). So zaehlt eine
    Abspaltung nicht als Umsatzrueckgang (DuPont 2023: angezeigt 13,0 -> 6,6 Mrd. $, im selben Bericht 6,6 -> 6,6).
    Ohne solchen Bericht keine Angabe hier (compute nimmt dann das Verhaeltnis der Jahreswerte, wie bisher).
    Spalte val = Wachstum als Anteil (0,05 = +5 %)."""
    if rev.empty:
        return pd.DataFrame(columns=_EMPTY)
    by = {}   # (Posten, Einreichung) -> {Ende: Wert}
    g = facts.get("us-gaap", {})
    for c in concepts:
        for unit, vals in g.get(c, {}).get("units", {}).items():
            if unit != "USD":
                continue
            for x in vals:
                if not str(x.get("form", "")).startswith("10-K") or not x.get("start"):
                    continue
                e = pd.Timestamp(x["end"])
                if 340 <= (e - pd.Timestamp(x["start"])).days <= 380:
                    by.setdefault((c, x["filed"]), {})[e] = float(x["val"])
    for fl in {f for (c, f) in by if c == "InterestIncomeExpenseNet"}:   # Banken: Zinsueberschuss + uebrige Ertraege
        a, b = by.get(("InterestIncomeExpenseNet", fl), {}), by.get(("NoninterestIncome", fl), {})
        if a and b:
            by[("_bank", fl)] = {e: a[e] + b[e] for e in a if e in b}
    near = lambda m, d: next((v for k, v in m.items() if abs((k - d).days) <= 10), None)   # noqa: E731
    idx = list(rev.index)
    rows = []
    for i in range(1, len(idx)):
        d, p = idx[i], idx[i - 1]
        v = rev.at[d, "val"]
        if not (330 <= (d - p).days <= 400) or not (pd.notna(v) and v):
            continue
        w = rev.at[p, "val"]
        best = None   # Rang: beide Jahre wie angezeigt > eines wie angezeigt (richtiger Posten); dann juengster Bericht
        for (_c, fl), m in by.items():
            a, b = near(m, d), near(m, p)
            if a is None or not b or b <= 0:
                continue
            rang = (abs(a / v - 1) <= 0.02) + (pd.notna(w) and bool(w) and abs(b / w - 1) <= 0.02)
            if rang and (best is None or (rang, fl) > best[:2]):
                best = (rang, fl, a / b - 1)
        if best:
            rows.append((d, best[2], pd.Timestamp(best[1]), best[2], pd.Timestamp(best[1])))
    if not rows:
        return pd.DataFrame(columns=_EMPTY)
    return pd.DataFrame(rows, columns=["end"] + _EMPTY).set_index("end").sort_index()


def _guv_rev_jahr(cik: int, datum, passt=None) -> tuple[str, float, str, float] | None:
    """Umsatz laut GuV fuer das Geschaeftsjahr mit Ende datum: (Posten, Wert, Einreichungsdatum) aus dem juengsten
    Jahresbericht, der dieses Jahr als Spalte zeigt (wie die uebrigen Jahreswerte: zuletzt gemeldeter Stand; T-Mobile
    2011 = Vorgaenger T-Mobile USA 20,6 Mrd. $ wie Gewinn, nicht MetroPCS). Firmen wechseln den Posten ueber die Jahre
    (Constellation Energy 2021: Gesamtumsatz 19,65 Mrd. $ unter 'Revenues', seit 2025 unter
    RevenueFromContractWithCustomerIncludingAssessedTax, derselbe Posten fuer 2021 dort nur 18,46 Mrd. $).
    passt(Posten, Wert): Gegenprobe gegen die SEC-Meldungen desselben Postens; ein Tabellenwert ohne Bestaetigung
    zaehlt nicht (Ares 2019: Tabelle 0,44 statt 1,77 Mrd. $), dann der naechstaeltere Bericht.
    GuV ohne bestimmbaren Posten (Bank-Aufbau, eigener Posten der Firma) oder kein bestaetigter Wert: None.
    Vierter Wert: Summe weiterer, getrennt gezeigter Umsatzzeilen der GuV ohne Summenzeile (Snap-on: 'Net sales' 3,35
    und 'Financial services revenue' 0,24 Mrd. $; Gesamtumsatz 3,59 Mrd. $ nur im Anhang)."""
    if cik in YAHOO_CIK:
        return None
    try:
        import berichte
        reps = berichte.annual_reports(cik)
    except Exception:
        return None
    d = pd.Timestamp(datum)
    near = lambda k: abs((pd.Timestamp(k) - d).days) <= 10   # noqa: E731
    cand = [r for r in reps if d - pd.Timedelta(days=10) <= pd.Timestamp(r["end"]) <= d + pd.Timedelta(days=3 * 366 + 10)]
    for r in reversed(cand):
        try:
            rows = berichte.statements(r.get("cik", cik), r["acc"]).get("is", {}).get("rows", [])
        except Exception:
            continue
        if not any(near(k) for row in rows for k in row["vals"]):
            continue   # Bericht ohne GuV oder ohne Spalte dieses Jahres
        c = _guv_rev_pick(rows, str(d.date()))
        if not c:
            return None
        for row in rows:
            if row["el"] == "us-gaap_" + c:
                v = next((x for k, x in row["vals"].items() if near(k) and x), None)
                if v is not None and (passt is None or passt(c, abs(float(v)))):
                    extra = 0.0
                    for o in rows:
                        oc = o["el"].split("_", 1)[-1]
                        if oc in DUR["rev"] + REV_EXTRA or not re.search(r"Revenue", oc) or \
                                re.search(r"Cost|Expense|Abstract|Deferred|Tax|Deduction|Allowance|Percent", oc):
                            continue
                        w = next((x for k, x in o["vals"].items() if near(k) and x), None)
                        if w is not None and w > 0:
                            extra += float(w)
                    return c, abs(float(v)), r["filed"], extra
    return None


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


def _merged(facts: dict, concepts: list[str], name: str) -> dict:
    """Ein Posten aus mehreren gleichbedeutenden Konzepten (z. B. Zinsaufwand im Jahresbericht unter einem anderen Namen
    als in den Quartalsberichten): Meldungen zusammengelegt, bei gleichem Zeitraum und Einreichung gilt die Rangfolge."""
    seen, vals = set(), []
    for c in concepts:
        for u, xs in facts.get("us-gaap", {}).get(c, {}).get("units", {}).items():
            for x in xs:
                k = (u, x.get("start"), x["end"], x["filed"])
                if k not in seen:
                    seen.add(k)
                    vals.append({**x, "_u": u})
    units: dict = {}
    for x in vals:
        units.setdefault(x.pop("_u"), []).append(x)
    return {"us-gaap": {name: {"units": units}}}


def _ttm(facts: dict, concepts: list[str], units=("USD",)) -> pd.DataFrame:
    """Werte der letzten 12 Monate je Quartalsende, aus den SEC-Meldungen der Quartals- (10-Q) und Jahresberichte (10-K):
    am Geschaeftsjahresende = Jahreswert; sonst letztes Geschaeftsjahr + laufendes Jahr bis zum Quartal - gleicher
    Zeitraum des Vorjahres. Bekannt ab Einreichung des Quartalsberichts (nur damals bereits gemeldete Werte)."""
    best: dict = {}
    for prio, c in enumerate(concepts):
        d = _rows(facts, c, units=units)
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
    # Je Geschaeftsjahr, in dem die Umsatz-Posten verschiedene Werte haben (> 2 %): der Posten der GuV dieses Jahres
    rev_alle = {c: A([c]) for c in DUR["rev"] + REV_EXTRA}
    rev_jahr: dict = {}
    # Jahr aus einem aelteren Bericht als beide Nachbarjahre: spaetere Berichte zeigen es unter einem anderen Posten
    # (angepasst, z. B. PPG 2012: 15,2 vor, 13,5 Mrd. $ nach der Abspaltung) -> ebenfalls die GuV des Jahres
    fl = out["rev"]["filed"]
    alt_basis = {d for i, d in enumerate(fl.index) if 0 < i < len(fl) - 1 and pd.notna(fl.iloc[i])
                 and fl.iloc[i] < fl.iloc[i - 1] and fl.iloc[i] < fl.iloc[i + 1]}
    for d in out["rev"].index:
        v = out["rev"].at[d, "val"]
        werte = {c: x.at[d, "val"] for c, x in rev_alle.items() if d in x.index and pd.notna(x.at[d, "val"])}
        if not (pd.notna(v) and v) or (d not in alt_basis and all(abs(w / v - 1) <= 0.02 for w in werte.values())):
            continue
        def passt(c, v, d=d):   # jede bei der SEC gemeldete Jahresangabe desselben Postens zaehlt (PPG 2012: 15,2
            return any(w and abs(v / w - 1) <= 0.02 for w in _jahreswerte(facts, c, d))   # / 13,5 / 12,7 Mrd. $)
        g = _guv_rev_jahr(cik, d, passt)
        if g and g[0] in werte and g[1] < v * 0.98 and g[3] and abs((g[1] + g[3]) / v - 1) <= 0.01:
            continue   # bisheriger Wert = Summe der getrennt gezeigten Umsatzzeilen der GuV (Snap-on): bleibt
        if g and g[0] in werte:
            rev_jahr[d] = g[0]
            x0 = rev_alle[g[0]].loc[d]   # erstmals gemeldet: derselbe Posten (Zeitpunkt-Sicht), Stand: GuV
            out["rev"].loc[d, _EMPTY] = [g[1], pd.Timestamp(g[2]), x0["val0"], x0["filed0"]]
    # Nettogewinn der Aktionaere: ohne Anteil Dritter, falls nur der Gesamtgewinn gemeldet ist
    # Gewinn der Aktionaere der Muttergesellschaft (Audit 2, Plan 4.2): nie mit Anteil der Minderheitsgesellschafter.
    # ProfitLoss allein nur fuer Zeitraeume ohne Gewinnanteil Dritter; mit Minderheitsanteil in der Bilanz nur, wenn
    # EPS x Aktienzahl derselben Basis und desselben Zeitraums ihn bestaetigt (_parent_profitloss).
    nci_ni = "NetIncomeLossAttributableToNoncontrollingInterest"
    pl = A(["ProfitLoss"])
    pfacts = _parent_profitloss(facts)
    out["ni"] = _prefer(A(["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"]),
                        _combine(pl, A([nci_ni]), -1),
                        _annual(pfacts, ["ProfitLoss"], instant=False))
    out["rev"] = _rev_teilposten(out["rev"], list(rev_alle.values()), [out["gross"], out["ebit"], out["ni"]])
    out["rev_gb"] = _rev_wachstum(facts, out["rev"], DUR["rev"] + REV_EXTRA)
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
    # Quartale eines Geschaeftsjahres mit eigenem GuV-Posten (rev_jahr): derselbe Posten fuer die 12 Monate
    t_jahr = pd.DataFrame(columns=_EMPTY)
    if rev_jahr:
        fy_e = sorted(out["rev"].index)
        t_c = {c: _ttm(facts, [c]) for c in set(rev_jahr.values())}
        rows_ = []
        for c, tt in t_c.items():
            for q in tt.index:
                e = next((x for x in fy_e if x >= q - pd.Timedelta(days=10)), None)
                if e is not None and rev_jahr.get(e) == c and (e - q).days < 370:
                    rows_.append(tt.loc[[q]])
        if rows_:
            t_jahr = pd.concat(rows_).sort_index()
    out["t_rev"] = _prefer(t_jahr, *([_ttm(facts, [rc])] if rc else []), _ttm(facts, ["Revenues"]), _ttm(facts, ["RevenuesNetOfInterestExpense"]),
                           _combine(_ttm(facts, ["InterestIncomeExpenseNet"]), _ttm(facts, ["NoninterestIncome"])),
                           _ttm(facts, DUR["rev"]))
    t_pl = _ttm(facts, ["ProfitLoss"])
    out["t_eps"] = _ttm(facts, DUR["eps"], units=("USD/shares",))
    out["t_ni"] = _prefer(_ttm(facts, ["NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"]),
                          _combine(t_pl, _ttm(facts, [nci_ni]), -1),
                          _ttm(pfacts, ["ProfitLoss"]))   # nur aus bestaetigten Teilzeitraeumen
    for k, cs in (("ocf", DUR["ocf"]), ("capex", DUR["capex"]), ("cip", ["PaymentsForConstructionInProcess"]),
                  ("div", DUR["div"]), ("ebit", DUR["ebit"]), ("da", DUR["da"])):
        out["t_" + k] = _ttm(facts, cs)
    out["t_rev"] = _rev_teilposten(out["t_rev"], lambda: [_ttm(facts, [c]) for c in DUR["rev"] + REV_EXTRA],
                                   [_ttm(facts, ["GrossProfit"]), out["t_ebit"], out["t_ni"]])
    q_ends = set(out["t_ni"].index) | set(out["t_rev"].index)
    for k in ("ltd", "ltd_nc", "ltd_c", "std", "cash"):
        out["q_" + k] = _qinst(facts, INST[k], q_ends)
    out["q_equity"] = _prefer(_qinst(facts, ["StockholdersEquity"], q_ends),
                              _combine(_qinst(facts, ["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"], q_ends),
                                       _qinst(facts, ["MinorityInterest"], q_ends), -1))
    out["q_shares"] = _qshares(facts)
    # Piotroski F-Score wie GuruFocus (letzte 12 Monate, Bilanz je Quartal): Bruttogewinn 12 Monate, Bilanzposten je Quartal
    out["t_gross"] = _prefer(_ttm(facts, ["GrossProfit"]), _combine(out["t_rev"], _ttm(facts, DUR["cogs"]), -1))
    a_ends = q_ends | {e for e in _rows(facts, "Assets")["e"]}
    for k, cs in PIO_Q.items():
        out["q_" + k] = _qinst(facts, cs, a_ends)
    # Altman Z-Score: Gewinn vor Steuern (fehlt der Posten: Gewinn inkl. Anteil Dritter + Steueraufwand), Zinsaufwand,
    # Umsatz (fehlt er im Quartal: auch regulierter + nicht regulierter Umsatz der Versorger)
    out["t_pretax"] = _prefer(_ttm(facts, AZ_PRETAX), _combine(_prefer(t_pl, _ttm(facts, ["NetIncomeLoss"])),
                                                               _ttm(facts, ["IncomeTaxExpenseBenefit"])))
    out["t_int"] = _prefer(_ttm(facts, AZ_INT), _ttm(_merged(facts, AZ_INT, "_int"), ["_int"]))
    out["t_intn"] = _prefer(_ttm(facts, AZ_INTN), _ttm(_merged(facts, AZ_INTN, "_intn"), ["_intn"]))
    # Beneish M-Score: Vertriebs- und Verwaltungskosten (sonst Verwaltung + Vertrieb), nicht-operatives Ergebnis
    out["t_sga"] = _prefer(_ttm(facts, MS_SGA), _combine(_ttm(facts, MS_SGA_PARTS[0]), _ttm(facts, MS_SGA_PARTS[1])))
    out["t_noi"] = _ttm(facts, MS_NOI)   # Ersatz (Gewinn vor Steuern - operatives Ergebnis) in ms_inputs
    out["t_iss_eq"], out["t_iss_debt"] = _ttm(facts, DS_ISS_EQ), _ttm(facts, DS_ISS_DEBT)   # Dechow F-Score
    out["t_rev_az"] = _prefer(out["t_rev"], _ttm(facts, DUR["rev"] + ["RegulatedAndUnregulatedOperatingRevenue"]))
    # Audit 2: jeder Schulden-/EV-Posten einzeln je Bilanzstichtag (Erstveroeffentlichung) - Kombination erst in
    # debt_from_tags nach festen Regeln, keine pauschale Addition
    b_ends = q_ends | {pd.Timestamp(e) for e in fy_ends}
    for t in BAL_TAGS:
        out["b_" + t] = _qinst(facts, [t], b_ends)
    for k, cs in EV_TAGS.items():
        out["b_" + k] = _qinst(facts, cs, b_ends)
    dei = facts.get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
    dd = {}
    for x in sorted(dei, key=lambda x: x["filed"]):
        dd.setdefault(x["end"], (float(x["val"]), x["filed"]))
    out["dei_shares"] = pd.DataFrame([(pd.Timestamp(e), v, pd.Timestamp(fd), v, pd.Timestamp(fd)) for e, (v, fd) in dd.items()],
                                     columns=["end"] + _EMPTY).set_index("end").sort_index() if dd else pd.DataFrame(columns=_EMPTY)
    if cik in FREMD_BIS:   # Jahreswerte der fremden Firma vor einer umgekehrten Fusion entfernen
        grenze = pd.Timestamp(FREMD_BIS[cik])
        for k in list(DUR) + list(INST) + ["rev_gb"]:
            if k in out and len(out[k]):
                out[k] = out[k][~(pd.to_datetime(out[k]["filed"]) < grenze)]
    _jahre_zusammen(out, list(DUR) + list(INST) + ["rev_gb"])
    ser = {k: {"end": [str(x.date()) for x in d.index], "val": d["val"].tolist(), "filed": [str(x.date()) for x in d["filed"]],
               "val0": d["val0"].tolist(), "filed0": [str(x.date()) for x in d["filed0"]]} for k, d in out.items()}
    ser["_v"] = CACHE_VERSION
    path.write_text(json.dumps(ser))
    time.sleep(0.15)  # SEC: hoechstens 10 Abfragen je Sekunde
    return ser


def prices(tickers: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """Monatsschlusskurse (split-bereinigt), Splits je Tag, letzter Tageskurs und dessen Datum."""
    import yfinance as yf
    yt = [yahoo_sym(t) for t in tickers]
    m = yf.download(yt, period="max", interval="1mo", auto_adjust=False, actions=True, progress=False, threads=True, group_by="column")
    close = m["Close"].copy()
    splits = m["Stock Splits"].copy() if "Stock Splits" in m else pd.DataFrame(index=close.index, columns=close.columns)
    dly = yf.download(yt, period="10d", interval="1d", auto_adjust=False, progress=False, threads=True, group_by="column")["Close"]
    last = dly.ffill().iloc[-1]
    last_d = dly.apply(lambda c: c.last_valid_index())
    back = {yahoo_sym(t): t for t in tickers}   # Yahoo-Ticker -> eigener (BRK-B -> BRK.B, NDA-FI.HE bleibt)
    for f in (close, splits):
        f.columns = [back.get(c, c.replace("-", ".")) for c in f.columns]
        f.index = pd.DatetimeIndex(f.index).tz_localize(None) if getattr(f.index, "tz", None) else pd.DatetimeIndex(f.index)
    last.index = [back.get(c, c.replace("-", ".")) for c in last.index]
    last_d.index = [back.get(c, c.replace("-", ".")) for c in last_d.index]
    return close, splits, last, last_d


PX_CUR = EXCH_CUR   # Handelswaehrung nach Boersenkuerzel


def prices_usd(close: pd.DataFrame, last: pd.Series, last_d: pd.Series) -> list[str]:
    """Kurse ausserhalb der USA (z. B. SIE.DE in Euro) in Dollar: Monatsschluss x Wechselkurs-Monatsschluss (Yahoo, gleiche
    Kerze), letzter Tageskurs x Wechselkurs desselben Tages (hoechstens 5 Tage zurueck). Ohne Kurs: Wert entfaellt.
    Rueckgabe: Hinweise."""
    import yfinance as yf
    notes = []
    by_cur: dict[str, list[str]] = {}
    for t in close.columns:
        x = exch(t)
        cur = TICKER_CUR.get(t) or (PX_CUR.get(x, "USD") if x else "USD")
        if cur != "USD":
            by_cur.setdefault(cur, []).append(t)
    for cur, ts in by_cur.items():
        faktor = 0.01 if cur == "GBp" else 1.0   # Pence -> Pfund
        sym = f"{cur.upper()}USD=X"
        fm = yf.download(sym, period="max", interval="1mo", auto_adjust=False, progress=False)["Close"]
        fd = yf.download(sym, period="1mo", interval="1d", auto_adjust=False, progress=False)["Close"]
        fm, fd = (x.iloc[:, 0] if isinstance(x, pd.DataFrame) else x for x in (fm, fd))
        for x in (fm, fd):
            x.index = pd.DatetimeIndex(x.index).tz_localize(None) if getattr(x.index, "tz", None) else pd.DatetimeIndex(x.index)
        fm, fd = fm * faktor, fd * faktor
        rate_m = fm.reindex(close.index)
        for t in ts:
            close[t] = close[t] * rate_m
            d = last_d.get(t)
            r = fd[(fd.index <= d) & (fd.index >= d - pd.Timedelta(days=5))].dropna() if pd.notna(d) else fd.iloc[:0]
            last[t] = float(last[t]) * float(r.iloc[-1]) if len(r) and pd.notna(last.get(t)) else np.nan
        notes.append(f"{len(ts)} Kurse in {cur} mit {sym} in Dollar umgerechnet")
    return notes


# ------------------------------------------------------------------ Kennzahlen
_S_CACHE: dict[int, tuple[dict, pd.DataFrame]] = {}


def _s(f: dict, k: str) -> pd.DataFrame:
    """Reihe k einer Firma als Tabelle. Laufzeit: dieselbe Reihe wird je Firma hunderte Male gebraucht; die fertige
    Tabelle wird daher je Reihen-Objekt zwischengespeichert (Schluessel = Objekt selbst, nicht nur sein Name; ersetzt
    main() eine Reihe, z. B. f["eps"], entsteht ein neuer Eintrag) und als Kopie zurueckgegeben - Ergebnis identisch."""
    x = f.get(k)
    hit = _S_CACHE.get(id(x)) if x else None
    if hit is not None and hit[0] is x:
        return hit[1].copy()
    y = x or {"end": [], "val": [], "filed": [], "val0": [], "filed0": []}
    d = pd.DataFrame({"val": y["val"], "filed": pd.to_datetime(y["filed"]), "val0": y.get("val0", y["val"]),
                      "filed0": pd.to_datetime(y.get("filed0", y["filed"]))}, index=pd.to_datetime(y["end"]))
    d = d[~d.index.duplicated(keep="last")].sort_index()
    if x:
        if len(_S_CACHE) > 4000:      # Speicher begrenzen (eine Firma hat weit weniger Reihen)
            _S_CACHE.clear()
        _S_CACHE[id(x)] = (x, d)
        return d.copy()
    return d


def split_factor(splits: pd.Series, after: pd.Timestamp) -> float:
    """Produkt der Splits NACH einem Datum (z. B. 4:1 -> 4). Aktienzahl x Faktor = heutige Aktienbasis."""
    if splits is None or not len(splits):
        return 1.0
    s = splits[(splits.index > after) & (splits > 0)]
    return float(np.prod(s.values)) if len(s) else 1.0


def checked_shares(shares: pd.Series, ni: pd.Series, eps: pd.Series, single_class: bool = True) -> pd.Series:
    """Aktienzahl gegen Nettogewinn / EPS pruefen (Audit 2, Plan 4.1). Ersetzt wird NUR ein offensichtlicher
    Einheitenfehler der SEC-Meldung, nur bei einer Stammaktiengattung und nur, wenn die EPS genau genug ist
    (|EPS| >= 0,50). Gerundete Klein-EPS (z. B. 0,02) oder mehrere Gattungen fuehren nie zu einer Ersatzzahl; fehlt die
    Zahl, bleibt sie leer.
    Einheitenfehler heisst seit 25.12.2026: Gewinn / EPS liegt um den Faktor 1.000, 1 Mio. oder 1 Mrd. neben der
    gemeldeten Zahl (Rest nach diesem Faktor zwischen 1/3 und 3, z. B. "716" statt 716 Mio. Aktien). Liegt die
    Abweichung dazwischen, ist meist die EPS-Meldung selbst falsch (Halliburton 2./3. Quartal 2021: EPS 3.519.996,66 $
    -> "41 Aktien" statt 890 Mio.; frueher KGV 0 und Dividendenrendite 19 Mio. %) - dann bleibt die gemeldete Zahl.
    Aktienzahl 0 gilt als nicht gemeldet (leer)."""
    shares = shares.where(shares != 0)
    e = eps.where(eps.abs() >= 0.5)
    implied = (ni / e).where(lambda x: x > 0)
    ratio = implied / shares
    k = np.round(np.log10(ratio.where(ratio > 0)) / 3)               # Faktor 1000^k
    rest = ratio / 1000.0 ** k
    unit_err = (k.abs().between(1, 3) & rest.between(1 / 3, 3)).fillna(False) & single_class
    return shares.where(~unit_err, implied)


# ------------------------------------------------------------------ Schulden (Plan 2.1)
def debt_from_tags(v: dict, st_ever: bool) -> tuple[float | None, str, str, str]:
    """Finanzschulden eines Stichtags aus einzelnen SEC-Posten nach festen Regeln (Korrekturplan 2.1).
    v: {Posten: Wert}. st_ever: Firma hat je kurzfristige Kredite (ShortTermBorrowings/CommercialPaper/DebtCurrent)
    gemeldet. Rueckgabe (Wert, Formel, Status, Grund); Status 'ok', 'unvollständig' oder 'fehlt'. Nie pauschale
    Addition: Gesamtposten nie neben eigenen Teilen, DebtCurrent nie neben seinen Teilen, CP nie neben ShortTermBorrowings."""
    def g(t):
        x = v.get(t)
        return None if x is None or not np.isfinite(x) else float(x)
    tol = lambda a: 0.01 * abs(a) + 1e6  # noqa: E731
    for tot, nc, cur in DEBT_FAM.values():   # Abstimmung: Gesamt = Teil langfristig + Teil faellig
        if None not in (g(tot), g(nc), g(cur)) and abs(g(tot) - g(nc) - g(cur)) > tol(g(tot)):
            return None, "", "unvollständig", f"{tot} weicht von {nc} + {cur} ab"
    dc = g(DEBT_CUR)
    if dc is not None:
        for part in (ST_BOR, ST_CP, DEBT_FAM["LTD"][2], DEBT_FAM["CLO"][2]):
            if g(part) is not None and g(part) > dc + tol(dc):
                return None, "", "unvollständig", f"{DEBT_CUR} ist kleiner als sein Teilposten {part}"
    st, st_name = (g(ST_BOR), ST_BOR) if g(ST_BOR) is not None else (g(ST_CP), ST_CP)
    cands = []
    for tot, nc, cur in DEBT_FAM.values():
        T, N, C = g(tot), g(nc), g(cur)
        if dc is not None:
            if N is not None:
                cands.append((N + dc, f"{nc} + {DEBT_CUR}"))
            elif T is not None and C is not None:
                cands.append((T + dc - C, f"{tot} + {DEBT_CUR} - {cur}"))
        else:
            lt, lt_f = (T, tot) if T is not None else ((N + C, f"{nc} + {cur}") if N is not None and C is not None else (None, ""))
            if lt is not None:
                if st is not None and C is not None and st > 0 and abs(st - C) <= tol(C):
                    # kurzfristige Kredite = faelliger Teil der langfristigen Schulden: vermutlich dieselbe Bilanzzeile
                    # (z. B. Devon "Short-term debt"), Ueberschneidung nicht aufloesbar -> Bilanz entscheidet
                    return None, "", "unvollständig", f"{st_name} gleich {cur} – möglicherweise dieselbe Bilanzzeile"
                if st is not None:
                    cands.append((lt + st, f"{lt_f} + {st_name}"))
                elif not st_ever:
                    cands.append((lt, f"{lt_f} (nie kurzfristige Kredite gemeldet)"))
    present = [t for t in BAL_TAGS if g(t) is not None]
    if not cands:
        if present:
            return None, "", "unvollständig", "keine zulässige Kombination der gemeldeten Schuldenposten (" + ", ".join(present) + ")"
        return None, "", "fehlt", "keine Schuldenposten gemeldet"
    vals = [c[0] for c in cands]
    if max(vals) - min(vals) > tol(max(abs(x) for x in vals)):
        return None, cands[0][1], "unvollständig", "zulässige Formeln ergeben verschiedene Werte"
    val, formel = cands[0]
    amb = [t for t in DEBT_AMBIG if g(t) is not None]
    if amb:
        return None, formel, "unvollständig", "mehrdeutiger Posten ohne Bilanzbeleg: " + ", ".join(amb)
    if g(DEBT_ALL) is not None and abs(val - g(DEBT_ALL)) > 0.05 * abs(g(DEBT_ALL)) + 1e6:
        return None, formel, "unvollständig", f"Ergebnis weicht von {DEBT_ALL} ab"
    return val, formel, "ok", ""


def _at(f: dict, key: str, e: pd.Timestamp):
    s = _s(f, key)
    return float(s["val0"].loc[e]) if e in s.index and pd.notna(s["val0"].loc[e]) else None


def _optional(f: dict, key: str, e: pd.Timestamp) -> tuple[float | None, str]:
    """Freiwilliger EV-Bestandteil (Minderheiten, Vorzugsaktien, Wertpapiere) zum Stichtag: gemeldet -> Wert; nie
    gemeldet (auch nicht +-400 Tage) -> 0, 'nicht vorhanden'; sonst (in Nachbarperioden gemeldet, hier nicht) -> None."""
    s = _s(f, key)
    if e in s.index and pd.notna(s["val0"].loc[e]):
        return float(s["val0"].loc[e]), "gemeldet"
    near = s[(s.index >= e - pd.Timedelta(days=400)) & (s.index <= e + pd.Timedelta(days=400))]
    return (0.0, "nicht vorhanden") if near.empty else (None, "fehlt zum Stichtag")


# ------------------------------------------------------------------ Bewertungsbasis (Plan Phase 3)
def ttm_base(f: dict, splits: pd.Series, ctx: dict) -> pd.DataFrame:
    """Je Quartals-/Jahresbericht (Periodenende E) die Bewertungsgrundlage: Stroemgroessen der letzten 12 Monate zu E,
    Bilanz zu E, Aktienzahl des Quartals E - jeweils ab Einreichung des Berichts. KEIN Auffuellen mit Werten anderer
    Stichtage (Audit 2): fehlt ein Bestandteil zu E, bleibt er leer und die davon abhaengige Kennzahl hat keinen Wert.
    Schulden je Stichtag nach debt_from_tags; Status in Spalte debt_st."""
    t = {k: _s(f, "t_" + k) for k in ("rev", "ni", "ocf", "capex", "cip", "div", "ebit", "da", "eps")}
    fy = {k: _s(f, k) for k in ("rev", "ni", "ocf", "capex", "div", "ebit", "da", "eps", "shares", "equity")}
    ends = sorted(set(t["ni"].index) | set(t["rev"].index) | set(fy["ni"].index))
    if not ends:
        return pd.DataFrame()
    idx = pd.DatetimeIndex(ends)

    def pick(k):   # 12-Monats-Wert zu E, am Geschaeftsjahresende ersatzweise der Jahreswert desselben Stichtags
        a = t[k]["val0"].reindex(idx).astype(float) if k in t else pd.Series(np.nan, index=idx)
        b = fy[k]["val0"].reindex(idx).astype(float) if k in fy else pd.Series(np.nan, index=idx)
        return a.fillna(b)

    def pick_f(k):
        a = t[k]["filed0"].reindex(idx) if k in t else pd.Series(pd.NaT, index=idx)
        b = fy[k]["filed0"].reindex(idx) if k in fy else pd.Series(pd.NaT, index=idx)
        return a.fillna(b)
    filed = pd.concat([pick_f("rev"), pick_f("ni")], axis=1).min(axis=1)
    capex = pick("capex").add(t["cip"]["val0"].reindex(idx).astype(float), fill_value=0).where(pick("capex").notna() | t["cip"]["val0"].reindex(idx).notna())
    eq = _s(f, "q_equity")["val0"].reindex(idx).astype(float).fillna(fy["equity"]["val0"].reindex(idx).astype(float))
    q_sh = _s(f, "q_shares")["val0"].reindex(idx).astype(float).fillna(fy["shares"]["val0"].reindex(idx).astype(float))
    st_ever = any(not _s(f, "b_" + x).empty for x in (ST_BOR, ST_CP, DEBT_CUR))
    debt, debt_st, debt_g = [], [], []
    for e in idx:
        dv, _, stt, gr = debt_from_tags({x: _at(f, "b_" + x, e) for x in BAL_TAGS}, st_ever)
        if stt == "fehlt" and ctx.get("debt_free"):
            dv, stt, gr = 0.0, "ok", "keine Finanzschulden (nie Schuldenposten gemeldet, Bilanz ohne Schuldenzeile)"
        debt.append(dv)
        debt_st.append(stt)
        debt_g.append(gr)
    opt = {k: [(_optional(f, "b_" + k, e)[0]) for e in idx] for k in ("nci", "pref", "sec")}
    fac = pd.Series([split_factor(splits, fd if pd.notna(fd) else e) for e, fd in zip(idx, filed)], index=idx)
    ni, eps = pick("ni"), pick("eps")
    ratio = ctx.get("ratio", 1.0)
    if ctx.get("multi"):
        # mehrere Gattungen (Plan 4.2): Aktien der gehandelten Gattung, die wirtschaftlich am Gewinn der Muttergesellschaft
        # beteiligt sind = Gewinn der Muttergesellschaft / gemeldete EPS (je Gattung "eps_per"), in gehandelten Aktien
        shares = (ni / eps.where(eps.abs() >= 0.5)).where(lambda x: x > 0) * ratio * fac
        # EPS nur im Jahresbericht (z. B. Airbnb: je Gattung in der GuV): Quartale ohne jede EPS-Angabe uebernehmen die
        # Aktienzahl des letzten Stichtags mit EPS (heutige Split-Basis), hoechstens MULTI_FFILL_TAGE lang - beide Zahlen
        # waren zum Einreichungstag des Quartals schon veroeffentlicht.
        if shares.notna().any():
            letzte = pd.Series(shares.index.where(shares.notna()), index=shares.index).ffill()
            alter = pd.Series((shares.index - pd.DatetimeIndex(letzte)).days, index=shares.index)
            luecke = eps.isna() & shares.isna() & (alter <= MULTI_FFILL_TAGE)
            shares = shares.where(~luecke, shares.ffill())
    else:
        shares = checked_shares(q_sh, ni, eps, single_class=True) * fac
    base = pd.DataFrame({"ni": ni, "rev": pick("rev"), "fcf": pick("ocf") - capex, "eq": eq, "div": pick("div").abs(),
                         "ebitda": pick("ebit") + pick("da"), "debt": debt, "debt_st": debt_st, "debt_g": debt_g,
                         "cash": _s(f, "b_cash")["val0"].reindex(idx).astype(float), "nci": opt["nci"], "pref": opt["pref"],
                         "sec": opt["sec"], "oplease": [_at(f, "b_oplease", e) for e in idx], "shares": shares, "eps": eps / ratio,
                         "filed": filed}, index=idx)
    return base.dropna(subset=["filed"]).sort_values("filed")


# Welche Bestandteile braucht welche Bewertungskennzahl (alle zum selben Stichtag)
NEEDS = {"pe": ["ni", "shares"], "ps": ["rev", "shares"], "fcf_y": ["fcf", "shares"], "pb": ["eq", "shares"],
         "dy": ["div", "shares"], "ev_ebitda": ["ebitda", "shares", "debt", "cash", "nci", "pref", "sec"]}


def _value(k: str, r: pd.Series, mcap: float) -> float | None:
    """Bewertungskennzahl aus einer Zeile der Bewertungsbasis und einem Boersenwert; None, wenn ein Bestandteil fehlt."""
    if mcap is None or not np.isfinite(mcap) or any(pd.isna(r.get(x)) for x in NEEDS[k] if x != "shares"):
        return None
    if k == "pe":
        return mcap / r["ni"] if r["ni"] > 0 else None
    if k == "ps":
        return mcap / r["rev"] if r["rev"] > 0 else None
    if k == "fcf_y":
        return r["fcf"] / mcap * 100
    if k == "pb":
        return mcap / r["eq"] if r["eq"] > 0 else None
    if k == "dy":
        return r["div"] / mcap * 100
    if k == "ev_ebitda":
        if r["debt_st"] != "ok" or not r["ebitda"] > 0:
            return None
        ev = mcap + r["debt"] + r["nci"] + r["pref"] - r["cash"] - r["sec"]
        return ev / r["ebitda"]
    return None


def apply_statement(base: pd.DataFrame, f: dict, ctx: dict) -> pd.DataFrame:
    """Zweite Quelle zum Stichtag der juengsten Bilanz (Plan 2.1): Die Zeilen einer Bilanz schliessen sich gegenseitig
    aus. Stimmen Bilanzzeilen und SEC-Posten ueberein (2 %, Finanzierungsleasing ggf. eingerechnet), gilt der
    Bilanzwert. Sind die SEC-Posten mehrdeutig/unvollstaendig, entscheidet die Bilanz - nur wenn sie mindestens so gross ist
    wie jeder gemeldete Einzelposten und (falls langfristige Posten gemeldet sind) eine langfristige Schuldenzeile hat.
    Widersprechen sich beide: 'unvollständig'. Minderheiten/Vorzugsaktien zum Stichtag aus der Bilanz (keine Zeile = 0)."""
    bs = ctx.get("bs") or {}
    if base.empty or not bs.get("date"):
        return base
    d = pd.Timestamp(bs["date"])
    hit = [e for e in base.index if abs((e - d).days) <= 5]
    if not hit:
        return base
    e = hit[-1]
    base = base.copy()
    row = base.loc[e]
    if isinstance(row, pd.DataFrame):
        row = row.iloc[-1]
    S, cfv = bs.get("sum"), row["debt"]
    fin = _at(f, "b_finlease", e) or 0.0
    lines = bs.get("lines", [])
    present = {t: _at(f, "b_" + t, e) for t in BAL_TAGS}
    present = {t: x for t, x in present.items() if x is not None}
    if S is None:
        if pd.isna(cfv) and row["debt_st"] == "fehlt" and bs.get("debt_hint"):
            val, st, gr = None, "unvollständig", "Bilanz enthält Schuldenposten, die keiner Schuldenzeile zugeordnet werden konnten"
        elif pd.isna(cfv) and row["debt_st"] == "fehlt":
            val, st, gr = 0.0, "ok", "Bilanz ohne Schuldenzeile, keine Schuldenposten gemeldet"
        elif pd.notna(cfv) and cfv == 0:
            val, st, gr = 0.0, "ok", "keine Finanzschulden"
        else:
            val, st, gr = None, "unvollständig", "Bilanz zeigt keine Schuldenzeile, SEC-Posten aber Schulden"
    elif pd.notna(cfv) and any(abs(S - x) <= 0.02 * abs(S) + 1e6 for x in (cfv, cfv + fin)):
        val, st, gr = S, "ok", "Bilanzzeilen stimmen mit den SEC-Posten überein"
    elif pd.isna(cfv):
        lt_reported = any(t in present for fam in DEBT_FAM.values() for t in (fam[0], fam[1]))
        has_lang = any(x["sec"] == "lang" for x in lines)
        if present and S + 1e6 < max(present.values()):
            val, st, gr = None, "unvollständig", "Bilanzzeilen kleiner als ein gemeldeter SEC-Schuldenposten"
        elif lt_reported and not has_lang:
            val, st, gr = None, "unvollständig", "SEC meldet langfristige Schulden, Bilanz zeigt keine langfristige Schuldenzeile"
        else:
            val, st, gr = S, "ok", "aus den Bilanzzeilen (SEC-Posten allein nicht eindeutig: " + (row["debt_g"] or "fehlen") + ")"
    else:
        val, st, gr = None, "unvollständig", f"Bilanzzeilen ({S / 1e9:.2f} Mrd.) und SEC-Posten ({cfv / 1e9:.2f} Mrd.) weichen ab"
    base.loc[e, ["debt", "debt_st", "debt_g"]] = [val, st, gr]
    base.loc[e, "nci"] = bs.get("nci", 0.0) if bs.get("nci_line") or pd.isna(row["nci"]) else row["nci"]
    base.loc[e, "pref"] = bs.get("pref", 0.0) if bs.get("pref_line") or pd.isna(row["pref"]) else row["pref"]
    return base


def shares_now(base: pd.DataFrame, ctx: dict, today: pd.Timestamp) -> tuple[float | None, dict]:
    """Heutige Aktienzahl (gehandelte Gattung bzw. wirtschaftlich beteiligte Aktien in gehandelten Aktien) mit
    zeitlicher Gueltigkeit (Plan 4.3). Eine Gattung: Deckblatt-Zahl zum eigenen Stichtag, Splits danach umgerechnet;
    gueltig hoechstens 135 Tage; weicht Yahoos aktuelle Zahl um mehr als 10 % ab, ist sie veraltet (Yahoo nur Ausloeser).
    Mehrere Gattungen (Plan 4.2): Gewinn der Muttergesellschaft / EPS (12 Monate) der juengsten Meldung - nur, wenn eine
    Deckblatt-Variante (gehandelte Gattung, alle 1:1, kuratiertes Verhaeltnis) diese Zahl auf 15 % bestaetigt."""
    splits = ctx.get("splits", pd.Series(dtype=float))
    ys = ctx.get("yahoo_shares")
    if ctx.get("multi"):
        # Bezugsgroesse: Gewinn der Muttergesellschaft / EPS der gehandelten Gattung (juengster Stichtag). Heutiger Wert:
        # die Deckblatt-Variante, die diese Bezugsgroesse am naechsten (hoechstens 15 %) trifft - aus dem juengsten
        # Deckblatt, damit Rueckkaeufe/Ausgaben seit dem Stichtag enthalten sind.
        rows = base[base["shares"].notna()]
        if rows.empty:
            return None, {"st": "nicht verfügbar", "g": "mehrere Aktiengattungen: Gewinn je Aktie zu klein oder fehlt, Zuordnung nicht prüfbar"}
        e = rows.index[-1]
        ref = float(rows["shares"].iloc[-1])
        if (today - e).days > 730:
            return None, {"st": "nicht verfügbar", "d": str(e.date()),
                          "g": f"mehrere Aktiengattungen: Gewinn ÷ EPS zuletzt zum {e:%d.%m.%Y}, Zuordnung nicht prüfbar"}
        cands = ctx.get("class_cands", {})
        cd = ctx.get("cover_date")
        if not cd:
            return None, {"st": "nicht verfügbar", "d": str(e.date()), "g": "mehrere Aktiengattungen: kein Deckblatt"}
        cdt = pd.Timestamp(cd)
        fc = split_factor(splits, cdt)
        conf = sorted((abs(x * fc / ref - 1), k, x * fc) for k, x in cands.items() if x)
        conf = [c for c in conf if c[0] <= 0.15]
        if not conf:
            return None, {"st": "nicht verfügbar", "d": str(e.date()),
                          "g": "mehrere Aktiengattungen: keine Deckblatt-Zahl bestätigt Gewinn ÷ EPS (" +
                               ", ".join(f"{k} {x / 1e6:,.0f} Mio." for k, x in cands.items() if x) + f" gegen {ref / 1e6:,.0f} Mio.)"}
        dev, k, sh = conf[0]
        st, gr = "ok", (f"Deckblatt Stand {cdt:%d.%m.%Y} ({k}), bestätigt durch Gewinn ÷ EPS zum {e:%d.%m.%Y} "
                        f"(Abweichung {dev * 100:.1f} %)")
        if (today - cdt).days > 135:
            st, gr = "veraltet", f"Deckblatt-Stand {cdt:%d.%m.%Y} älter als 135 Tage"
        tc = cands.get("gehandelte Gattung")
        if ys and tc and abs(tc * fc / ys - 1) > 0.10 and abs(sh / ys - 1) > 0.10:
            st, gr = "veraltet", f"mögliche Kapitalmaßnahme nach dem Stand {cdt:%d.%m.%Y} (Yahoo weicht ab)"
        return sh, {"st": st, "d": str(cdt.date()), "g": gr, "q": "Deckblatt + SEC (Gewinn/EPS)"}
    cv, cd = ctx.get("cover_shares"), ctx.get("cover_date")
    if cv and cd:
        cdt = pd.Timestamp(cd)
        sh = cv * split_factor(splits, cdt)
        st, gr = "ok", f"Deckblatt des Berichts, Stand {cdt:%d.%m.%Y}"
        if (today - cdt).days > 135:
            st, gr = "veraltet", f"Deckblatt-Stand {cdt:%d.%m.%Y} älter als 135 Tage"
        if ys and abs(sh / ys - 1) > 0.10:
            st, gr = "veraltet", f"mögliche Kapitalmaßnahme nach dem Stand {cdt:%d.%m.%Y} (Yahoo weicht um {abs(sh / ys - 1) * 100:.0f} % ab)"
            # Gegenprobe: Gewinn / EPS des juengsten Berichts (hoechstens 135 Tage vor dem Deckblatt). Widerspricht auch
            # sie der Deckblatt-Zahl um mehr als 5 %, ist die Zahl nicht bestaetigt (z. B. ausgegebene statt umlaufende
            # Aktien) -> nicht verfuegbar statt veraltet.
            ok_rows = base[(base["eps"].abs() >= 0.5) & (base["ni"] > 0)]
            ok_rows = ok_rows[(ok_rows.index <= cdt) & ((cdt - ok_rows.index).days <= 135)]
            if not ok_rows.empty:
                r0 = ok_rows.iloc[-1]
                ref = r0["ni"] / r0["eps"] * split_factor(splits, r0["filed"])
                if abs(sh / ref - 1) > 0.05:
                    return None, {"st": "nicht verfügbar", "d": str(cdt.date()),
                                  "g": f"Deckblatt-Zahl {sh / 1e6:,.0f} Mio. (Stand {cdt:%d.%m.%Y}) weder durch Yahoo "
                                       f"({ys / 1e6:,.0f} Mio.) noch durch Gewinn ÷ EPS zum {ok_rows.index[-1]:%d.%m.%Y} "
                                       f"({ref / 1e6:,.0f} Mio.) bestätigt"}
        return sh, {"st": st, "d": str(cdt.date()), "g": gr, "q": "Deckblatt (dei)"}
    rows = base[base["shares"].notna()]
    if rows.empty:
        return None, {"st": "nicht verfügbar", "g": "keine Aktienzahl gemeldet"}
    e = rows.index[-1]
    st = "Näherung" if (today - e).days <= 190 + 135 else "veraltet"
    return float(rows["shares"].iloc[-1]), {"st": st, "d": str(e.date()), "g": "Quartalsdurchschnitt (kein Deckblatt-Wert)", "q": "SEC"}


def now_values(base: pd.DataFrame, ctx: dict, px: float | None, today: pd.Timestamp) -> tuple[dict, dict, float | None]:
    """Heutige Bewertung je Kennzahl mit Status (Plan Phasen 1, 3, 4): heutiger Kurs x heutige Aktienzahl gegen den
    juengsten Satz, in dem ALLE Bestandteile zum selben Stichtag vorliegen. Stichtag > 2 Quartale hinter der juengsten
    Meldung -> 'veraltet'. Kein Bestandteil wird ersetzt oder auf 0 gesetzt."""
    now, meta = {}, {}
    if base.empty or not px:
        return now, meta, None
    sh, sm = shares_now(base, ctx, today)
    meta["shares"] = sm
    mcap = px * sh if sh else None
    latest = base.index.max()
    for k, need in NEEDS.items():
        if k == "ev_ebitda" and ctx.get("finance_arm"):
            meta[k] = {"st": "nicht vergleichbar", "g": "Konzern mit Finanzierungssparte (" + ", ".join(ctx.get("arm_groups", [])) +
                       "): Schulden und EBITDA der Sparte lassen sich nicht vom Industriegeschäft trennen"}
            continue
        if mcap is None:
            meta[k] = {"st": "nicht verfügbar", "g": "Aktienzahl: " + sm.get("g", "")}
            continue
        okrow = base.apply(lambda r: all(pd.notna(r[x]) for x in need if x != "shares") and (k != "ev_ebitda" or r["debt_st"] == "ok"), axis=1)
        cand = base[okrow]
        if cand.empty:
            lr = base.iloc[-1]
            miss = [x for x in need if x != "shares" and pd.isna(lr[x])]
            gr = ("Schulden " + lr["debt_st"] + ": " + lr["debt_g"]) if k == "ev_ebitda" and lr["debt_st"] != "ok" else \
                 "fehlt zum Stichtag: " + ", ".join(miss)
            meta[k] = {"st": "nicht verfügbar", "g": gr}
            continue
        r = cand.iloc[-1]
        e = cand.index[-1]
        val = _value(k, r, mcap)
        if val is None or not np.isfinite(val):
            meta[k] = {"st": "nicht verfügbar", "d": str(e.date()), "g": "nicht sinnvoll (z. B. Verlust oder negatives Eigenkapital)"}
            continue
        st, gr = "ok", ""
        if (latest - e).days > 730:
            miss = [x for x in need if x != "shares" and pd.isna(base.iloc[-1][x])]
            meta[k] = {"st": "nicht verfügbar", "d": str(e.date()),
                       "g": f"jüngster vollständiger Stand {e:%d.%m.%Y} älter als 2 Jahre" + (" (fehlt seither: " + ", ".join(miss) + ")" if miss else "")}
            continue
        if (latest - e).days > 190:
            st, gr = "veraltet", f"jüngster vollständiger Stand {e:%d.%m.%Y}, neuere Meldung zum {latest:%d.%m.%Y} ohne alle Bestandteile"
        if sm["st"] in ("veraltet", "Näherung") and st == "ok":
            st, gr = sm["st"], "Aktienzahl: " + sm["g"]
        now[k] = val
        meta[k] = {"st": st, "d": str(e.date()), "f": str(pd.Timestamp(r["filed"]).date()), "g": gr}
        if k == "ev_ebitda":
            meta[k]["teile"] = {"Börsenwert": mcap, "Finanzschulden": r["debt"], "Minderheitsanteile": r["nci"],
                                "Vorzugsaktien": r["pref"], "Kasse": r["cash"], "Wertpapiere kurzfristig": r["sec"],
                                "EBITDA 12 Monate": r["ebitda"]}
            meta[k]["schulden"] = r["debt_g"]
            if pd.notna(r.get("oplease")) and r.get("oplease"):
                meta[k]["leasing"] = f"Leasingverbindlichkeiten aus operativem Leasing {r['oplease'] / 1e9:,.1f} Mrd. $ (nicht enthalten)"
    return now, meta, mcap


def _basisbruch(rev: pd.Series, ni: pd.Series) -> pd.Series:
    """True fuer Jahre, deren Umsatz gegenueber dem Vorjahr auf ein Drittel faellt oder sich verdreifacht, waehrend der
    Gewinn in beiden Jahren positiv ist und sich hoechstens verdoppelt bzw. halbiert: andere Abgrenzung des Umsatzes
    (Adyen 2023 netto statt brutto, Erie 2013 ohne die Exchange), kein echtes Wachstum -> kein Umsatzwachstum."""
    r, n = rev.astype(float), ni.astype(float)
    q, qn = r / r.shift(1), n / n.shift(1)
    return ((q > 3) | (q < 1 / 3)) & (n > 0) & (n.shift(1) > 0) & qn.between(0.5, 2)


STEUER_ERSATZ = 0.25   # Steuersatz fuer NOPAT, wenn Steueraufwand oder Gewinn vor Steuern fehlt bzw. nicht positiv ist


def wertschoepfung_jahre(f: dict, col, eq: pd.Series, assets: pd.Series, ca: pd.Series, debt: pd.Series,
                         ebit: pd.Series, ni: pd.Series, shares: pd.Series) -> dict:
    """Jahreswerte fuer EVA/MVA, Tobins Q, Buch-, Substanz- und Liquidationswert (Waehrung wie die uebrigen Posten).
    tax_r = Steueraufwand / Gewinn vor Steuern (0-50 %, sonst STEUER_ERSATZ); nopat = EBIT x (1 - tax_r);
    ic = investiertes Kapital = Eigenkapital + Finanzschulden - Kasse; roic = nopat / Mittel ic Vorjahr und Jahr;
    liab = Verbindlichkeiten (fehlt der Posten: Bilanzsumme - Eigenkapital); bv_ps = Buchwert je Aktie;
    tbv_ps = Substanzwert je Aktie = (Eigenkapital - Goodwill - immaterielle Werte) / Aktien (nur wenn die Posten in
    den Daten sind; nie gemeldet = 0); ncav_ps = Liquidationswert je Aktie nach Graham (Net Current Asset Value) =
    (Umlaufvermoegen - alle Ansprueche vor den Stammaktionaeren) / Aktien; diese Ansprueche = Bilanzsumme - Eigenkapital
    der Aktionaere (Verbindlichkeiten, Vorzugs- und Zwischenkapital, Anteile Dritter), mindestens die Verbindlichkeiten.
    Aktien je heutiger Split-Basis wie EPS."""
    pos = lambda s: s.where(s > 0)  # noqa: E731
    pretax, tax = col("pretax"), col("tax")
    tr = (tax / pos(pretax)).where(lambda x: x.between(0, 0.5))
    tr_ok = tr.notna()
    tr = tr.fillna(STEUER_ERSATZ)
    nopat = ebit * (1 - tr)
    cash = col("cash")
    ic = eq + debt - cash.fillna(0)
    ic_m = pd.concat([ic, ic.shift(1)], axis=1).mean(axis=1, skipna=False)
    roic = nopat / pos(ic_m) * 100
    liab = col("liab").fillna(assets - eq)
    def da(k: str) -> pd.Series:             # Posten, den die Datei kennt (neu geladen): fehlendes Jahr = 0, sonst leer
        return col(k).fillna(0) if f.get(k) is not None else pd.Series(np.nan, index=eq.index)
    tbv = eq - da("gw") - da("intang")
    sh = pos(shares)
    return {"tax_r": (tr * 100).where(ebit.notna()), "tax_ok": tr_ok.astype(float).where(ebit.notna()),
            "nopat": nopat / 1e9, "ic": ic / 1e9, "roic": roic, "eq": eq / 1e9, "debt": debt / 1e9,
            "cash": cash / 1e9, "liab": liab / 1e9, "assets": assets / 1e9, "int": col("int").abs() / 1e9,
            "bv_ps": eq / sh, "tbv_ps": tbv / sh, "ncav_ps": (ca - np.fmax(liab, assets - eq)) / sh}


def fcff_jahre(f: dict, col, idx: pd.DatetimeIndex, ca: pd.Series, cl: pd.Series, nopat: pd.Series, div: pd.Series,
               shares: pd.Series) -> dict:
    """Free Cashflow to the Firm selbst aus dem Abschluss (Brutto-/Entity-Verfahren): fcff = NOPAT + Abschreibungen
    - Investitionen in Sachanlagen - Zunahme des operativen Working Capital (ohne Firmenkaeufe). Operatives Working
    Capital nwc = (Umlaufvermoegen - Kasse - kurzfristige Wertpapiere) - (kurzfristige Verbindlichkeiten - kurzfristige
    Finanzschulden); fehlt ein Posten zum Stichtag, bleibt nwc (und damit fcff) leer. Kurzfristige Finanzschulden =
    DebtCurrent, sonst faelliger Teil langfristiger Schulden + kurzfristige Kredite (bzw. Commercial Paper).
    Dazu fuer die Bruecke vom Unternehmenswert zum Eigenkapitalwert: Wertpapiere, Anteile Dritter, Vorzugsaktien,
    operative Leasingverbindlichkeiten (lease) und Pensionsunterdeckung vor Steuern (pens; leer, solange die Posten
    fuer die Firma noch nicht geladen sind);
    dps = gezahlte Dividenden / Aktien (heutige Split-Basis). Alles in Mrd. (Waehrung der Posten) bzw. je Aktie."""
    def stich(key: str) -> pd.Series:
        return pd.Series([_at(f, "b_" + key, e) for e in idx], index=idx, dtype=float)
    def opt(key: str) -> pd.Series:
        return pd.Series([_optional(f, "b_" + key, e)[0] for e in idx], index=idx, dtype=float)
    cur = stich(DEBT_CUR)
    teil = stich("LongTermDebtCurrent").fillna(0) + stich(ST_BOR).fillna(stich(ST_CP)).fillna(0)
    cd = cur.fillna(teil)
    sec = opt("sec")
    nwc = (ca - col("cash") - sec) - (cl - cd)
    da_, capex = col("da"), col("capex")
    gap = pd.Series(idx, index=idx).diff().dt.days
    d_nwc = nwc.diff().where(gap.between(330, 400))
    fcff = nopat + da_ - capex - d_nwc
    sh = shares.where(shares > 0)
    # Leasing (operativ, nach US-GAAP nicht in den Finanzschulden): gesamt, sonst langfristig + kurzfristig
    lease = stich("oplease").fillna(stich("oplease_nc") + stich("oplease_c").fillna(0))
    if "b_oplease_nc" in f:   # neue Posten geladen: in +-400 Tagen weder Gesamt- noch langfristiger Posten = kein Leasing
        lease = lease.where(lease.notna() | ~(opt("oplease").eq(0) & opt("oplease_nc").eq(0)), 0.0)
    # Pensionen: Unterdeckung = negativer Ausfinanzierungsstatus, sonst Pensionsrueckstellung der Bilanz; Ueberdeckung -> 0
    if "b_pens_fs" in f:
        fs, bil = stich("pens_fs"), stich("pens_bil")
        pens = (-fs).clip(lower=0).fillna(bil)
        nie = opt("pens_fs").eq(0) & opt("pens_bil").eq(0)     # weder Status noch Rueckstellung je gemeldet
        pens = pens.where(pens.notna() | ~nie, 0.0)
    else:
        pens = pd.Series(np.nan, index=idx)
    return {"da": da_ / 1e9, "capex": capex / 1e9, "ocf": col("ocf") / 1e9, "nwc": nwc / 1e9, "fcff": fcff / 1e9,
            "sec": sec / 1e9, "nci": opt("nci") / 1e9, "pref": opt("pref") / 1e9, "dps": div / sh,
            "lease": lease / 1e9, "pens": pens / 1e9}


def compute(f: dict, close: pd.Series, splits: pd.Series, cpi: pd.Series | None = None, ctx: dict | None = None) -> dict:
    """Kennzahlen einer Firma (Jahresgrafiken, Bewertung je Monat, heutige Werte mit Status). ctx: Angaben aus dem
    juengsten Bericht (Deckblatt, Bilanzzeilen, Finanzierungssparte, Gattungen) und heutiger Kurs - siehe main."""
    ctx = ctx or {}
    v = {k: _s(f, k) for k in list(DUR) + list(INST)}
    ends = sorted(set(v["rev"].index) | set(v["ni"].index))
    if not ends:
        return {}
    idx = pd.DatetimeIndex(ends)
    col = lambda k: v[k]["val"].reindex(idx)  # noqa: E731
    filed = pd.concat([v[k]["filed"].reindex(idx) for k in ("rev", "ni")], axis=1).max(axis=1)
    rev, ni, ebit, ocf = col("rev"), col("ni"), col("ebit"), col("ocf")
    gross = col("gross").fillna(rev - col("cogs"))
    fcf = ocf - col("capex")   # Free Cashflow nur, wenn Investitionen gemeldet sind
    eq, assets, ca, cl = col("equity"), col("assets"), col("ca"), col("cl")
    st_ever = any(not _s(f, "b_" + x).empty for x in (ST_BOR, ST_CP, DEBT_CUR))
    debt = pd.Series([debt_from_tags({x: _at(f, "b_" + x, e) for x in BAL_TAGS}, st_ever)[0] for e in idx], index=idx, dtype=float)
    if ctx.get("debt_free"):
        debt = debt.fillna(0.0)
    fac = pd.Series([split_factor(splits, fd if pd.notna(fd) else e) for e, fd in zip(idx, filed)], index=idx)
    ratio = ctx.get("ratio", 1.0)
    if ctx.get("multi"):
        shares = (ni / col("eps").where(col("eps").abs() >= 0.5)).where(lambda x: x > 0) * ratio * fac
    else:
        shares = checked_shares(col("shares"), ni, col("eps"), single_class=True) * fac
    eps = col("eps") / fac / ratio   # je gehandelter Aktie (heutige Split-Basis)
    div = col("div").abs()
    pos = lambda s: s.where(s > 0)  # noqa: E731
    gm = gross / pos(rev) * 100
    if ctx.get("cik") in YAHOO_CIK:   # Yahoo: Bruttogewinn ueber Umsatz (negative Herstellkosten, z. B. Scout24 nach
        gm = gm.where(~(gross > rev))  # Gesamtkostenverfahren) ist kein Bruttogewinn -> keine Angabe
    yearly = {
        "rev": rev / 1e9, "rev_g": rev.pct_change(fill_method=None) * 100, "gm": gm, "om": ebit / pos(rev) * 100,
        "nm": ni / pos(rev) * 100, "ni": ni / 1e9, "eps": eps, "fcf": fcf / 1e9, "fcf_m": fcf / pos(rev) * 100,
        "roe": ni / pos(eq) * 100, "roa": ni / pos(assets) * 100, "de": debt / pos(eq), "cr": ca / pos(cl),
        "shares": shares / 1e9, "payout": div / pos(ni) * 100, "ebit": ebit / 1e9,
    }
    gap = pd.Series(idx, index=idx).diff().dt.days
    yearly["rev_g"] = yearly["rev_g"].where(gap.between(330, 400))
    gb = _s(f, "rev_gb")   # Wachstum aus einem Bericht (gleiche Abgrenzung beider Jahre); ohne einen solchen Bericht
    if not gb.empty:       # nur das Verhaeltnis der Jahreswerte, wenn beide aus demselben Bericht stammen, sonst keine Angabe
        gbv = gb["val"].astype(float).reindex(idx) * 100 if not gb.empty else pd.Series(np.nan, index=idx)
        rf = v["rev"]["filed"].reindex(idx)
        nie = (v["rev"]["val"].astype(float) - v["rev"]["val0"].astype(float)).abs().reindex(idx) <= 1e-6 * rev.abs()
        gleich = rf.eq(rf.shift(1)) | (nie & nie.shift(1, fill_value=False))   # derselbe Bericht oder beide nie angepasst
        yearly["rev_g"] = gbv.where(gbv.notna(), yearly["rev_g"].where(gleich)).where(yearly["rev_g"].notna())
    yearly["rev_g"] = yearly["rev_g"].where(~_basisbruch(rev, ni))
    yearly["div"] = div / 1e9
    yearly.update(wertschoepfung_jahre(f, col, eq, assets, ca, debt, ebit, ni, shares))
    yearly.update(fcff_jahre(f, col, idx, ca, cl, yearly["nopat"] * 1e9, div, shares))
    out = {}
    for k, s_ in yearly.items():
        s_ = s_.replace([np.inf, -np.inf], np.nan).dropna()
        out[k] = {"d": [str(x.date()) for x in s_.index], "v": [round(float(x), 4) for x in s_.values]}
    # Bewertung je Monat: Bewertungsbasis des zuletzt eingereichten Berichts (Erstveroeffentlichung, ab Einreichung);
    # fehlt dort ein Bestandteil, hat die Kennzahl in diesem Monat keinen Wert (kein Rueckgriff auf andere Stichtage)
    base = apply_statement(ttm_base(f, splits, ctx), f, ctx)
    c = close.dropna()
    if len(c) and not base.empty:
        mi = c.index
        p_ = base["filed"].searchsorted(mi + pd.offsets.MonthEnd(0), side="right") - 1
        keys = list(NEEDS) if not ctx.get("finance_arm") else [k for k in NEEDS if k != "ev_ebitda"]
        series = {k: {} for k in keys}
        for m, q in zip(mi, p_):
            if q < 0:
                continue
            r = base.iloc[q]
            mc = float(c.loc[m]) * r["shares"] if pd.notna(r["shares"]) else None
            for k in keys:
                x = _value(k, r, mc)
                if x is not None and np.isfinite(x):
                    series[k][m] = x
        for k, d_ in series.items():
            if d_:
                out[k] = {"d": [str(x.date())[:7] for x in d_], "v": [round(float(x), 4) for x in d_.values()]}
        # Shiller-KGV: Kurs / Mittel der 10 zuletzt veroeffentlichten Jahres-EPS (je gehandelter Aktie), inflationsbereinigt
        if cpi is not None and len(cpi):
            fyb = pd.DataFrame({"eps": (v["eps"]["val0"].reindex(idx).astype(float) / ratio),
                                "filed": pd.concat([v[k]["filed0"].reindex(idx) for k in ("rev", "ni")], axis=1).min(axis=1)}).dropna(subset=["filed"])
            fyb["eps"] = fyb["eps"] / pd.Series([split_factor(splits, fd) for fd in fyb["filed"]], index=fyb.index)
            fyb = fyb.sort_values("filed")
            pos_fy = fyb["filed"].searchsorted(mi + pd.offsets.MonthEnd(0), side="right") - 1
            cape = {}
            for m, q in zip(mi, pos_fy):
                last10 = fyb.iloc[max(0, q - 9):q + 1]
                if q < 0 or len(last10) < 10 or last10["eps"].isna().any():
                    continue
                c_now = cpi.asof(m - pd.offsets.MonthBegin(1))
                real = [e_ * c_now / cpi.asof(pd.Timestamp(en).to_period("M").to_timestamp()) for e_, en in zip(last10["eps"], last10.index)]
                avg = float(np.mean(real))
                if avg > 0 and np.isfinite(avg):
                    cape[m] = float(c.loc[m]) / avg
            if cape:
                out["cape"] = {"d": [str(x.date())[:7] for x in cape], "v": [round(float(x), 4) for x in cape.values()]}
    if len(c):   # auch ohne Bewertungsbasis: Kurs und heutiger Wert aus den heutigen Kennzahlen
        fyb2 = pd.DataFrame({"eps": v["eps"]["val0"].reindex(idx).astype(float) / ratio,
                             "filed": pd.concat([v[k]["filed0"].reindex(idx) for k in ("rev", "ni")], axis=1).min(axis=1)}).dropna()
        if not fyb2.empty:   # Jahres-EPS auf heutige Split-Basis (wie Shiller-KGV)
            fyb2["eps"] = fyb2["eps"] / pd.Series([split_factor(splits, fd) for fd in fyb2["filed"]], index=fyb2.index)
        out["_fv"] = fair_value(base, c, fyb2.sort_values("filed"), ctx.get("aaa"))
    fs = piotroski(**pio_inputs(f, splits, bool(ctx.get("debt_free"))))
    if fs:
        out["fscore"] = {"d": [x["d"] for x in fs], "v": [x["s"] for x in fs]}
        out["_fs"] = fs[-1]
    zs = altman(**az_inputs(f, splits, c, ctx.get("ratio", 1.0)))
    zh = [x for x in zs if x["z"] is not None]
    if zh:
        out["zscore"] = {"d": [x["d"] for x in zh], "v": [round(x["z"], 4) for x in zh]}
    if zs:
        out["_az"] = zs[-1]
    ms = beneish(ms_inputs(f, splits, bool(ctx.get("debt_free"))))
    if ms:
        out["mscore"] = {"d": [x["d"] for x in ms], "v": [round(x["m"], 4) for x in ms]}
        out["_ms"] = ms[-1]   # juengstes Quartal mit vollstaendiger Bilanz; heute mit heutigem Boersenwert (main)
    dsc = dechow(ds_inputs(f, splits, bool(ctx.get("debt_free"))))
    if dsc:
        out["acc"] = {"d": [x["d"] for x in dsc], "v": [round(x["acc"], 3) for x in dsc]}
        out["dscore"] = {"d": [x["d"] for x in dsc], "v": [round(x["f"], 4) for x in dsc]}
    out["_base"] = base
    out["_eps_now"] = eps.dropna().iloc[-10:] if eps.notna().any() else None
    out["_fy"] = str(idx[-1].date())
    return out


# ------------------------------------------------------------------ Piotroski F-Score
FS_MAX_AGE = 400   # Tage: aelteres juengstes Quartal ergibt keinen heutigen F-Score


def _near(idx: pd.DatetimeIndex, d: pd.Timestamp, tol: int = 15):
    """Quartalsende in idx, das hoechstens tol Tage von d entfernt ist (sonst None)."""
    if not len(idx):
        return None
    j = int(np.argmin(np.abs((idx - d).days)))
    return idx[j] if abs((idx[j] - d).days) <= tol else None


def piotroski(ni: pd.Series, ocf: pd.Series, rev: pd.Series, gross: pd.Series, assets: pd.Series, ca: pd.Series,
              cl: pd.Series, ltd: pd.Series, shares: pd.Series) -> list[dict]:
    """Piotroski F-Score (Piotroski 2000) je Quartalsende, gerechnet wie GuruFocus: Gewinn, Cashflow, Umsatz und
    Bruttogewinn der letzten 12 Monate (ni, ocf, rev, gross), Bilanzposten am Quartalsende; t = Quartal, t4 = gleiches
    Quartal ein Jahr frueher, t8 = zwei Jahre frueher. 9 Fragen zu je 0/1 Punkt:
    1 ROA = Gewinn(t) / Bilanzsumme(t4) > 0; 2 operativer Cashflow(t) > 0; 3 ROA(t) > ROA(t4) = Gewinn(t4) / Bilanzsumme(t8);
    4 Cashflow(t) > Gewinn(t); 5 Verschuldung = langfristige Schulden inkl. Leasing(t) / Mittel der Bilanzsumme aller
    Quartalsenden t4..t nicht hoeher als ein Jahr zuvor; 6 Current Ratio(t) > Current Ratio(t4); 7 Aktienzahl (verwaessert,
    Quartal) t <= t4; 8 Bruttomarge(t) > Bruttomarge(t4); 9 Umsatz(t) / Bilanzsumme(t4) > Umsatz(t4) / Bilanzsumme(t8).
    Fehlt ein Posten, bleibt die Frage leer (None) und zaehlt nicht; n = Zahl der beantworteten Fragen."""
    def g(sr, d):
        if d is None or d not in sr.index:
            return None
        v = sr[d]
        return float(v) if pd.notna(v) and np.isfinite(float(v)) else None
    A = assets.dropna().sort_index()
    out = []
    for t in sorted(ni.dropna().index):
        t4 = _near(ni.index, t - pd.DateOffset(years=1))
        if t4 is None:
            continue
        t8 = _near(A.index, t4 - pd.DateOffset(years=1))
        q, x = [None] * 9, {}
        a4, a8 = g(A, _near(A.index, t4)), g(A, t8)
        n0, n4, c0 = g(ni, t), g(ni, t4), g(ocf, t)
        if n0 is not None and a4 and a4 > 0:
            x["roa"] = n0 / a4
            q[0] = int(x["roa"] > 0)
            if n4 is not None and a8 and a8 > 0:
                x["roa_v"] = n4 / a8
                q[2] = int(x["roa"] > x["roa_v"])
        if c0 is not None:
            x["ocf"] = c0
            q[1] = int(c0 > 0)
            if n0 is not None:
                x["ni"] = n0
                q[3] = int(c0 > n0)
        avg = {}
        for k, end in (("t", t), ("v", t4)):   # Mittel der Bilanzsumme ueber die Quartalsenden des Jahres (wie GuruFocus)
            w = A[(A.index >= end - pd.DateOffset(years=1) - pd.Timedelta(days=15)) & (A.index <= end + pd.Timedelta(days=15))]
            if len(w) >= 2 and abs((w.index[0] - (end - pd.DateOffset(years=1))).days) <= 15 and abs((w.index[-1] - end).days) <= 15:
                avg[k] = float(w.mean())
        d0, d4 = g(ltd, _near(ltd.index, t)), g(ltd, _near(ltd.index, t4))
        if d0 is not None and d4 is not None and avg.get("t") and avg.get("v"):
            x["lev"], x["lev_v"], x["debt"], x["debt_v"], x["avg_a"], x["avg_a_v"] = d0 / avg["t"], d4 / avg["v"], d0, d4, avg["t"], avg["v"]
            q[4] = int(x["lev"] <= x["lev_v"])
        ca0, cl0, ca4, cl4 = g(ca, _near(ca.index, t)), g(cl, _near(cl.index, t)), g(ca, _near(ca.index, t4)), g(cl, _near(cl.index, t4))
        if None not in (ca0, cl0, ca4, cl4) and cl0 > 0 and cl4 > 0:
            x["cr"], x["cr_v"] = ca0 / cl0, ca4 / cl4
            q[5] = int(x["cr"] > x["cr_v"])
        s0, s4 = g(shares, _near(shares.index, t)), g(shares, _near(shares.index, t4))
        if s0 is not None and s4 is not None:
            x["sh"], x["sh_v"] = s0, s4
            q[6] = int(s0 <= s4)
        r0, r4, g0, g4 = g(rev, t), g(rev, t4), g(gross, t), g(gross, t4)
        if None not in (r0, r4, g0, g4) and r0 > 0 and r4 > 0:
            x["gm"], x["gm_v"] = g0 / r0, g4 / r4
            q[7] = int(x["gm"] > x["gm_v"])
        if None not in (r0, r4) and a4 and a8 and a4 > 0 and a8 > 0:
            x["at"], x["at_v"] = r0 / a4, r4 / a8
            q[8] = int(x["at"] > x["at_v"])
        n = sum(v is not None for v in q)
        if n:
            out.append({"d": str(t.date()), "d_v": str(t4.date()), "s": sum(v for v in q if v is not None), "n": n, "q": q, "x": x})
    return out


def pio_inputs(f: dict, splits: pd.Series, debt_free: bool = False) -> dict:
    """Reihen fuer piotroski() aus den SEC-Daten einer Firma. Schulden = langfristige Schulden (ohne faelligen Teil, sonst
    inkl. Finanzierungsleasing, sonst gesamt minus faelliger Teil) + langfristige Leasingverbindlichkeiten (operativ und
    Finanzierung, soweit gemeldet) - wie GuruFocus 'Long-Term Debt & Capital Lease Obligation'. Fehlt der Schuldenposten,
    gilt 0 nur bei schuldenfreien Firmen, sonst bleibt die Frage leer. Aktienzahl: verwaesserter Quartalsdurchschnitt
    (im 4. Quartal der Jahresdurchschnitt), auf heutige Splits umgerechnet."""
    val = lambda k: _s(f, k)["val"].astype(float)  # noqa: E731
    ends = sorted(set(_s(f, "q_assets").index) | set(_s(f, "t_ni").index))
    ix = pd.DatetimeIndex(ends)
    nc, lcl, lt, lc = (val(k).reindex(ix) for k in ("q_ltd_nc2", "q_ltdcl", "q_ltd2", "q_ltd_c2"))
    base = nc.fillna(lcl).fillna(lt - lc.fillna(0) if lc.notna().any() else lt)
    if debt_free:
        base = base.fillna(0.0)
    fll = val("q_fll").reindex(ix).where(lcl.isna() | nc.notna(), 0.0)   # in LongTermDebtAndCapitalLease... schon enthalten
    debt = base + val("q_oll").reindex(ix).fillna(0.0) + fll.fillna(0.0)
    qs, ys = _s(f, "q_shares"), _s(f, "shares")
    sh = pd.concat([qs, ys[~ys.index.isin(qs.index)]]).sort_index()
    sh = sh["val"].astype(float) * pd.Series([split_factor(splits, fd) for fd in sh["filed"]], index=sh.index)
    return {"ni": val("t_ni"), "ocf": val("t_ocf"), "rev": val("t_rev"), "gross": val("t_gross"), "assets": val("q_assets"),
            "ca": val("q_ca"), "cl": val("q_cl"), "ltd": debt.dropna(), "shares": sh}


# ------------------------------------------------------------------ Altman Z-Score
AZ_W = (1.2, 1.4, 3.3, 0.6, 1.0)     # Gewichte X1..X5 (Altman 1968)
AZ_ZONE = (1.81, 2.99)              # Grenzen wie GuruFocus: bis 1,81 Gefahr, ab 2,99 sicher, dazwischen Graubereich


def altman_z(ta, ca, cl, re_, pretax, intexp, rev, liab, mcap) -> dict | None:
    """Altman Z-Score (1968) wie GuruFocus: X1 = (Umlaufvermoegen - kurzfr. Verbindlichkeiten) / Bilanzsumme,
    X2 = Gewinnruecklagen / Bilanzsumme, X3 = EBIT / Bilanzsumme mit EBIT = Gewinn vor Steuern + Zinsaufwand (12 Monate),
    X4 = Boersenwert / Verbindlichkeiten, X5 = Umsatz 12 Monate / Bilanzsumme; Z = 1,2 X1 + 1,4 X2 + 3,3 X3 + 0,6 X4 + X5.
    Fehlt ein Posten (ausser dem Zinsaufwand, dann 0) oder ist X4 bzw. X5 null, gibt es keinen Wert (wie GuruFocus)."""
    if any(v is None or not np.isfinite(v) for v in (ta, ca, cl, re_, pretax, rev, liab, mcap)) or ta <= 0 or liab <= 0 or mcap <= 0 or rev <= 0:
        return None
    i0 = intexp is None or not np.isfinite(intexp)
    ie = 0.0 if i0 else abs(float(intexp))
    x = [(ca - cl) / ta, re_ / ta, (pretax + ie) / ta, mcap / liab, rev / ta]
    z = sum(w * v for w, v in zip(AZ_W, x))
    return {"z": z, "x": x, "in": {"ta": ta, "ca": ca, "cl": cl, "re": re_, "pretax": pretax, "int": ie, "rev": rev,
                                   "liab": liab, "mcap": mcap}, "int0": i0}


def altman(ta: pd.Series, ca: pd.Series, cl: pd.Series, re_: pd.Series, pretax: pd.Series, intexp: pd.Series, rev: pd.Series,
           liab: pd.Series, mcap: pd.Series, intnet: pd.DatetimeIndex | None = None) -> list[dict]:
    """Altman Z-Score je Quartalsende (Bilanz zum Quartalsende, Gewinn/Zinsen/Umsatz der letzten 12 Monate, Boersenwert
    zum Monatsschluss des Quartalsendes). Der heutige Wert wird in main mit dem heutigen Boersenwert neu gerechnet."""
    def g(sr, d, tol=15):
        d2 = _near(sr.index, d, tol) if len(sr) else None
        if d2 is None:
            return None
        v = sr[d2]
        return float(v) if pd.notna(v) and np.isfinite(float(v)) else None
    out = []
    for t in sorted(ta.dropna().index):
        a = (g(ta, t), g(ca, t), g(cl, t), g(re_, t), g(pretax, t), g(intexp, t), g(rev, t), g(liab, t))
        mc = g(mcap, t, 40)
        r = altman_z(*a, mc) if mc else None
        if r is None and altman_z(*a, 1.0):   # Bilanz vollstaendig, nur kein Boersenwert zum Quartalsende
            r = {"z": None, "x": None, "in": dict(zip(("ta", "ca", "cl", "re", "pretax", "int", "rev", "liab"),
                                                     [*a[:5], abs(a[5]) if a[5] is not None else 0.0, *a[6:]])), "int0": a[5] is None}
        if r:
            n = _near(intnet, t) if intnet is not None and len(intnet) else None
            out.append({"d": str(t.date()), **r, "intn": n is not None and not r["int0"]})
    return out


def az_inputs(f: dict, splits: pd.Series, close: pd.Series, ratio: float = 1.0) -> dict:
    """Reihen fuer altman(): Verbindlichkeiten = Liabilities, sonst Passiva - Eigenkapital inkl. Anteil Dritter (sonst
    Eigenkapital der Aktionaere + Minderheitsanteil); Boersenwert je Quartal = Monatsschlusskurs x verwaesserte Aktienzahl
    (split-bereinigt wie im F-Score, Gattungsverhaeltnis ratio)."""
    val = lambda k: _s(f, k)["val"].astype(float)  # noqa: E731
    ta = val("q_assets")
    ix = ta.index
    le, eqt, eqp, mi = (val(k).reindex(ix) for k in ("q_le", "q_eqt", "q_eqp", "q_mi"))
    liab = val("q_liab").reindex(ix).fillna(le - eqt).fillna(le - eqp - mi.fillna(0.0))
    sh = pio_inputs(f, splits)["shares"]
    c = close.dropna()
    mc = {}
    for t in ix:
        s0 = _near(sh.index, t)
        if s0 is not None and len(c) and c.index[0] <= t:
            mc[t] = float(c.asof(t)) * float(sh[s0]) * ratio
    gross, net = val("t_int"), val("t_intn")
    net_only = (-net).clip(lower=0.0)[~net.index.isin(gross.index)]   # Zinssaldo nur, wo kein Zinsaufwand gemeldet ist
    return {"ta": ta, "ca": val("q_ca"), "cl": val("q_cl"), "re_": val("q_re"), "pretax": val("t_pretax"),
            "intexp": pd.concat([gross, net_only]).sort_index(), "rev": val("t_rev_az"), "liab": liab.dropna(),
            "mcap": pd.Series(mc, dtype=float), "intnet": net_only.index}


# ------------------------------------------------------------------ Beneish M-Score
MS_W = {"dsri": 0.92, "gmi": 0.528, "aqi": 0.404, "sgi": 0.892, "depi": 0.115, "sgai": -0.172, "tata": 4.679, "lvgi": -0.327}
MS_C, MS_LIM = -4.84, -1.78   # Konstante; ueber -1,78 = wahrscheinlich Manipulation (Grenze wie GuruFocus)
MS_KEYS = tuple(MS_W)


def beneish_m(t: dict, v: dict) -> dict | None:
    """Beneish M-Score (Beneish 1999, 8 Kennzahlen) wie GuruFocus: t = juengstes Quartal (12 Monate bzw. Bilanz),
    v = gleiches Quartal ein Jahr frueher. Posten je Zeitpunkt: rev, gross, rec, ca, ppe (Sachanlagen + Nutzungsrechte),
    ta, da, sga, debt (langfristige Schulden inkl. Leasing), cl, ni, noi (nicht-operatives Ergebnis), ocf.
    Pflicht: Umsatz, Bilanzsumme, Umlaufvermoegen, kurzfristige Verbindlichkeiten (beide Zeitpunkte) sowie Gewinn und
    operativer Cashflow (t). Fehlt ein anderer Posten, wird die betroffene Kennzahl neutral (1, bei TATA nicht-operatives
    Ergebnis 0) gesetzt und in "neutral" vermerkt."""
    def ok(*xs):
        return all(x is not None and np.isfinite(x) for x in xs)
    need = [t.get(k) for k in ("rev", "ta", "ca", "cl", "ni", "ocf")] + [v.get(k) for k in ("rev", "ta", "ca", "cl")]
    if not ok(*need) or t["rev"] <= 0 or v["rev"] <= 0 or t["ta"] <= 0 or v["ta"] <= 0:
        return None
    x, neu = {}, []
    def ratio(key, f):
        try:
            r = f()
        except (TypeError, ZeroDivisionError):
            r = None
        if r is None or not np.isfinite(r) or r <= 0:
            neu.append(key)
            r = 1.0
        x[key] = r
    ratio("dsri", lambda: (t["rec"] / t["rev"]) / (v["rec"] / v["rev"]) if ok(t.get("rec"), v.get("rec")) and v["rec"] > 0 else None)
    ratio("gmi", lambda: (v["gross"] / v["rev"]) / (t["gross"] / t["rev"]) if ok(t.get("gross"), v.get("gross")) and t["gross"] > 0 else None)
    ppe_t, ppe_v = t.get("ppe"), v.get("ppe")
    ratio("aqi", lambda: (1 - (t["ca"] + ppe_t) / t["ta"]) / (1 - (v["ca"] + ppe_v) / v["ta"]) if ok(ppe_t, ppe_v) else None)
    x["sgi"] = t["rev"] / v["rev"]
    ratio("depi", lambda: (v["da"] / (v["da"] + ppe_v)) / (t["da"] / (t["da"] + ppe_t)) if ok(t.get("da"), v.get("da"), ppe_t, ppe_v) and t["da"] > 0 else None)
    ratio("sgai", lambda: (t["sga"] / t["rev"]) / (v["sga"] / v["rev"]) if ok(t.get("sga"), v.get("sga")) and v["sga"] > 0 else None)
    ratio("lvgi", lambda: ((t["debt"] + t["cl"]) / t["ta"]) / ((v["debt"] + v["cl"]) / v["ta"]) if ok(t.get("debt"), v.get("debt")) else None)
    noi = t.get("noi")
    if not ok(noi):
        neu.append("tata")
        noi = 0.0
    x["tata"] = (t["ni"] - noi - t["ocf"]) / t["ta"]
    m = MS_C + sum(MS_W[k] * x[k] for k in MS_KEYS)
    return {"m": m, "x": x, "neutral": [k for k in MS_KEYS if k in neu]}


def beneish(s: dict) -> list[dict]:
    """Beneish M-Score je Quartalsende (Reihen aus ms_inputs); Bilanzposten bis 15 Tage vom Quartalsende entfernt."""
    def g(k, d):
        sr = s[k]
        d2 = _near(sr.index, d) if len(sr) else None
        if d2 is None:
            return None
        val = sr[d2]
        return float(val) if pd.notna(val) and np.isfinite(float(val)) else None
    rev = s["rev"].dropna()
    out = []
    for t in sorted(rev.index):
        t4 = _near(rev.index, t - pd.DateOffset(years=1))
        if t4 is None:
            continue
        a = {k: g(k, t) for k in s}
        b = {k: g(k, t4) for k in s}
        r = beneish_m(a, b)
        if r:
            ins = {k: [a.get(k), b.get(k)] for k in s}
            out.append({"d": str(t.date()), "d_v": str(t4.date()), **r, "in": ins})
    return out


def ms_inputs(f: dict, splits: pd.Series, debt_free: bool = False) -> dict:
    """Reihen fuer beneish(): Umsatz wie im Altman Z-Score (auch Versorger), nicht-operatives Ergebnis =
    NonoperatingIncomeExpense, sonst Gewinn vor Steuern - operatives Ergebnis; Sachanlagen = Sachanlagen netto + Nutzungsrechte aus operativem Leasing (wie GuruFocus),
    Schulden = langfristige Schulden inkl. Leasing wie im F-Score, Abschreibungen 12 Monate."""
    val = lambda k: _s(f, k)["val"].astype(float)  # noqa: E731
    p = pio_inputs(f, splits, debt_free)
    ppe, rou = val("q_ppe"), val("q_rou")
    ppe_all = (ppe + rou.reindex(ppe.index).fillna(0.0)).dropna()
    noi = val("t_noi")
    alt = (val("t_pretax") - val("t_ebit")).dropna()   # gleiche Definition: Ergebnis vor Steuern ausserhalb des operativen Ergebnisses
    noi = pd.concat([noi, alt[~alt.index.isin(noi.index)]]).sort_index()
    return {"rev": val("t_rev_az"), "gross": p["gross"], "rec": val("q_rec"), "ca": p["ca"], "ppe": ppe_all, "ta": p["assets"],
            "da": val("t_da"), "sga": val("t_sga"), "debt": p["ltd"], "cl": p["cl"], "ni": p["ni"], "noi": noi,
            "ocf": p["ocf"]}


# ------------------------------------------------------------------ Accruals (Sloan 1996) und Dechow F-Score (2011)
DS_W = {"rsst": 0.790, "ch_rec": 2.518, "ch_inv": 1.191, "soft": 1.979, "ch_cs": 0.171, "ch_roa": -0.932, "issue": 1.029}
DS_C, DS_P0 = -7.893, 0.0037   # Modell 1 (Dechow, Ge, Larson, Sloan 2011, Tabelle 7); 0,37 % = Anteil der Firmenjahre
DS_KEYS = tuple(DS_W)          # mit von der SEC geahndeter Bilanzmanipulation in der Stichprobe; F = Wahrscheinlichkeit / 0,0037


def dechow_f(t: dict, v: dict, w: dict) -> dict | None:
    """Dechow F-Score (Modell 1) und Accruals nach Sloan aus 12 Monaten bzw. Bilanz zum Quartalsende t, ein Jahr
    frueher v und zwei Jahre frueher w (nur fuer Bilanzsumme und Forderungen des Vorjahresvergleichs).
    Accruals (Sloan 1996, Kapitalflussrechnungs-Fassung nach Hribar/Collins 2002) = (Gewinn - operativer Cashflow)
    / mittlere Bilanzsumme in %. F-Score: rsst = Veraenderung (Eigenkapital inkl. Dritter - Kasse) / mittlere
    Bilanzsumme (Richardson et al. 2005 ohne getrennte Finanzanlagen, die nicht einheitlich gemeldet werden);
    ch_rec, ch_inv = Veraenderung Forderungen bzw. Vorraete / mittlere Bilanzsumme; soft = (Bilanzsumme - Sachanlagen -
    Kasse) / Bilanzsumme; ch_cs = Wachstum der Bareinnahmen (Umsatz - Zunahme der Forderungen); ch_roa = Veraenderung
    der Gesamtkapitalrendite (Gewinn / mittlere Bilanzsumme); issue = 1, wenn im Jahr Aktien oder Schulden ausgegeben
    wurden. Pflicht: Umsatz, Gewinn, operativer Cashflow, Bilanzsumme, Umlaufvermoegen (fehlt bei Banken und
    Versicherern - fuer die ist das Modell nicht geschaetzt), Eigenkapital, Kasse, Sachanlagen. Fehlen Forderungen
    oder Vorraete, zaehlt ihre Veraenderung 0 und steht in "neutral"."""
    def ok(*xs):
        return all(x is not None and np.isfinite(x) for x in xs)
    if not ok(t.get("rev"), v.get("rev"), t.get("ni"), v.get("ni"), t.get("ocf"), t.get("ta"), v.get("ta"), t.get("ca"),
              t.get("eqt"), v.get("eqt"), t.get("cash"), v.get("cash"), t.get("ppe")) or min(t["ta"], v["ta"]) <= 0:
        return None
    ta_m = (t["ta"] + v["ta"]) / 2
    ta_mv = (v["ta"] + w["ta"]) / 2 if ok(w.get("ta")) and w["ta"] > 0 else v["ta"]
    neu = []
    def delta(k):
        if ok(t.get(k), v.get(k)):
            return (t[k] - v[k]) / ta_m
        neu.append("ch_" + k)
        return 0.0
    x = {"rsst": ((t["eqt"] - v["eqt"]) - (t["cash"] - v["cash"])) / ta_m, "ch_rec": delta("rec"), "ch_inv": delta("inv"),
         "soft": (t["ta"] - t["ppe"] - t["cash"]) / t["ta"]}
    d_rec_t = t["rec"] - v["rec"] if ok(t.get("rec"), v.get("rec")) else 0.0
    d_rec_v = v["rec"] - w["rec"] if ok(v.get("rec"), w.get("rec")) else 0.0
    cs_t, cs_v = t["rev"] - d_rec_t, v["rev"] - d_rec_v
    if cs_v <= 0:
        return None
    x["ch_cs"] = cs_t / cs_v - 1
    x["ch_roa"] = t["ni"] / ta_m - v["ni"] / ta_mv
    x["issue"] = 1.0 if any((t.get(k) or 0) > 0 for k in ("iss_eq", "iss_debt")) else 0.0
    z = DS_C + sum(DS_W[k] * x[k] for k in DS_KEYS)
    prob = 1 / (1 + np.exp(-z))
    return {"f": float(prob / DS_P0), "acc": float((t["ni"] - t["ocf"]) / ta_m * 100), "x": x, "neutral": neu}


def dechow(s: dict) -> list[dict]:
    """Dechow F-Score und Accruals je Quartalsende (Reihen aus ds_inputs)."""
    def g(k, d):
        sr = s[k]
        d2 = _near(sr.index, d) if len(sr) else None
        if d2 is None:
            return None
        val = sr[d2]
        return float(val) if pd.notna(val) and np.isfinite(float(val)) else None
    rev = s["rev"].dropna()
    out = []
    for t in sorted(rev.index):
        t4 = _near(rev.index, t - pd.DateOffset(years=1))
        if t4 is None:
            continue
        t8 = t4 - pd.DateOffset(years=1)
        r = dechow_f({k: g(k, t) for k in s}, {k: g(k, t4) for k in s}, {k: g(k, t8) for k in s})
        if r:
            out.append({"d": str(t.date()), **r})
    return out


def ds_inputs(f: dict, splits: pd.Series, debt_free: bool = False) -> dict:
    """Reihen fuer dechow(): wie ms_inputs, dazu Kasse, Vorraete, Eigenkapital inkl. Anteil Dritter (sonst Eigenkapital
    der Aktionaere + Minderheitsanteil), Sachanlagen ohne Nutzungsrechte, Mittelzufluss aus Aktien- und Schuldenausgabe."""
    val = lambda k: _s(f, k)["val"].astype(float)  # noqa: E731
    m = ms_inputs(f, splits, debt_free)
    eqt = val("q_eqt")
    alt = (val("q_eqp") + val("q_mi").reindex(val("q_eqp").index).fillna(0.0)).dropna()
    eqt = pd.concat([eqt, alt[~alt.index.isin(eqt.index)]]).sort_index()
    return {"rev": m["rev"], "ni": m["ni"], "ocf": m["ocf"], "ta": m["ta"], "ca": m["ca"], "rec": m["rec"],
            "inv": val("q_inv"), "ppe": val("q_ppe"), "cash": val("q_cash"), "eqt": eqt,
            "iss_eq": val("t_iss_eq"), "iss_debt": val("t_iss_debt")}


# ------------------------------------------------------------------ Fairer Wert (KGV x EPS, Graham)
FV_PE_YEARS, FV_PE_MIN = 10, 36      # Ziel-KGV: Median des eigenen KGV der letzten 10 Jahre, mind. 36 Monatswerte
FV_PE_HINT = 60                       # Ziel-KGV ueber 60: Hinweis (frueher Gewinn nahe null, Wert wenig aussagekraeftig)
FV_G_YEARS, FV_G_CAP = 5, (0.0, 15.0)  # Graham-Formel: Gewinnwachstum der letzten 5 Geschaeftsjahre, begrenzt auf 0-15 %


def eps_growth(fy_eps: pd.DataFrame, upto: int) -> float | None:
    """Jaehrliches Wachstum des Gewinns je Aktie (%) ueber die letzten FV_G_YEARS Geschaeftsjahre, die bis zur Zeile
    upto (nach Einreichung sortiert) veroeffentlicht waren; Start- und Endwert muessen positiv sein und rund 5 Jahre
    auseinanderliegen. Begrenzt auf FV_G_CAP (Graham: vorsichtige Wachstumsannahme)."""
    if upto < FV_G_YEARS:
        return None
    rows = fy_eps.iloc[:upto + 1].sort_index()
    if len(rows) <= FV_G_YEARS:
        return None
    e1, e0 = rows["eps"].iloc[-1], rows["eps"].iloc[-1 - FV_G_YEARS]
    yrs = (rows.index[-1] - rows.index[-1 - FV_G_YEARS]).days / 365.25
    if not (e1 > 0 and e0 > 0) or not (FV_G_YEARS - 0.5 <= yrs <= FV_G_YEARS + 0.5):
        return None
    g = ((e1 / e0) ** (1 / yrs) - 1) * 100
    return float(min(max(g, FV_G_CAP[0]), FV_G_CAP[1]))


def fair_value(base: pd.DataFrame, close: pd.Series, fy_eps: pd.DataFrame, aaa: pd.Series | None) -> dict:
    """Fairer Wert je Monat, nur mit damals veroeffentlichten Zahlen (Bewertungsbasis ab Einreichung):
    kgv = Gewinn je Aktie (12 Monate) x Median des eigenen positiven KGV der letzten 10 Jahre bis zu diesem Monat
          (mind. FV_PE_MIN Monate; ohne Obergrenze, ueber FV_PE_HINT nur Hinweis),
    gf  = Graham-Formel EPS x (8,5 + 2g) x 4,4 / Y (g = Gewinnwachstum 5 Jahre, Y = Rendite AAA-Firmenanleihen),
    gz  = Graham-Zahl Wurzel(22,5 x EPS x Buchwert je Aktie).
    Gewinn und Buchwert je Aktie = Gewinn bzw. Eigenkapital / Aktien (heutige Split-Basis, wie die Kurse).
    Rueckgabe: Monatsreihen px, kgv, gf, gz ({Monat: Wert}) und 'info' mit den Bestandteilen des letzten Monats."""
    c = close.dropna()
    out = {k: {} for k in ("px", "kgv", "gf", "gz")}
    info = {}
    now = {"g_now": eps_growth(fy_eps, len(fy_eps) - 1) if not fy_eps.empty else None,
           "y_now": float(aaa.dropna().iloc[-1]) if aaa is not None and len(aaa.dropna()) else None}
    if not len(c) or base.empty:
        out["px"] = {m: float(x) for m, x in c.items()}
        return {**out, "info": now}
    mi = c.index
    pos = base["filed"].searchsorted(mi + pd.offsets.MonthEnd(0), side="right") - 1
    fpos = fy_eps["filed"].searchsorted(mi + pd.offsets.MonthEnd(0), side="right") - 1 if not fy_eps.empty else [-1] * len(mi)
    pe_hist: list[tuple[pd.Timestamp, float]] = []
    for m, q, qf in zip(mi, pos, fpos):
        px = float(c.loc[m])
        out["px"][m] = px
        if q < 0:
            continue
        r = base.iloc[q]
        if not (pd.notna(r["ni"]) and pd.notna(r["shares"]) and r["shares"] > 0):
            continue
        eps = float(r["ni"] / r["shares"])
        bv = float(r["eq"] / r["shares"]) if pd.notna(r["eq"]) else float("nan")
        if eps > 0:
            pe_hist.append((m, px / eps))
        start = m - pd.DateOffset(years=FV_PE_YEARS)
        win = [x for d, x in pe_hist if d > start]
        zk = float(np.median(win)) if len(win) >= FV_PE_MIN else None
        g = eps_growth(fy_eps, qf) if qf >= 0 else None
        y = float(aaa.asof(m)) if aaa is not None and len(aaa) and m >= aaa.index[0] else None
        if eps > 0 and zk:
            out["kgv"][m] = eps * zk
        if eps > 0 and g is not None and y and y > 0:
            out["gf"][m] = eps * (8.5 + 2 * g) * 4.4 / y
        if eps > 0 and bv > 0:
            out["gz"][m] = float(np.sqrt(22.5 * eps * bv))
        info = {"eps": eps, "bv": bv if np.isfinite(bv) else None, "zk": zk, "n_pe": len(win), "g": g, "y": y,
                "stand": str(base.index[q].date()), "monat": str(m.date())[:7]}
    return {**out, "info": {**info, **now}}


def fair_now(fv: dict, px: float | None, fe: float | None, now: dict | None = None) -> tuple[dict, dict]:
    """Heutiger fairer Wert je Methode mit Rechenweg. Gewinn und Buchwert je Aktie wie die heutigen Kennzahlen des
    Cockpits: Kurs / KGV bzw. Kurs / KBV (now = nur Kennzahlen mit Status ok; geprueft Aktienzahl vom Deckblatt);
    ohne sie die Werte des letzten Monats der Bewertungsbasis, aber nur wenn diese fuer den letzten Kursmonat
    vollstaendig ist (sonst info['alt']). Ziel-KGV (Median der eigenen Historie) nur aus einer aktuellen Historie.
    kgv = Analystenschaetzung naechstes Geschaeftsjahr (Yahoo) x Ziel-KGV, ohne Schaetzung Gewinn 12 Monate x Ziel-KGV;
    kgv12 = Gewinn 12 Monate x Ziel-KGV; gf = Graham-Formel; gz = Graham-Zahl. Abstand = Kurs / fairer Wert - 1."""
    i, val, how = dict(fv.get("info") or {}), {}, {}
    now = now or {}
    last_px = max(fv["px"]) if fv.get("px") else None
    cur = bool(i.get("monat")) and last_px is not None and str(last_px.date())[:7] == i.get("monat")
    if i.get("monat") and not cur:
        i["alt"] = True
    eps_n = px / now["pe"] if px and now.get("pe") else None
    bv_n = px / now["pb"] if px and now.get("pb") else None
    eps = eps_n if eps_n else (i.get("eps") if cur else None)
    bv = bv_n if bv_n else (i.get("bv") if cur else None)
    zk = i.get("zk") if cur else None
    g, y = i.get("g_now"), i.get("y_now")
    i.update({"eps": eps, "bv": bv, "zk": zk, "g": g, "y": y, "quelle": "heutige Kennzahlen" if eps_n else "Bewertungsbasis"})
    if eps_n and now.get("d"):
        i["stand"] = now["d"]
    if eps is None:
        return val, i
    n_pe = i.get("n_pe")
    if zk:
        if fe and fe > 0:
            val["kgv"] = fe * zk
            how["kgv"] = f"erwarteter Gewinn je Aktie {fe:.2f} $ (nächstes Geschäftsjahr, Analysten) × Median-KGV {zk:.1f} ({n_pe} Monate)"
        elif eps > 0:
            val["kgv"] = eps * zk
            how["kgv"] = f"keine Analystenschätzung: Gewinn je Aktie 12 Monate {eps:.2f} $ × Median-KGV {zk:.1f} ({n_pe} Monate)"
        if eps > 0:
            val["kgv12"] = eps * zk
            how["kgv12"] = f"Gewinn je Aktie 12 Monate {eps:.2f} $ × Median-KGV {zk:.1f} ({n_pe} Monate)"
    if eps > 0 and g is not None and y and y > 0:
        val["gf"] = eps * (8.5 + 2 * g) * 4.4 / y
        how["gf"] = f"Gewinn je Aktie 12 Monate {eps:.2f} $ × (8,5 + 2 × {g:.1f}) × 4,4 / AAA-Rendite {y:.2f} %"
    if eps > 0 and bv and bv > 0:
        val["gz"] = float(np.sqrt(22.5 * eps * bv))
        how["gz"] = f"√(22,5 × Gewinn je Aktie {eps:.2f} $ × Buchwert je Aktie {bv:.2f} $)"
    if zk and zk > FV_PE_HINT:
        for k in ("kgv", "kgv12"):
            if k in how:
                how[k] += f" · Achtung: Ziel-KGV über {FV_PE_HINT} – die Firma hatte früher oft einen Gewinn nahe null, der Wert ist wenig aussagekräftig"
    out = {}
    for k, v in val.items():
        if v and np.isfinite(v) and v > 0:
            out[k] = {"v": v, "abst": (px / v - 1) * 100 if px else None, "how": how.get(k, ""), "stand": i.get("stand")}
    return out, i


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


FWD_SRC: dict[str, str] = {}   # Quelle der Analystenschaetzung je Firma (Anzeige)
FWD_CCY: dict[str, str | None] = {}   # Waehrung der Analystenschaetzung (Yahoo 'financialCurrency')


def fwd_in_usd(fe: float | None, ccy: str | None, foreign: bool, today: str) -> float | None:
    """Analystenschaetzung in Dollar je gehandelter Aktie. Yahoo liefert sie in der Berichtswaehrung der Firma
    (z. B. Yuan bei PDD). Umrechnung mit dem letzten FRED-Kurs der letzten 14 Tage; ohne Kurs oder bei unbekannter
    Waehrung einer auslaendischen Firma: kein Wert (nie geschaetzt)."""
    if fe is None:
        return None
    if ccy in (None, ""):
        return None if foreign else fe
    if ccy == "USD":
        return fe
    rate = usd_per(ccy)
    if rate is None or rate.empty:
        return None
    e = pd.Timestamp(today)
    w = rate[(rate.index <= e) & (rate.index >= e - pd.Timedelta(days=14))]
    return float(fe * w.iloc[-1]) if len(w) else None


def _fwd_pick(est_1y, fwd) -> tuple[float | None, str | None]:
    """Erwarteter Gewinn je Aktie fuer das naechste Geschaeftsjahr. Vorrang hat Yahoos Schaetzungstabelle
    (earnings_estimate, Zeile '+1y', Durchschnitt der Analysten) - dieselbe Reihe wie der Verlauf (eps_trend '+1y').
    Yahoos Feld 'forwardEps' stimmt bei ~88 % der Firmen genau damit ueberein, ist aber teils veraltet (z. B. TPL nach
    dem Split 3:1 vom 23.12.2025: 73,12 $ statt 10,71 $); es dient nur als Ersatz, wenn die Tabelle fehlt."""
    for v, src in ((est_1y, "Schätzungstabelle +1y"), (fwd, "forwardEps")):
        try:
            if v is not None and np.isfinite(float(v)):
                return float(v), src
        except (TypeError, ValueError):
            pass
    return None, None


def forward_eps(tickers: list[str]) -> dict[str, float]:
    """Erwarteter Gewinn je Aktie fuer das naechste Geschaeftsjahr (Durchschnitt der Analystenschaetzungen, Yahoo,
    siehe _fwd_pick). Fehlende Werte werden ausgelassen."""
    from concurrent.futures import ThreadPoolExecutor

    import yfinance as yf

    def one(t):
        for _ in range(2):
            try:
                tk = yf.Ticker(yahoo_sym(t))
                info = tk.info
                sh = info.get("sharesOutstanding")
                SHARES_YAHOO[t] = float(sh) if sh else None   # nur Pruefausloeser (Plan 4.3), nie als Wert
                try:
                    est = tk.earnings_estimate
                    e1 = est.loc["+1y", "avg"] if est is not None and "+1y" in est.index else None
                except Exception:
                    e1 = None
                v, src = _fwd_pick(e1, info.get("forwardEps"))
                FWD_CCY[t] = info.get("financialCurrency")
                if src:
                    FWD_SRC[t] = src
                return t, v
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


COVER_AB = "2017-10-01"   # Deckblaetter ab diesem Meldedatum (alle_us.py: nur die letzten 3 Jahre, Abrufzeit)


def cover_history(f: dict, ctx: dict) -> list[tuple[pd.Timestamp, float]]:
    """Ausstehende Aktien der gehandelten Gattung ueber die Zeit: (Deckblatt-Stichtag, Stueck). Eine Gattung und aktuelle
    dei-Werte: dei-Werte der SEC-Daten. Sonst (mehrere Gattungen auf dem Deckblatt oder dei-Werte > 200 Tage vor dem
    juengsten Deckblatt): Deckblaetter der Quartals-/Jahresberichte ab 10/2017 (gehandeltes Symbol bzw. einzige
    wirtschaftlich relevante Gattung)."""
    d = _s(f, "dei_shares")
    cd = ctx.get("cover_date")
    fresh = not d.empty and (not cd or d.index.max() >= pd.Timestamp(cd) - pd.Timedelta(days=200))
    if not ctx.get("multi") and ctx.get("cover_raw_n", 1) <= 1 and fresh:
        return [(e, float(v)) for e, v in d["val0"].items() if pd.notna(v) and v > 0]
    # mehrere Gattungen auf dem Deckblatt (auch Stimmrechts-Kleinstbestaende) oder dei-Werte veraltet: SEC meldet die
    # Zahl dann nur je Gattung -> Deckblaetter der einzelnen Berichte
    import berichte
    out = []
    for rep in berichte.all_reports(ctx["cik"]):
        if rep["filed"] < COVER_AB:
            continue
        cv = berichte.filing_tables(rep.get("cik", ctx["cik"]), rep["acc"]).get("cover") or {}
        x = traded_class(cv, ctx["ticker"])
        if x and cv.get("date"):
            out.append((pd.Timestamp(cv["date"]), x))
    return sorted(set(out))


def short_series(rows: list[dict], hist: list[tuple[pd.Timestamp, float]], splits: pd.Series,
                 base: pd.DataFrame | None = None) -> tuple[dict, dict, dict] | None:
    """Leerverkaufsquote (% der ausstehenden Aktien der gehandelten Gattung) und Tage zum Eindecken je FINRA-Stichtag
    (Plan Phase 5 mit 4.3). Nenner: juengste Deckblatt-Zahl mit Stichtag <= FINRA-Stichtag, hoechstens 135 Tage alt;
    liegt zwischen ihr und der naechsten Deckblatt-Zahl eine Veraenderung > 10 % (Kapitalmassnahme mit unbekanntem
    Datum), bekommt der Punkt keinen Wert. Zaehler und Nenner auf heutiger Split-Basis. Ohne Deckblatt-Daten: Quartals-
    Aktienzahl des Quartals mit dem Stichtag (Status 'Näherung')."""
    if not rows:
        return None
    hist = sorted(hist)
    d_, q_, t_, src = [], [], [], set()
    for r in rows:
        dt = pd.Timestamp(r["d"])
        qty = r["q"] * split_factor(splits, dt - pd.Timedelta(days=1))
        base_sh = None
        if hist:
            prev = [h for h in hist if h[0] <= dt]
            nxt = [h for h in hist if h[0] > dt]
            if not prev or (dt - prev[-1][0]).days > 135:
                continue
            p_adj = prev[-1][1] * split_factor(splits, prev[-1][0])
            if nxt and abs(nxt[0][1] * split_factor(splits, nxt[0][0]) / p_adj - 1) > 0.10:
                continue
            base_sh = p_adj
            src.add("Deckblatt")
        elif base is not None and not base.empty:
            qb = base[(base.index >= dt) & (base.index <= dt + pd.Timedelta(days=95)) & base["shares"].notna()]
            if qb.empty:
                continue
            base_sh = float(qb["shares"].iloc[0])
            src.add("Quartalsdurchschnitt")
        if not base_sh or base_sh <= 0:
            continue
        d_.append(r["d"])
        q_.append(qty / base_sh * 100)
        t_.append(r["dtc"])
    if not d_:
        return None
    dd = [x for x, y in zip(d_, t_) if y is not None]
    meta = {"st": "ok" if src == {"Deckblatt"} else "Näherung", "d": d_[-1],
            "g": "Nenner: ausstehende Aktien der gehandelten Gattung laut Deckblatt" if src == {"Deckblatt"}
            else "Nenner: Quartalsdurchschnitt der Aktien (kein Deckblatt-Wert)"}
    return {"d": d_, "v": q_}, {"d": dd, "v": [y for y in t_ if y is not None]}, meta


def traded_class(cover: dict, ticker: str) -> float | None:
    """Ausstehende Aktien der gehandelten Gattung laut Deckblatt (Symbol wie Ticker, '.'/'-' gleich); bei nur einer
    wirtschaftlich relevanten Gattung deren Zahl."""
    cls = economic_classes(cover)
    norm = lambda x: (x or "").upper().replace("-", ".").replace("/", ".")  # noqa: E731
    hit = [c["shares"] for c in cls if norm(c["symbol"]) == norm(ticker)]
    if hit:
        return hit[0]
    return cls[0]["shares"] if len(cls) == 1 else None


def economic_classes(cover: dict) -> list[dict]:
    """Stammaktien-Gattungen des Deckblatts ohne reine Stimmrechts-Kleinstbestaende: eine NICHT gehandelte Gattung mit
    < 0,1 % der Stueckzahl der groessten Gattung (z. B. 1 oder 100 Stimmrechtsaktien) zaehlt nicht. Gehandelte
    Gattungen zaehlen immer (z. B. BRK.A mit 0,03 % der Stueckzahl, aber 1.500-fachem Gewinnanteil)."""
    cls = [c for c in (cover or {}).get("classes", []) if c.get("shares")]
    if not cls:
        return []
    mx = max(c["shares"] for c in cls)
    return [c for c in cls if c.get("symbol") or c["shares"] >= 1e-3 * mx]


def class_key(label: str | None) -> str | None:
    """Gattungs-Schluessel aus einer Bezeichnung: 'Class B-1 common stock' -> 'b-1', 'Equivalent Class B [Member]' -> 'b',
    'Common Stock' (ohne Klasse) -> 'common'. Damit werden Deckblatt-Gattungen und GuV-Bloecke einander zugeordnet."""
    if not label:
        return None
    x = label.lower().replace("\xa0", " ")
    m = re.search(r"\bclass\s+([a-z])(?:\s*-\s*(\d))?\b", x)
    if m:
        return m.group(1) + ("-" + m.group(2) if m.group(2) else "")
    return "common" if "common" in x else None


def report_class_eps(cik: int, cover: dict, ticker: str) -> tuple[dict, dict | None, str]:
    """Gewinn je Aktie der gehandelten Gattung je Geschaeftsjahr aus den GuV-Tabellen der Jahresberichte (fuer Firmen,
    die EPS nur je Gattung melden - dann fehlt es in den SEC-Daten ohne Gattungsangabe) und die Gewinnanteile je
    Gattung des juengsten Jahresberichts relativ zur gehandelten Gattung (EPS Gattung / EPS gehandelt, Zweiklassen-
    Methode). Rueckgabe: ({Geschaeftsjahresende: (EPS, Einreichung)}, {Gattungs-Schluessel: Anteil} | None, Hinweis)."""
    import berichte
    cls = economic_classes(cover)
    norm = lambda x: (x or "").upper().replace("-", ".").replace("/", ".")  # noqa: E731
    tr = next((c for c in cls if norm(c.get("symbol")) == norm(ticker)), None)
    tk = class_key((tr or {}).get("member")) or class_key((tr or {}).get("title"))
    if not tk:
        return {}, None, "gehandelte Gattung im Deckblatt nicht eindeutig"
    eps, weights = {}, None
    for rep in berichte.annual_reports(cik):
        try:
            st = berichte.statements(rep.get("cik", cik), rep["acc"])
        except Exception:
            continue
        ce = berichte.class_eps(st.get("is") or {}, rep["end"])
        blocks = {class_key(k): v for k, v in ce["blocks"].items() if class_key(k)}
        e_tr = blocks.get(tk)
        if e_tr is None and not blocks:
            e_tr = ce["plain"]
        if e_tr is None:
            continue
        eps[pd.Timestamp(rep["end"])] = (e_tr, pd.Timestamp(rep["filed"]))
        if blocks and e_tr and abs(e_tr) >= 0.5:
            weights = {k: v / e_tr for k, v in blocks.items()}
        elif not blocks:
            weights = None
    return eps, weights, ""


MULTI_FFILL_TAGE = 400   # mehrere Gattungen, EPS nur jaehrlich: Aktienzahl hoechstens so lange fortschreiben
FPE_HIST = ds.CACHE / "forward_pe.json"
SHARES_YAHOO: dict = {}   # aktuelle Aktienzahl laut Yahoo je Ticker (nur Pruefausloeser)


def backfill_fpe(tickers: list[str], hist: dict, today: str) -> int:
    """Verlauf des erwarteten KGV fuer die letzten 90 Tage nachtragen, wo er fehlt: Yahoo speichert die
    Analystenschaetzung fuer das naechste Geschaeftsjahr ('+1y') von heute und vor 7, 30, 60 und 90 Tagen; geteilt durch
    den Schlusskurs des jeweiligen Tages (split-bereinigt). Nur echte, damals gueltige Schaetzungen - nichts geschaetzt."""
    from concurrent.futures import ThreadPoolExecutor

    import yfinance as yf
    need = [t for t in tickers if len(hist.get(t, {})) < 3]
    if not need:
        return 0

    def trend(t):
        try:
            tr = yf.Ticker(yahoo_sym(t)).eps_trend
            return t, tr.loc["+1y"] if tr is not None and "+1y" in tr.index else None
        except Exception:
            return t, None
    with ThreadPoolExecutor(4) as ex:
        tr = dict(ex.map(trend, need))
    px = yf.download([yahoo_sym(t) for t in need], period="6mo", interval="1d", auto_adjust=False,
                     progress=False, threads=True, group_by="column")["Close"]
    if isinstance(px, pd.Series):
        px = px.to_frame(yahoo_sym(need[0]))
    px.index = pd.DatetimeIndex(px.index).tz_localize(None) if px.index.tz else pd.DatetimeIndex(px.index)
    n = 0
    for t in need:
        row, col = tr.get(t), yahoo_sym(t)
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


def markt_gewinn() -> bool:
    """Gewinn je Anteil des S&P 500 (12 Monate, Spalte "E" in Robert Shillers ie_data.xls, monatlich ab 1990) fuer die
    Investoren-Checkliste im Cockpit (Buffett: Gewinnwachstum ueber dem Marktdurchschnitt). Liest nur die Datei, die
    makro_daten.py ohnehin laedt (cache/shiller_ie_data.xls); fehlt sie, bleibt die alte Ausgabe stehen."""
    path = ds.CACHE / "shiller_ie_data.xls"
    if not path.exists():
        print("  ! S&P-500-Gewinn: shiller_ie_data.xls fehlt – markt_gewinn.json nicht erneuert")
        return False
    d = pd.read_excel(path, sheet_name="Data", header=None)
    hdr = next(i for i in range(20) if str(d.iloc[i, 0]).strip() == "Date")
    col = next(j for j in range(d.shape[1]) if str(d.iloc[hdr, j]).strip() == "E")
    rows = d.iloc[hdr + 1:, [0, col]]
    rows = rows[pd.to_numeric(rows.iloc[:, 0], errors="coerce").notna() & pd.to_numeric(rows.iloc[:, 1], errors="coerce").notna()]
    s = {}
    for x, e in zip(rows.iloc[:, 0], rows.iloc[:, 1]):
        y, mo = int(float(x)), int(round(float(x) % 1 * 100)) or 10   # 1871.1 = Oktober (wie shiller_cape)
        if y >= 1990 and float(e) > 0:
            s[f"{y}-{mo:02d}"] = round(float(e), 4)
    if len(s) < 120:
        print(f"  ! S&P-500-Gewinn: nur {len(s)} Monate – markt_gewinn.json nicht erneuert")
        return False
    ms = sorted(s)
    m0, out, cur = ms[0], [], pd.Period(ms[0], "M")
    while str(cur) <= ms[-1]:
        out.append(s.get(str(cur)))
        cur += 1
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "markt_gewinn.json").write_text(ds.to_json({
        "m0": m0, "v": out, "stand": ms[-1],
        "quelle": "Robert J. Shiller, Yale (shillerdata.com, ie_data.xls, Spalte E: Gewinn je Anteil des S&P 500, 12 Monate)"}),
        encoding="utf-8")
    return True


def firma_rechnen(r, G: dict) -> tuple[dict, dict, tuple[str, str] | None]:
    """Eine Firma (Zeile des Universums) rechnen: Datensatz fuer die Firmendatei, Eintrag fuer den Index und ggf.
    (Art, Meldung) bei fehlenden Daten. G: close, splits, last, last_d, cpi, aaa, fwd, hist, today, KINDS und optional
    gruppe (Ticker -> Dateigruppe; ohne: erster Buchstabe). Von main() und alle_us.py genutzt."""
    import berichte
    close, splits, last, last_d, cpi, aaa = G["close"], G["splits"], G["last"], G["last_d"], G["cpi"], G["aaa"]
    fwd, hist, today, KINDS = G["fwd"], G["hist"], G["today"], G["KINDS"]
    try:
        if r.form not in ("10-K", "20-F", "40-F", "YAHOO"):   # noch kein Jahresbericht bei der SEC
            raise _NoUSReport(r.form)
        f = fundamentals(r.cik, refresh=False)  # Zwischenspeicher bis 6 Tage, danach neu (s. fundamentals)
        if f is None:
            raise ValueError("keine SEC-Daten")
        cs = close[r.ticker] if r.ticker in close else pd.Series(dtype=float)
        sps = splits[r.ticker].fillna(0) if r.ticker in splits else pd.Series(dtype=float)
        sps = sps[sps > 0]
        # Juengster Bericht: Bilanzzeilen (Schulden, Finanzierungssparte) und Deckblatt (Aktien je Gattung)
        reps = [] if r.form == "YAHOO" else berichte.all_reports(r.cik)
        ysh = ydate = None
        if r.form == "YAHOO":   # Aktien im Umlauf am juengsten Bilanzstichtag (Yahoo, aus dem Bericht)
            dsh = _s(f, "dei_shares")
            if not dsh.empty:
                ysh, ydate = float(dsh["val"].iloc[-1]), str(dsh.index[-1].date())
        lastrep = reps[-1] if reps else None
        tb = berichte.filing_tables(lastrep.get("cik", r.cik), lastrep["acc"]) if lastrep else {}
        bsi = berichte.bs_items(tb.get("bs", {}))
        cover = tb.get("cover") or {}
        cls = economic_classes(cover)
        rdef = CLASS_RATIO.get(r.ticker)
        multi = len(cls) >= 2
        arm = bool(bsi.get("dup")) and any(FIN_ARM.search(g) for g in bsi.get("groups", []))
        debt_free = all(_s(f, "b_" + t).empty for t in BAL_TAGS) and bool(bsi.get("date")) and bsi.get("sum") is None \
            and not bsi.get("debt_hint")
        cands, ratio, eps_src = {}, (rdef["ratio"] if rdef else 1.0), "SEC"
        if multi:
            tc = traded_class(cover, r.ticker)
            cands = {"gehandelte Gattung": tc, "alle Gattungen 1:1": float(sum(c["shares"] for c in cls))}
            if rdef:
                oth = next((c["shares"] for c in cls if (c["symbol"] or "").upper() == rdef["eps_per"]), None)
                if oth is not None and tc:
                    cands["Verhältnis laut Quelle"] = oth * rdef["ratio"] + tc
            ceps, wts, _ = report_class_eps(r.cik, cover, r.ticker)
            keys = [class_key(c.get("member")) or class_key(c.get("title")) for c in cls]
            if wts and all(k in wts for k in keys):
                cands["Gewinnanteil je Gattung"] = float(sum(c["shares"] * wts[k] for c, k in zip(cls, keys)))
            if _s(f, "eps").empty and _s(f, "t_eps").empty and ceps:
                # EPS nur je Gattung gemeldet (fehlt in den SEC-Daten ohne Gattung): EPS der gehandelten Gattung
                # laut GuV des Jahresberichts, je gehandelter Aktie (kein Umrechnungsverhaeltnis mehr noetig)
                ks = sorted(ceps)
                f["eps"] = {"end": [str(k.date()) for k in ks], "val": [ceps[k][0] for k in ks],
                            "filed": [str(ceps[k][1].date()) for k in ks], "val0": [ceps[k][0] for k in ks],
                            "filed0": [str(ceps[k][1].date()) for k in ks]}
                ratio, eps_src = 1.0, "Jahresbericht (GuV, je Gattung)"
        ctx = dict(ticker=r.ticker, cik=r.cik, splits=sps, bs=bsi, multi=multi, ratio=ratio, eps_src=eps_src,
                   cover_raw_n=len((cover or {}).get("classes", [])),
                   finance_arm=arm, arm_groups=bsi.get("groups", []), debt_free=debt_free, class_cands=cands,
                   cover_date=cover.get("date") or ydate, cover_shares=ysh if r.form == "YAHOO" else (None if multi else traded_class(cover, r.ticker)),
                   yahoo_shares=SHARES_YAHOO.get(r.ticker), aaa=aaa)
        m = compute(f, cs, sps, cpi=cpi, ctx=ctx)
        if not m:
            raise ValueError("keine Jahreszahlen")
        base, eps10, fy = m.pop("_base"), m.pop("_eps_now"), m.pop("_fy")
        fv = m.pop("_fv", None)
        fs = m.pop("_fs", None)
        if fs and pd.Timestamp(fs["d"]) < pd.Timestamp(today) - pd.Timedelta(days=FS_MAX_AGE):
            fs = None   # juengstes rechenbares Quartal zu alt: kein heutiger F-Score (Verlauf bleibt im Diagramm)
        az = m.pop("_az", None)
        if az and pd.Timestamp(az["d"]) < pd.Timestamp(today) - pd.Timedelta(days=FS_MAX_AGE):
            az = None   # juengstes Quartal zu alt: kein heutiger Z-Score (Verlauf bleibt im Diagramm)
        ms = m.pop("_ms", None)
        if ms and pd.Timestamp(ms["d"]) < pd.Timestamp(today) - pd.Timedelta(days=FS_MAX_AGE):
            ms = None   # juengstes Quartal zu alt: kein heutiger M-Score (Verlauf bleibt im Diagramm)
        px = float(last.get(r.ticker)) if pd.notna(last.get(r.ticker)) else None
        now, meta, mcap = now_values(base, ctx, px, pd.Timestamp(today))
        if az:   # heute: Bilanz des juengsten Quartals, Boersenwert von heute (wie GuruFocus)
            ai = az["in"]
            azt = altman_z(ai["ta"], ai["ca"], ai["cl"], ai["re"], ai["pretax"], None if az["int0"] else ai["int"], ai["rev"],
                           ai["liab"], mcap) if mcap else None
            az = {"d": az["d"], "mcd": today if azt else az["d"], "intn": az.get("intn", False), **(azt or az)}
            az["fin"] = r.sector == "Financials"
            az["intn"] = bool(az.get("intn")) and not az["int0"]
            if az["z"] is None:
                az = None   # weder heutiger Boersenwert noch Boersenwert zum Quartalsende
        if px and cpi is not None and eps10 is not None and len(eps10) == 10 and eps10.index[-1] == pd.Timestamp(fy):
            c_now = float(cpi.iloc[-1])
            avg = float(np.mean([e_ * c_now / cpi.asof(d_.to_period("M").to_timestamp()) for d_, e_ in eps10.items()]))
            if avg > 0:
                now["cape"] = px / avg
                meta["cape"] = {"st": "ok", "d": fy, "g": "10 Geschäftsjahre bis " + fy}
        fe = fwd.get(r.ticker)
        if FWD_SRC.get(r.ticker) == "forwardEps" and FWD_CCY.get(r.ticker) not in (None, "USD"):
            fe = None   # Yahoo-Feld forwardEps: Waehrung bei Auslandsfirmen uneinheitlich -> kein Wert
        fe = fwd_in_usd(fe, FWD_CCY.get(r.ticker), r.form in ("20-F", "40-F", "YAHOO"), today)
        if px and fe and fe > 0:   # Yahoo-Schaetzung gilt je gehandelter Aktie
            now["fpe"] = px / fe
            meta["fpe"] = {"st": "ok", "d": today, "g": "Analystenschätzung (Yahoo) für das nächste Geschäftsjahr" +
                           (" (Ersatz: Feld forwardEps, Schätzungstabelle fehlt)" if FWD_SRC.get(r.ticker) == "forwardEps" else "")}
            hist.setdefault(r.ticker, {})[today] = round(now["fpe"], 3)
        if r.ticker in hist:   # aufgezeichneter Verlauf des erwarteten KGV
            h = sorted(hist[r.ticker].items())
            m["fpe"] = {"d": [d for d, _ in h], "v": [x for _, x in h]}
        # Leerverkaeufe (FINRA): Nenner = ausstehende Aktien der gehandelten Gattung zum passenden Stichtag
        try:
            sr = None if r.form == "YAHOO" else short_series(finra_short(r.ticker), cover_history(f, ctx), sps, base)
            if sr:
                m["short"], m["dtc"], smeta = sr
                now["short"] = sr[0]["v"][-1]
                meta["short"] = smeta
                if sr[1]["v"]:
                    now["dtc"] = sr[1]["v"][-1]
                    meta["dtc"] = {"st": "ok", "d": sr[1]["d"][-1], "g": "FINRA"}
        except Exception as e:
            print(f"  ! Leerverkäufe {r.ticker}: {type(e).__name__}", flush=True)
        fvn, fvi, fvm = {}, {}, {}
        if fv:
            now_ok = {k: now[k] for k in ("pe", "pb") if now.get(k) is not None and (k not in meta or meta[k].get("st") == "ok")}
            now_ok["d"] = (meta.get("pe") or {}).get("d") or (str(base.index.max().date()) if not base.empty else None)
            fvn, fvi = fair_now(fv, px, fe, now_ok)
            for x in fvn.values():   # Abstand aus den gespeicherten (gerundeten) Werten: Tabelle, Karten und Nachrechnen stimmen ueberein
                x["abst"] = round((_sig(px, 6) / _sig(x["v"]) - 1) * 100, 1) if px else None
            fvm = pack({k: {"d": [str(d.date())[:7] for d in fv[k]], "v": list(fv[k].values())}
                        for k in ("px", "kgv", "gf", "gz") if fv[k]}, {k: "monat" for k in ("px", "kgv", "gf", "gz")})
        hint = None
        if multi:
            hint = ("mehrere Aktiengattungen (" + ", ".join((c["symbol"] or "nicht gehandelt") + f" {c['shares'] / 1e6:,.1f} Mio." for c in cls) +
                    f", Stand {cover.get('date')}): Bewertung je gehandelter Aktie über Gewinn der Muttergesellschaft ÷ EPS")
            if rdef:
                hint += "; " + rdef["quelle"]
        if arm:
            hint = ((hint + "; ") if hint else "") + "Konzern mit Finanzierungssparte (" + ", ".join(bsi.get("groups", [])) + ")"
        sig_meta = {k: {kk: ({t: _sig(x) for t, x in vv.items()} if isinstance(vv, dict) else vv) for kk, vv in mv.items()}
                    for k, mv in meta.items()}
        rec = {"t": r.ticker, "n": r.name, "s": r.sector, "i": r.industry, "px": _sig(px, 6) if px else None,
               "pxd": str(last_d.get(r.ticker).date()) if pd.notna(last_d.get(r.ticker)) else None,
               "mcap": _sig(mcap / 1e9) if mcap else None, "fy": fy, "now": {k: _sig(v) for k, v in now.items()},
               "meta": sig_meta, "hint": hint, "ttm": str(base.index.max().date()) if not base.empty else None,
               "m": pack(m, KINDS),
               "fv": fvm, "fvn": {k: {"v": _sig(x["v"]), "abst": x["abst"], "how": x["how"], "stand": x["stand"]}
                                  for k, x in fvn.items()},
               "fvi": {k: (_sig(x) if isinstance(x, float) else x) for k, x in fvi.items()},
               "fs": {**fs, "x": {k: (_sig(v, 9) if isinstance(v, float) else v) for k, v in fs["x"].items()}} if fs else None,
               "az": {"d": az["d"], "mcd": az["mcd"], "z": _sig(az["z"], 9), "x": [_sig(v, 9) for v in az["x"]],
                      "in": {k: _sig(v, 9) for k, v in az["in"].items()}, "int0": az["int0"], "intn": az["intn"], "fin": az["fin"]} if az else None,
               "ms": {"d": ms["d"], "d_v": ms["d_v"], "m": _sig(ms["m"], 9), "x": {k: _sig(v, 9) for k, v in ms["x"].items()},
                      "neutral": ms["neutral"], "fin": r.sector == "Financials",
                      "in": {k: [None if v is None else _sig(v, 9) for v in vv] for k, vv in ms["in"].items()}} if ms else None}
        ch = G["gruppe"](r.ticker) if G.get("gruppe") else r.ticker[0].upper()
        rec["x"] = r.idx
        if r.form in ("20-F", "40-F"):
            rec["note"] = (f"Ausländische Firma (SEC-Formular {r.form}): nur Jahreszahlen, keine Quartale – Kennzahlen auf dem Stand "
                           "des letzten Jahresberichts. Beträge in Dollar umgerechnet (Stichtagskurs für Bilanzposten, "
                           "Jahresdurchschnitt für Umsatz und Gewinn; Kurse der US-Notenbank)"
                           + (f", je ADS = {ADS_RATIO[int(r.cik)]:g} Aktien" if int(r.cik) in ADS_RATIO else ""))
        if r.form == "YAHOO":
            rec["note"] = ("Deutsche/europäische Firma ohne SEC-Bericht: Zahlen von Yahoo Finance (übernommen aus den "
                           "Geschäftsberichten; Stichprobe gegen die SEC-Berichte von SAP und Fresenius Medical Care: "
                           "identisch), nur rund 5 Jahre und 5 Quartale. Als Veröffentlichungstag gilt die gesetzliche "
                           "Frist (Jahresbericht 4 Monate, Zwischenbericht 3 Monate nach Stichtag). Beträge und Kurs in "
                           "Dollar umgerechnet (Zahlen: Kurse der US-Notenbank; Aktienkurs: Wechselkurs von Yahoo am "
                           "selben Tag). Keine Leerverkaufsdaten (FINRA nur für US-Börsen)")
        return rec, {"t": r.ticker, "n": r.name, "s": r.sector, "c": ch, "x": r.idx, "fy": fy, "mcap": rec["mcap"], "px": rec["px"],
                      "fv": {k: [_sig(x["v"]), x["abst"]] for k, x in fvn.items()}, "zk": _sig(fvi.get("zk")),
                      "fs": [fs["s"], fs["n"], fs["d"]] if fs else None,
                      "az": [_sig(az["z"], 4), az["d"]] if az else None,
                      "ms": [_sig(ms["m"], 4), ms["d"]] if ms else None}, None
    except Exception as e:
        ifrs = isinstance(e, _NoUSReport) and r.form in ("20-F", "40-F")
        fehler = ("pending" if ifrs else "failed", f"{r.ticker} ({r.form})" if ifrs else f"{r.ticker} ({type(e).__name__})")
        # trotzdem in die Liste (Kurschart ist da); Kennzahlen folgen mit dem ersten Jahresbericht
        px = float(last.get(r.ticker)) if pd.notna(last.get(r.ticker)) else None
        rec = {"t": r.ticker, "n": r.name, "s": r.sector, "i": r.industry, "x": r.idx, "px": _sig(px, 6) if px else None,
               "pxd": str(last_d.get(r.ticker).date()) if pd.notna(last_d.get(r.ticker)) else None,
               "mcap": None, "fy": None, "now": {}, "m": {},
               "hint": (f"Jahresbericht nach internationalen Regeln (IFRS, SEC-Formular {r.form}) – diese Auswertung ist "
                        "noch nicht eingebaut, deshalb nur der Kurschart" if ifrs else
                        "noch kein Jahresbericht (10-K) bei der SEC, z. B. weil neu abgespalten oder neu gelistet – "
                        "Kennzahlen erscheinen automatisch mit dem ersten Jahresbericht")}
        ch = G["gruppe"](r.ticker) if G.get("gruppe") else r.ticker[0].upper()
        return rec, {"t": r.ticker, "n": r.name, "s": r.sector, "c": ch, "x": r.idx, "fy": None, "mcap": None}, fehler


def main(refresh: bool = True) -> int:
    t0 = time.time()
    sp, list_missing = universe(refresh)
    FOREIGN_CIKS.update(int(c) for c, fm in zip(sp["cik"], sp["form"]) if fm in ("20-F", "40-F"))
    close, splits, last, last_d = prices(sp["ticker"].tolist())
    for msg in prices_usd(close, last, last_d):
        print("  " + msg, flush=True)
    try:   # US-Verbraucherpreise fuer das inflationsbereinigte Shiller-KGV
        cpi = ds.fred("CPIAUCSL", refresh).dropna()
        cpi.index = pd.DatetimeIndex(cpi.index).to_period("M").to_timestamp()
    except Exception as e:
        print(f"  ! CPI nicht verfügbar, ohne Shiller-KGV: {e}")
        cpi = None
    try:   # Rendite AAA-bewerteter US-Firmenanleihen (Moody's, Monatsmittel) fuer die Graham-Formel
        aaa = ds.fred("AAA", refresh).dropna()
        aaa.index = pd.DatetimeIndex(aaa.index).to_period("M").to_timestamp()
    except Exception as e:
        print(f"  ! AAA-Rendite nicht verfügbar, ohne Graham-Formel: {e}")
        aaa = None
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
    index, chunks, failed, pending = [], {}, [], []
    KINDS = {k: kind for k, _t, _u, kind, _e in METRICS}
    G = dict(close=close, splits=splits, last=last, last_d=last_d, cpi=cpi, aaa=aaa, fwd=fwd, hist=hist, today=today, KINDS=KINDS)
    for i, r in enumerate(sp.itertuples()):
        rec, ent, fehler = firma_rechnen(r, G)
        chunks.setdefault(ent["c"], []).append(rec)
        index.append(ent)
        if fehler:
            (pending if fehler[0] == "pending" else failed).append(fehler[1])
        if i % 50 == 0:
            print(f"  {i}/{len(sp)} … {time.time() - t0:.0f} s", flush=True)
    if len(index) - len(failed) - len(pending) < 450:   # zu wenige Firmen: alten Stand NICHT ueberschreiben
        print(f"FEHLER: nur {len(index) - len(failed) - len(pending)} Firmen mit Daten – Dateien nicht geschrieben")
        return 1
    try:
        markt_gewinn()
    except Exception as e:
        print(f"  ! S&P-500-Gewinn nicht geschrieben: {e}")
    try:
        FPE_HIST.write_text(json.dumps(hist))
    except Exception as e:
        print(f"  ! Verlauf erwartetes KGV nicht gespeichert: {e}")
    (OUT / "firmen").mkdir(parents=True, exist_ok=True)
    for ch, recs in chunks.items():
        (OUT / "firmen" / f"{ch}.json").write_text(ds.to_json({"firms": recs}), encoding="utf-8")
    meta = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"), "firms": index, "failed": failed,
            "ifrs": pending, "indices": [{"id": k, "n": n, "count": sum(k in f["x"] for f in index)} for k, n in INDICES],
            "list_missing": list_missing,
            "metrics": [{"id": k, "title": t, "unit": u, "kind": kind, "explain": e} for k, t, u, kind, e in METRICS],
            "sources": "SEC (Jahresberichte 10-K, XBRL), Kurse Yahoo Finance, Mitgliederlisten S&P 500, Nasdaq 100 und "
                       "Dow Jones Wikipedia"}
    (OUT / "firmen_index.json").write_text(ds.to_json(meta), encoding="utf-8")
    print(f"{len(index)} Firmen, {len(failed)} ohne Daten" + (f": {', '.join(failed)}" if failed else "")
          + (f", IFRS (folgt): {', '.join(pending)}" if pending else "")
          + (f", Listen: {'; '.join(list_missing)}" if list_missing else "") + f" · {time.time() - t0:.0f} s")
    return 1 if len(index) - len(failed) - len(pending) < 450 else 0


if __name__ == "__main__":
    sys.exit(main(refresh="--cache" not in sys.argv))
