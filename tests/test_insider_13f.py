"""Selbsttests fuer die Module Insider (Form 4) und Superinvestoren (13F) sowie die Korrekturen in berichte.py
(je-Aktie-Zeilen, EPS aus fortgefuehrtem Geschaeft). Nur synthetische Daten, kein Netz."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import berichte  # noqa: E402
import insider  # noqa: E402
import superinvestoren as si  # noqa: E402

FORM4 = """<SEC-DOCUMENT>
<XML>
<?xml version="1.0"?>
<ownershipDocument>
 <documentType>4</documentType>
 <issuer><issuerCik>0000000123</issuerCik><issuerTradingSymbol>ABC</issuerTradingSymbol></issuer>
 <reportingOwner><reportingOwnerId><rptOwnerCik>0000000999</rptOwnerCik><rptOwnerName>Doe Jane</rptOwnerName></reportingOwnerId>
  <reportingOwnerRelationship><isDirector>1</isDirector><isOfficer>1</isOfficer><officerTitle>CEO</officerTitle></reportingOwnerRelationship></reportingOwner>
 <aff10b5One>0</aff10b5One>
 <nonDerivativeTable>
  <nonDerivativeTransaction><transactionDate><value>2026-12-01</value></transactionDate>
   <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
   <transactionAmounts><transactionShares><value>1000</value></transactionShares><transactionPricePerShare><value>50.5</value></transactionPricePerShare>
   <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts>
   <postTransactionAmounts><sharesOwnedFollowingTransaction><value>3000</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
   <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature></nonDerivativeTransaction>
  <nonDerivativeTransaction><transactionDate><value>2026-12-01</value></transactionDate>
   <transactionCoding><transactionCode>M</transactionCode></transactionCoding>
   <transactionAmounts><transactionShares><value>500</value></transactionShares><transactionPricePerShare><value>10</value></transactionPricePerShare>
   <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode></transactionAmounts>
   <postTransactionAmounts><sharesOwnedFollowingTransaction><value>3500</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
   <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature></nonDerivativeTransaction>
 </nonDerivativeTable>
