"""Umsatz-Gegenprobe gegen Teilposten (firmen._rev_teilposten), GuV-Titelerkennung (berichte._titel/_KIND) und die
feste Plausibilitaetspruefung der Cockpit-Ausgabe (pruefe_firmen.plausibel). Kein Netz."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import berichte  # noqa: E402
import firmen  # noqa: E402
import pruefe_firmen as pf  # noqa: E402


def _df(vals: dict) -> pd.DataFrame:
    idx = pd.to_datetime(list(vals))
    return pd.DataFrame({"val": list(vals.values()), "filed": idx, "val0": list(vals.values()), "filed0": idx},
                        index=idx)


def _jahre(df):
    return {str(d.date())[:4]: round(v / 1e9, 2) for d, v in df["val"].items()}


def test_teilposten_kleiner_als_gewinn_wird_ersetzt():
    # General Mills: 'Revenues' 2,0 Mrd. $ (Teilposten) bei operativem Ergebnis 2,5 Mrd. $, GuV-Umsatz 16,9 Mrd. $
    rev = _df({"2018-05-27": 15.74e9, "2019-05-26": 2.04e9})
    full = _df({"2018-05-27": 15.74e9, "2019-05-26": 16.87e9})
    ebit = _df({"2018-05-27": 2.8e9, "2019-05-26": 2.5e9})
    out = firmen._rev_teilposten(rev, [rev, full], [ebit])
    assert _jahre(out) == {"2018": 15.74, "2019": 16.87}


def test_echter_kleiner_umsatz_bei_verlust_bleibt():
    # EQT 2021: Umsatz nach Absicherungsverlusten 3,06 Mrd. $, Erdgasverkauf 6,8 Mrd. $, Verlust -1,1 Mrd. $
    rev = _df({"2020-12-31": 3.06e9, "2021-12-31": 3.06e9, "2022-12-31": 7.5e9})
    gas = _df({"2021-12-31": 6.8e9})
    ni = _df({"2020-12-31": -0.96e9, "2021-12-31": -1.14e9, "2022-12-31": 1.77e9})
    out = firmen._rev_teilposten(rev, [rev, gas], [ni])
    assert _jahre(out) == {"2020": 3.06, "2021": 3.06, "2022": 7.5}


def test_gewinn_ueber_umsatz_ohne_groesseren_posten_bleibt():
    # Roivant 2024: Veraeusserungsgewinn 4,3 Mrd. $ bei Umsatz 0,03 Mrd. $ - kein groesserer Umsatzposten -> bleibt
    rev = _df({"2023-03-31": 0.06e9, "2024-03-31": 0.03e9})
    ni = _df({"2024-03-31": 4.35e9})
    out = firmen._rev_teilposten(rev, [rev, _df({"2024-03-31": 0.031e9})], [ni])
    assert _jahre(out) == {"2023": 0.06, "2024": 0.03}


def test_reihenbruch_mit_passendem_posten_wird_ersetzt():
    # L3Harris 2012/2013: 0,37/0,42 Mrd. $ statt 5,5/5,1 Mrd. $ (Gewinn kleiner als der Teilposten)
    rev = _df({"2010-07-02": 5.2e9, "2011-07-01": 5.9e9, "2012-06-29": 0.374e9, "2013-06-28": 0.42e9,
               "2014-06-27": 5.01e9, "2015-07-03": 3.88e9})
    full = _df({"2012-06-29": 5.45e9, "2013-06-28": 5.11e9})
    ni = _df({"2012-06-29": 0.03e9, "2013-06-28": 0.11e9})
    out = firmen._rev_teilposten(rev, [rev, full], [ni])
    assert _jahre(out)["2012"] == 5.45 and _jahre(out)["2013"] == 5.11
    # mit Verlust im Zeitraum bleibt der Wert (EQT 12 Monate bis 9/2021 nach Absicherungsverlusten)
    eqt = _df({"2021-03-31": 4.0e9, "2021-06-30": 3.5e9, "2021-09-30": 0.478e9, "2021-12-31": 3.06e9, "2022-03-31": 4.5e9})
    gas = _df({"2021-09-30": 4.83e9})
    verlust = _df({"2021-09-30": -1.9e9})
    assert _jahre(firmen._rev_teilposten(eqt, [eqt, gas], [verlust]))["2021"] in (0.48, 3.06)
    assert firmen._rev_teilposten(eqt, [eqt, gas], [verlust]).loc["2021-09-30", "val"] == 0.478e9
    # echter Einbruch ohne passenden anderen Posten bleibt (z. B. Kreuzfahrt 2021)
    ccl = _df({"2019-11-30": 20.8e9, "2020-11-30": 5.6e9, "2021-11-30": 1.9e9, "2022-11-30": 12.2e9, "2023-11-30": 21.6e9})
    assert _jahre(firmen._rev_teilposten(ccl, [ccl], []))["2021"] == 1.9


def test_guv_titel():
    t = lambda n: bool(berichte._KIND["is"](berichte._titel(n)))   # noqa: E731
    assert t("Consolidated Statements of (Loss) Earnings")
    assert t("STATEMENTS\u00a0\u00a0OF\u00a0\u00a0CONSOLIDATED\u00a0\u00a0INCOME")
    assert t("Consolidated Statements of Operations")
    assert not t("Consolidated Statements of Comprehensive (Loss) Income")
    g = lambda n: bool(berichte._IS_GESAMT(berichte._titel(n)))   # noqa: E731
    assert g("Consolidated Statements Of Income And Comprehensive Income")
    assert g("Consolidated Statements of Comprehensive Income")
    assert not g("Consolidated Balance Sheets")


def _firm(t, rev, ni, gm=None, nm=None):
    ds = sorted(rev)
    m = {"rev": {"d": ds, "v": [rev[d] for d in ds]}, "ni": {"d": ds, "v": [ni.get(d) for d in ds]}}
    if gm:
        m["gm"] = {"d": list(gm), "v": list(gm.values())}
    if nm:
        m["nm"] = {"d": list(nm), "v": list(nm.values())}
    return {"t": t, "m": m}


def test_plausibel_findet_teilposten_und_bruttogewinn():
    gis = _firm("GIS", {"2017-05-28": 15.6, "2018-05-27": 15.7, "2019-05-26": 2.04, "2020-05-31": 17.6, "2021-05-30": 18.1},
                {"2017-05-28": 1.7, "2018-05-27": 2.1, "2019-05-26": 1.75, "2020-05-31": 2.2, "2021-05-30": 2.3})
    ni_ = _firm("NI", {"2016-12-31": 4.39, "2017-12-31": 4.73}, {"2016-12-31": 0.33, "2017-12-31": 0.13},
                gm={"2016-12-31": 102.3, "2017-12-31": 40.0})
    err, _ = pf.plausibel([gis, ni_])
    assert {(r["t"], r["gj"][:4], r["regel"]) for r in err} == {
        ("GIS", "2019", "Umsatzbruch bei gleichem Gewinn"), ("NI", "2016", "Bruttogewinn über Umsatz")}


def test_plausibel_echter_einbruch_mit_verlust_nur_auffaellig():
    ccl = _firm("CCL", {"2019-11-30": 20.8, "2020-11-30": 5.6, "2021-11-30": 1.9, "2022-11-30": 12.2, "2023-11-30": 21.6},
                {"2019-11-30": 3.0, "2020-11-30": -10.2, "2021-11-30": -9.5, "2022-11-30": -6.1, "2023-11-30": -0.07},
                nm={"2021-11-30": -500.0})
    err, warn = pf.plausibel([ccl])
    assert err == [] and any(r["regel"] == "Umsatzsprung" for r in warn)


def test_plausibel_ausnahme_mit_begruendung(monkeypatch):
    f = _firm("X", {"2020-12-31": 1.0}, {"2020-12-31": 0.1}, gm={"2020-12-31": 101.0})
    assert len(pf.plausibel([f])[0]) == 1
    monkeypatch.setitem(pf.PLAUSI_OK, ("X", "2020"), "laut Jahresbericht")
    err, warn = pf.plausibel([f])
    assert err == [] and "geprüft: laut Jahresbericht" in warn[0]["regel"]


def _row(el, vals, label=""):
    return {"el": "us-gaap_" + el if ":" not in el and not el.startswith("stz_") else el, "label": label, "vals": vals}


def test_guv_pick_rangfolge():
    d = "2026-02-28"
    # Verbrauchsteuer: Nettoumsatz nach der Steuerzeile (Constellation Brands)
    stz = [_row("RevenueFromContractWithCustomerIncludingAssessedTax", {d: 10.96e9}, "Sales"),
           _row("ExciseAndSalesTaxes", {d: -0.75e9}, "Excise taxes"),
           _row("RevenueFromContractWithCustomerExcludingAssessedTax", {d: 10.21e9}, "Net sales")]
    assert firmen._guv_rev_pick(stz, d) == "RevenueFromContractWithCustomerExcludingAssessedTax"
    # Nettoumsatz unter eigenem Posten der Firma -> unbekannt
    alt = [_row("SalesRevenueGoodsNet", {d: 8.06e9}, "Sales"), _row("stz_ExciseTaxes", {d: -0.73e9}, "Less – excise taxes"),
           _row("stz_SalesRevenueNetOfExciseTaxes", {d: 7.33e9}, "Net sales")]
    assert firmen._guv_rev_pick(alt, d) is None
    # Summenzeile vor groesserer Einzelzeile (EQT nach Absicherungsverlusten)
    eqt = [_row("RevenueFromContractWithCustomerExcludingAssessedTax", {d: 6.8e9}), _row("Revenues", {d: 3.06e9})]
    assert firmen._guv_rev_pick(eqt, d) == "Revenues"
    # Broker: Nettoertraege nach Zinsaufwand
    ib = [_row("Revenues", {d: 2.58e9}), _row("RevenuesNetOfInterestExpense", {d: 1.94e9})]
    assert firmen._guv_rev_pick(ib, d) == "RevenuesNetOfInterestExpense"
    # REIT / Versorger: groesste Zeile
    cpt = [_row("OperatingLeaseLeaseIncome", {d: 1.57e9}), _row("RevenueFromContractWithCustomerExcludingAssessedTax", {d: 0.013e9})]
    assert firmen._guv_rev_pick(cpt, d) == "OperatingLeaseLeaseIncome"
    # Bank ohne Summenzeile -> Bank-Formel
    bank = [_row("InterestIncomeExpenseNet", {d: 90e9}), _row("NoninterestIncome", {d: 70e9})]
    assert firmen._guv_rev_pick(bank, d) is None
    # Spalte eines anderen Jahres
    assert firmen._guv_rev_pick([_row("Revenues", {"2025-02-28": 1e9})], d) is None


def test_guv_rev_jahr_juengster_bericht_mit_gegenprobe(monkeypatch):
    reps = [{"acc": "a21", "end": "2021-12-31", "filed": "2022-02-25", "cik": 1},
            {"acc": "a22", "end": "2022-12-31", "filed": "2023-02-24", "cik": 1},
            {"acc": "a26", "end": "2026-12-31", "filed": "2027-02-24", "cik": 1}]
    st = {"a21": {"is": {"rows": [_row("RevenueFromContractWithCustomerExcludingAssessedTax", {"2021-12-31": 7.07e9})]}},
          "a22": {"is": {"rows": [_row("RevenueFromContractWithCustomerExcludingAssessedTax", {"2022-12-31": 10.5e9, "2021-12-31": 5.71e9}),
                                  _row("Revenues", {"2022-12-31": 12.0e9, "2021-12-31": 7.07e9})]}},
          "a26": {"is": {"rows": [_row("Revenues", {"2026-12-31": 30e9})]}}}
    monkeypatch.setattr(berichte, "annual_reports", lambda cik: reps)
    monkeypatch.setattr(berichte, "statements", lambda cik, acc: st.get(acc, {}))
    # juengster Bericht mit Spalte 2021 (a22, a26 zeigt 2021 nicht mehr), Summenzeile 'Revenues'
    assert firmen._guv_rev_jahr(1, "2021-12-31") == ("Revenues", 7.07e9, "2023-02-24", 0.0)
    # Tabellenwert ohne Bestaetigung -> naechstaelterer Bericht
    assert firmen._guv_rev_jahr(1, "2021-12-31", lambda c, v: c != "Revenues") == (
        "RevenueFromContractWithCustomerExcludingAssessedTax", 7.07e9, "2022-02-25", 0.0)
    # getrennt gezeigte weitere Umsatzzeile (Snap-on: Finanzsparte) wird mitgeliefert
    st["a21"]["is"]["rows"].append({"el": "us-gaap_FinancialServicesRevenue", "label": "", "vals": {"2021-12-31": 0.24e9}})
    assert firmen._guv_rev_jahr(1, "2021-12-31", lambda c, v: c != "Revenues")[3] == 0.24e9
    assert firmen._guv_rev_jahr(1, "2021-12-31", lambda c, v: False) is None


def test_tabellen_einheit_aktien_nicht_dollar():
    assert berichte._einheit("Consolidated Statements of Operations - USD ($)  shares in Millions, $ in Millions") == 1e6
    assert berichte._einheit("Consolidated Statements of Operations - USD ($)  shares in Millions") == 1.0
    assert berichte._einheit("Balance Sheets - USD ($) $ in Thousands") == 1e3
    assert berichte._einheit("Statements of Income - USD ($) In Millions, except Per Share data") == 1e6
    # alter Zwischenspeicher (DuPont 2024: mit Aktien-Einheit multipliziert) wird zurueckgesetzt, je Aktie bleibt
    out = {"is": {"title": "X - USD ($)  shares in Millions", "scale": 1e6, "rows": [
        {"el": "us-gaap_Revenues", "vals": {"2024-12-31": 12386e9 * 1e6}},
        {"el": "us-gaap_EarningsPerShareDiluted", "vals": {"2024-12-31": 1.6}}]}, "_kv": 3}
    assert berichte._einheit_korrigieren(out) is True
    assert out["is"]["rows"][0]["vals"]["2024-12-31"] == 12386e9 and out["is"]["rows"][1]["vals"]["2024-12-31"] == 1.6
    assert out["is"]["scale"] == 1.0 and berichte._einheit_korrigieren(out) is False


def test_yahoo_bruttogewinn_ueber_umsatz_keine_angabe(monkeypatch):
    years = [2022, 2023]
    ser = lambda vals: {"end": [f"{y}-12-31" for y in years], "val": vals, "filed": [f"{y + 1}-03-15" for y in years],  # noqa: E731
                        "val0": vals, "filed0": [f"{y + 1}-03-15" for y in years]}
    f = {"rev": ser([471.5e6, 550.7e6]), "gross": ser([478.6e6, 300e6]), "ni": ser([130e6, 193e6])}
    close = pd.Series(50.0, index=pd.date_range("2022-01-01", "2024-06-01", freq="MS"))
    monkeypatch.setitem(firmen.YAHOO_CIK, 9000000001, "G24.DE")
    m = firmen.compute(f, close, pd.Series(dtype=float), ctx={"cik": 9000000001})
    gm = dict(zip(m["gm"]["d"], m["gm"]["v"]))
    assert gm.get("2022-12-31") is None and round(gm["2023-12-31"], 1) == 54.5
    # SEC-Firma: wie gemeldet (negative Herstellungskosten moeglich, Cheniere 2015)
    m2 = firmen.compute(f, close, pd.Series(dtype=float), ctx={"cik": 3570})
    assert round(dict(zip(m2["gm"]["d"], m2["gm"]["v"]))["2022-12-31"], 1) == 101.5


def _fact(start, end, val, filed):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": "10-K"}


def test_jahreswerte_alle_meldungen():
    # PPG 2012: 15,2 (Bericht 2013), 13,5 (2014, nach Abspaltung), 12,7 Mrd. $ (2015) - jede Meldung zaehlt
    facts = {"us-gaap": {"SalesRevenueNet": {"units": {"USD": [
        _fact("2012-01-01", "2012-12-31", 15.2e9, "2013-02-21"), _fact("2012-01-01", "2012-12-31", 13.512e9, "2014-02-20"),
        _fact("2012-01-01", "2012-12-31", 12.686e9, "2015-02-19"), _fact("2012-10-01", "2012-12-31", 3.5e9, "2013-02-21")]}}}}
    assert sorted(firmen._jahreswerte(facts, "SalesRevenueNet", "2012-12-31")) == [12.686e9, 13.512e9, 15.2e9]


def test_umsatzwachstum_aus_einem_bericht():
    # DuPont 2023: angezeigt 13,0 (2022, alter Bericht) -> 6,6 Mrd. $ (2023, nach Abspaltung); im neuen Bericht stehen
    # beide Jahre auf derselben Grundlage (6,5 -> 6,6) -> Wachstum +1,5 %, kein Einbruch um 49 %
    facts = {"us-gaap": {"Revenues": {"units": {"USD": [
        _fact("2022-01-01", "2022-12-31", 13.02e9, "2023-02-10"), _fact("2021-01-01", "2021-12-31", 12.57e9, "2023-02-10"),
        _fact("2023-01-01", "2023-12-31", 6.61e9, "2026-02-10"), _fact("2022-01-01", "2022-12-31", 6.512e9, "2026-02-10")]}}}}
    rev = _df({"2022-12-31": 13.02e9, "2023-12-31": 6.61e9})
    g = firmen._rev_wachstum(facts, rev, ["Revenues"])
    assert round(g.at[pd.Timestamp("2023-12-31"), "val"] * 100, 1) == 1.5


def test_basisbruch_umsatz_bei_gleichem_gewinn():
    # Adyen 2023: Umsatz 9,4 -> 2,0 Mrd. $ (netto statt brutto), Gewinn 0,59 -> 0,76 -> kein Wachstum; Corona-Einbruch
    # mit Verlust (Carnival) bleibt
    idx = pd.to_datetime(["2022-12-31", "2023-12-31"])
    assert list(firmen._basisbruch(pd.Series([9.41e9, 2.02e9], idx), pd.Series([0.59e9, 0.76e9], idx))) == [False, True]
    assert list(firmen._basisbruch(pd.Series([20.8e9, 5.6e9], idx), pd.Series([3.0e9, -10.2e9], idx))) == [False, False]


def test_jahre_mit_fast_gleichem_stichtag_zusammen():
    # Tyson 2009: 30.09. und 03.10. = dasselbe Geschaeftsjahr; Yum 2015: 26.12. (Erstmeldung 13,1) und 31.12. (angepasst 6,4)
    rev = pd.DataFrame({"val": [13.11e9, 6.42e9], "filed": pd.to_datetime(["2016-02-10", "2017-02-10"]),
                        "val0": [13.11e9, 6.42e9], "filed0": pd.to_datetime(["2016-02-10", "2017-02-10"])},
                       index=pd.to_datetime(["2015-12-26", "2015-12-31"]))
    ni = _df({"2015-12-26": 1.29e9})
    out = {"rev": rev, "ni": ni}
    firmen._jahre_zusammen(out, ["rev", "ni"])
    assert len(out["rev"]) == 1 and len(out["ni"]) == 1
    r = out["rev"].iloc[0]
    assert (r["val"], r["val0"]) == (6.42e9, 13.11e9)
    assert out["rev"].index[0] == out["ni"].index[0]


def test_sec_abgleich_findet_12_monate_und_doppeljahr(tmp_path):
    import json
    f = {"rev": {"end": ["2014-12-31", "2015-12-26", "2015-12-31"], "val": [13.3e9, 13.1e9, 6.4e9],
                 "filed": ["2016-02-10", "2016-02-10", "2017-02-10"], "val0": [13.3e9, 13.1e9, 6.4e9],
                 "filed0": ["2015-02-10", "2016-02-10", "2017-02-10"]},
         "t_rev": {"end": ["2014-12-31"], "val": [13.3e9], "filed": ["2015-02-10"], "val0": [10.0e9], "filed0": ["2015-02-10"]}}
    (tmp_path / "1041061.json").write_text(json.dumps(f))
    err, _ = pf.sec_abgleich(tmp_path, {1041061: "YUM"})
    regeln = sorted(r["regel"] for r in err)
    assert regeln == ["12 Monate ≠ Jahreswert (rev)", "zwei Geschäftsjahre fast gleichen Datums"]
