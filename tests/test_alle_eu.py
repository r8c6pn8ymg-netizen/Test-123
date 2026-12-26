"""Tests fuer alle_eu.py (europaeische Aktien): Namensabgleich, Gruppen, Fonds-Ausschluss, Auswahl je Firma."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))

import alle_eu  # noqa: E402
import firmen  # noqa: E402


def test_name_ohne_rechtsform_und_gattung():
    assert alle_eu._norm("VINCI S.A. INH.   EO 2,50") == alle_eu._norm("Vinci SA") == "vinci"
    assert alle_eu._norm("Novo Nordisk A/S") == alle_eu._norm("NOVO NORDISK AS")
    assert alle_eu._norm("Investor AB (publ)") == "investor"


def test_gruppe_und_fonds():
    gs = {alle_eu.gruppe(t) for t in ("ROP.SW", "RR.L", "NOVO-B.CO", "EQNR.OL", "UCB.BR")}
    assert all(g.startswith("e") and 0 <= int(g[1:]) < alle_eu.GRUPPEN for g in gs)
    assert alle_eu.gruppe("RR.L") == alle_eu.gruppe("RR.L")
    for n in ("Scottish Mortgage Investment Trust PLC", "iShares Core MSCI World UCITS ETF", "WisdomTree Physical Gold ETC"):
        assert alle_eu.FONDS_EU.search(n)
    for n in ("Rolls-Royce Holdings plc", "Roche Holding AG", "Land Securities Group plc"):
        assert not alle_eu.FONDS_EU.search(n)


def test_universum_eine_notierung_je_firma(monkeypatch, tmp_path):
    """Bestand (auch Zweitnotierung), fremde Firma (Berichte in Dollar), Londoner 0xxx-Kuerzel und Doppelnotierung."""
    import pandas as pd
    q = {"GER": [{"symbol": "MOH.DE", "longName": "LVMH Moet Hennessy", "quoteType": "EQUITY", "currency": "EUR", "financialCurrency": "EUR",
                  "marketCap": 1e11, "averageDailyVolume3Month": 5000, "regularMarketPrice": 370},
                 {"symbol": "APC.DE", "longName": "Apple Inc.", "quoteType": "EQUITY", "currency": "EUR", "financialCurrency": "USD",
                  "marketCap": 3e12, "averageDailyVolume3Month": 20000, "regularMarketPrice": 300},
                 {"symbol": "RHO.DE", "longName": "Roche Holding AG", "quoteType": "EQUITY", "currency": "EUR", "financialCurrency": "CHF",
                  "marketCap": 3e11, "averageDailyVolume3Month": 500, "regularMarketPrice": 450}],
         "PAR": [{"symbol": "MC.PA", "longName": "LVMH Moet Hennessy", "quoteType": "EQUITY", "currency": "EUR", "financialCurrency": "EUR",
                  "marketCap": 1e11, "averageDailyVolume3Month": 600000, "regularMarketPrice": 370}],
         "EBS": [{"symbol": "ROP.SW", "longName": "Roche Holding AG", "quoteType": "EQUITY", "currency": "CHF", "financialCurrency": "CHF",
                  "marketCap": 3e11, "averageDailyVolume3Month": 1000000, "regularMarketPrice": 410}],
         "LSE": [{"symbol": "0M42.L", "longName": "ASML Holding", "quoteType": "EQUITY", "currency": "EUR", "financialCurrency": "EUR",
                  "marketCap": 5e11, "averageDailyVolume3Month": 100, "regularMarketPrice": 1000}]}
    monkeypatch.setattr(alle_eu, "screener", lambda ex: q.get(ex, []))
    monkeypatch.setattr(firmen, "universe", lambda refresh: (pd.DataFrame({"ticker": ["MC.PA"], "name": ["LVMH"]}), []))
    monkeypatch.setattr(alle_eu.alle_us, "CACHE", tmp_path)
    monkeypatch.setattr(alle_eu, "_land", lambda t: None)
    df, aus, _h = alle_eu.universum()
    assert df["ticker"].tolist() == ["ROP.SW"]           # Roche einmal (umsatzstaerkste Notierung, Zuerich)
    assert df["idx"].iloc[0] == ["EU_CH", "EU"] and df["form"].iloc[0] == "YAHOO"
    assert aus["bestand"] == 2 and aus["fremd"] == 1 and aus["doppelt"] == 1 and aus["ohne_angaben"] == 1