</ownershipDocument>
</XML>
</SEC-DOCUMENT>"""


def test_form4_nur_boersenkaeufe_und_verkaeufe():
    rows = insider.meldung_lesen(FORM4, "0001-26-000001", "2026-12-03")
    assert len(rows) == 1                      # Optionsausuebung (M) faellt weg
    r = rows[0]
    assert r["code"] == "P" and r["shares"] == 1000 and r["price"] == 50.5 and r["after"] == 3000
    assert r["filed"] == "2026-12-03"          # Zeitpunkt = Einreichung, nicht Handelstag
    assert r["icik"] == 123 and r["owner"] == "Doe Jane"


def test_rolle_und_zeile_mit_leeren_feldern():
    assert insider.rolle(float("nan"), float("nan")) == ""
    assert insider.rolle("Director", "see remarks") == "Direktor"
    assert insider.rolle("Officer", "CFO") == "CFO"


def test_gemeinsame_meldungen_zaehlen_einmal(monkeypatch, tmp_path):
    """Fonds und Holding melden dasselbe Geschaeft getrennt -> in den Summen nur einmal."""
    base = dict(icik=1, sym="ABC", iname="ABC", rel="TenPercentOwner", title=None, tdate="2026-11-23", code="S",
                shares=1000.0, price=35.0, after=5000.0, di="I", plan=0, n_owner=1)
    rows = [dict(base, acc="A1", filed="2026-11-25", ocik=10, owner="Fonds"),
            dict(base, acc="A2", filed="2026-11-25", ocik=11, owner="Holding"),
            dict(base, acc="A3", filed="2026-11-25", ocik=12, owner="Andere", shares=200.0, after=800.0)]
    df = pd.DataFrame(rows)[insider.SPALTEN]
    monkeypatch.setattr(insider, "quartale_laden", lambda refresh=True: [])
    monkeypatch.setattr(insider, "tage_laden", lambda ab, ciks, **k: df)
    uni = pd.DataFrame({"ticker": ["ABC"], "cik": [1]})
    d, stand = insider.alle(uni, False)
    assert len(d) == 2 and stand == "2026-11-25"
    assert d.wert.sum() == 1000 * 35 + 200 * 35
    top = insider.monats_top(d, "2026-11")
    assert top["verkauf"][0][:3] == ["ABC", 42000, 2]


INFO13F = """<XML>
<edgarSubmission xmlns="http://www.sec.gov/edgar/thirteenffiler"><headerData/><formData><coverPage>
<isAmendment>false</isAmendment></coverPage></formData></edgarSubmission>
</XML>
<XML>
<informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
<infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip><value>{v1}</value>
<shrsOrPrnAmt><sshPrnamt>1000</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt></infoTable>
<infoTable><nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip><value>{v2}</value>
<shrsOrPrnAmt><sshPrnamt>500</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt><putCall>Put</putCall></infoTable>
</informationTable>
</XML>"""


def test_13f_einheit_tausend_vor_2023():
    alt = si.positionen_lesen(INFO13F.format(v1=200, v2=100), "2022-11-14")
    neu = si.positionen_lesen(INFO13F.format(v1=200000, v2=100000), "2023-02-14")
    assert alt["typ"] is None and neu["typ"] is None
    assert alt["pos"][0][3] == neu["pos"][0][3] == 200000.0     # beide in Dollar
    assert alt["pos"][1][6] == "Put" and alt["pos"][0][6] is None


def _q(pos):
    return {"filed": "2026-11-14", "nach": "2026-11-14", "pos": pos}


def test_depot_vergleich_neu_aufgestockt_verkauft():
    c2t = {"C1": "AAA", "C2": "BBB", "C3": "CCC"}
    vor = _q({("C1", None): ["A", "COM", 100.0, 10.0, "SH"], ("C2", None): ["B", "COM", 100.0, 10.0, "SH"]})
    jetzt = _q({("C1", None): ["A", "COM", 300.0, 20.0, "SH"], ("C3", None): ["C", "COM", 100.0, 5.0, "SH"],
                ("C1", "Call"): ["A", "COM", 50.0, 1.0, "SH"]})
    a0, _, _ = si.depot(vor, c2t)
    a1, opt, ges = si.depot(jetzt, c2t)
    assert ges == 400.0 and len(opt) == 1          # Optionen nicht im Depotwert
    v = si.vergleich(a1, a0)
    assert v["AAA"] == ("+", 100.0) and v["CCC"] == ("neu", None)
    assert {a[0] for a in a0} - {a[0] for a in a1} == {"BBB"}     # ganz verkauft


def test_zuordnung_braucht_namen_und_kurs():
    px = {"AAPL": pd.Series([200.0, 210.0], index=pd.PeriodIndex(["2026-06", "2026-09"], freq="M")),
          "APP": pd.Series([500.0, 520.0], index=pd.PeriodIndex(["2026-06", "2026-09"], freq="M"))}
    namen = {"AAPL": "Apple Inc.", "APP": "AppLovin"}
    q = {"x": {"2026-06-30": _q({("037833100", None): ["APPLE INC", "COM", 2000.0, 10.0, "SH"]}),
               "2026-09-30": _q({("037833100", None): ["APPLE INC", "COM", 2100.0, 10.0, "SH"],
                                 ("999999999", None): ["APPLE HOSPITALITY REIT", "COM", 150.0, 10.0, "SH"]})}}
    c2t = si.zuordnung(q, px, namen)
    assert c2t == {"037833100": "AAPL"}          # falscher Kurs -> keine Zuordnung


def test_einheit_pruefen_falsche_meldung():
    """Meldet ein Verwalter Dollar statt Tausend, liegt der Kurs laut Meldung beim 1000-Fachen -> umrechnen."""
    px = {t: pd.Series([100.0], index=pd.PeriodIndex(["2022-09"], freq="M")) for t in ("A", "B", "C")}
    q = {"2022-09-30": _q({(c, None): [c, "COM", 100.0 * 1000 * 1000, 1000.0, "SH"] for c in ("A", "B", "C")})}
    assert si.einheit_pruefen(q, {c: c for c in "ABC"}, px) == ["2022-09-30"]
    assert q["2022-09-30"]["pos"][("A", None)][2] == 100000.0


def test_berichte_eps_fortgefuehrtes_geschaeft():
    tab = {"dates": ["2025-12-31"], "rows": [
        {"el": "us-gaap_IncomeLossFromContinuingOperationsPerBasicShare", "label": "Basic", "vals": {"2025-12-31": 4.1}},
        {"el": "us-gaap_IncomeLossFromContinuingOperationsPerDilutedShare", "label": "Diluted", "vals": {"2025-12-31": 4.03}}]}
    assert berichte.class_eps(tab, "2025-12-31")["plain"] == 4.03


def test_berichte_je_aktie_nicht_skaliert():
    out = {"is": {"title": "Statements ($ in Millions)", "scale": 1e6, "rows": [
        {"el": "us-gaap_IncomeLossFromContinuingOperationsPerDilutedShare", "label": "x", "vals": {"2025-12-31": 4.03e6}},
        {"el": "us-gaap_Revenues", "label": "y", "vals": {"2025-12-31": 1.2e10}}]}}
    assert berichte._einheit_korrigieren(out)
    rows = out["is"]["rows"]
    assert abs(rows[0]["vals"]["2025-12-31"] - 4.03) < 1e-9 and rows[1]["vals"]["2025-12-31"] == 1.2e10
    assert not berichte._einheit_korrigieren(out) or out["_ps"] == berichte._PS_STAND
