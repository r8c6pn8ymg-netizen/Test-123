"""Selbsttests fuer das Makro-ML-Cockpit (makro_ml/).

Nutzen nur den lokalen Cache (kein Netz noetig, sobald die Pipeline einmal gelaufen ist).
Ausfuehren: python3 -m pytest tests/test_makro_ml.py -q
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
CACHE = Path(__file__).resolve().parents[1] / "makro_ml" / "cache"
pytestmark = pytest.mark.skipif(not any(CACHE.glob("fred_DEXUSEU.csv")), reason="Cache fehlt: erst pipeline.py ausfuehren")


@pytest.fixture(scope="module")
def px():
    import pipeline as P
    return P.load_fx(False)


@pytest.fixture(scope="module")
def core(px):
    import factors as F
    return F.core(px)


def test_kein_phantom_monat_am_ende(core):
    ex = core["excess"]
    last = ex.iloc[-1]
    assert last.isna().all(), "letzte Zeile darf keine Rendite haben (auch USD nicht)"


def test_euro_erst_ab_1999_handelbar(core):
    import factors as F
    for k in ("carry", "value", "momentum", "kombi"):
        z = core["z"][k]
        pre = z.loc[z.index < "1999-01-01", "EUR"]
        assert pre.isna().all(), f"EUR darf vor 1999 im Faktor {k} keinen Score haben"
        w = F.ls_weights(z[z.index >= "1976-12-31"])
        assert (w.loc[w.index < "1999-01-01", "EUR"].fillna(0) == 0).all()


def test_einstiegskosten_werden_berechnet():
    import factors as F
    w = pd.DataFrame({"A": [1 / 3, 1 / 3, np.nan, 1 / 3], "B": [-1 / 3, -1 / 3, np.nan, -1 / 3]})
    t = F.turnover(w)
    assert t.iloc[0] == pytest.approx(2 / 3)          # Einstieg
    assert t.iloc[1] == pytest.approx(0)               # unveraendert
    assert t.iloc[2] == pytest.approx(2 / 3)           # Ausstieg (Pause)
    assert t.iloc[3] == pytest.approx(2 / 3)           # Wiedereinstieg


def test_faktor_placebo_erkennt_leck(core):
    """Score = Rendite des FOLGEmonats (Leck) muss riesig sein, Zufall muss nahe 0 sein."""
    import factors as F
    ex = core["excess"]
    def sharpe(score):
        w = F.ls_weights(score[score.index >= "1990-01-31"])
        g = (w * ex.reindex(w.index)).sum(axis=1, min_count=1).dropna()
        return g.mean() / g.std() * np.sqrt(12)
    leak = ex.copy()
    rng = np.random.default_rng(1)
    noise = pd.DataFrame(rng.standard_normal(ex.shape), index=ex.index, columns=ex.columns).where(ex.notna())
    assert sharpe(leak) > 3
    assert abs(sharpe(noise)) < 0.5


def test_makro_walk_forward_ohne_leck(px):
    """Gleiche Reihe einmal mit Leck (sofort verfuegbar) und einmal korrekt verzoegert."""
    import pipeline as P
    p = px["EUR"].dropna()
    dates = pd.DatetimeIndex(p.resample("W-FRI").last().dropna().index)
    dates = dates[dates >= "1999-01-08"]
    pm = p.resample("MS").last()
    fut = (pm.shift(-1) / pm - 1) * 100
    today = pd.Timestamp.today().normalize()
    leak = P.run_model(P.features(P.Basis("X", "x", fut.dropna(), -31, "T"), dates), p, 30, today)
    ok = P.run_model(P.features(P.Basis("X", "x", fut.dropna(), 32, "T"), dates), p, 30, today)
    assert leak["da"] > 0.6, "Placebo-Leck muss erkannt werden"
    assert ok["da"] < 0.56, "korrekt verzoegerte Zukunftsreihe darf keinen Vorteil haben"


def test_features_erst_nach_veroeffentlichung():
    import pipeline as P
    s = pd.Series([1.0, 2.0, 3.0] * 10, index=pd.date_range("2020-01-01", periods=30, freq="MS"))
    b = P.Basis("X", "x", s, 45, "T")
    dates = pd.date_range("2021-01-01", "2022-06-30", freq="W-FRI")
    f = P.features(b, dates)
    # Wert des Monats M darf erst ab Monatsende + 45 Tage auftauchen
    s_ok = s[s.index >= "2021-01-01"]   # ab hier gibt es 12 Monate Vorlauf (fuer d12)
    checked = 0
    for d in dates:
        known = s_ok[(s_ok.index + pd.offsets.MonthEnd(0) + pd.Timedelta(days=45)) <= d]
        if len(known):
            assert f.loc[d, "lvl"] == known.iloc[-1], f"{d.date()}: falscher/zu frueher Wert"
            checked += 1
        else:
            assert pd.isna(f.loc[d, "lvl"]), f"{d.date()}: Wert vor Veroeffentlichung genutzt"
    assert checked > 20


def test_quartals_cpi_erst_ab_quartalsende():
    import pipeline as P
    idx = pd.date_range("2020-01-01", periods=24, freq="MS")
    q = pd.Series(np.repeat(np.arange(8.0), 3), index=idx)   # Quartalswert x3
    out = P.quarter_end_if_quarterly(q)
    assert out.loc["2020-01-01":"2020-02-01"].isna().all() or out.index[0] >= pd.Timestamp("2020-03-01")
    assert out.loc["2020-03-01"] == 0 and out.loc["2020-04-01"] == 0 and out.loc["2020-06-01"] == 1


def test_curve_lag_ist_maximum_der_eingaenge():
    import pipeline as P
    s = pd.Series(1.0, index=pd.date_range("2000-01-01", periods=60, freq="MS"))
    cc = {"Y10": (s, 62), "POL": (s, 32)}
    us = {"Y10": (s, 62), "POL": (s, 32)}
    curve = [b for b in P.diff_bases(cc, us) if b.id == "CURVE-Diff"][0]
    assert curve.lag == 62


def test_neue_basen_mit_gemessenen_fristen():
    """Kern-PCE, realer Einzelhandel, Erzeugerpreise: vorhanden, mit ALFRED-gemessenen Fristen und in der Echtzeit-Variante."""
    import pipeline as P
    b = {x.id: x for x in P.us_bases(False)}
    assert b["PCEPILFE"].lag >= 62 and b["RRSFS"].lag >= 40 and b["PPIACO"].lag >= 40
    for k in ("PCEPILFE", "RRSFS", "PPIACO"):
        assert k in P.ALFRED_SERIES


# ---------- Termine der Woche ----------
def _termine():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
    import termine
    return termine


def _fake_get(sid):
    idx = pd.date_range("2024-01-01", periods=30, freq="MS")
    return pd.Series(np.arange(100.0, 130.0), index=idx)


def test_termine_offizielle_uhrzeit_statt_fred_zeit():
    """FRED-Kalenderzeiten sind teils Einstellzeiten; verwendet werden die offiziellen New Yorker Zeiten."""
    from datetime import date
    t = _termine()
    rows = [dict(day=date(2026, 11, 20), rid=91, name="Surveys of Consumers"),          # FRED: 10:00 Central
            dict(day=date(2026, 11, 19), rid=180, name="Unemployment Insurance Weekly Claims Report")]
    out = t.build(today=date(2026, 11, 20), fred_rows=rows, pages={"Census": [], "BEA": [], "Fed-G.17": []}, get=_fake_get)
    um = next(e for e in out["events"] if "Michigan" in e["title"])
    cl = next(e for e in out["events"] if "Erstanträge" in e["title"])
    assert um["time"] == "16:00" and cl["time"] == "14:30"   # 10:00 bzw. 8:30 New York


def test_termine_offizielle_quelle_ersetzt_fred_eintraege():
    """Census/BEA/G.17 bestimmen die Termine; doppelte FRED-Eintraege (z. B. zweite Industrieproduktion) fallen weg."""
    from datetime import date
    t = _termine()
    rows = [dict(day=date(2026, 11, 24), rid=13, name="G.17 Industrial Production and Capacity Utilization"),
            dict(day=date(2026, 11, 25), rid=27, name="New Residential Construction")]
    pages = {"Census": [(date(2026, 11, 18), "x New Residential Construction (Building Permits) November 18")],
             "BEA": [(date(2026, 11, 25), "GDP (Second Estimate) and Corporate Profits, 3rd Quarter 2026")],
             "Fed-G.17": [date(2026, 11, 17), date(2026, 12, 16)]}
    out = t.build(today=date(2026, 11, 20), fred_rows=rows, pages=pages, get=_fake_get)
    ip = [e["date"] for e in out["events"] if e["title"] == "Industrieproduktion"]
    st = [e["date"] for e in out["events"] if e["title"].startswith("Baubeginne")]
    assert ip == ["2026-11-17"] and st == ["2026-11-18"]
    gdp = next(e for e in out["events"] if "BIP" in e["title"])
    assert gdp["time"] == "14:30" and gdp["src"] == "bea.gov"


def test_termine_parser_census_bea_g17():
    from datetime import date
    t = _termine()
    cen = t.parse_census("<td>Advance Monthly Sales for Retail and Food Services</td><td>November 17, 2026</td>"
                         "<td>8:30 AM</td><td>October 2026</td><td>A202611170830 A202610</td>")
    assert cen[0][0] == date(2026, 11, 17) and "Advance Monthly Sales" in cen[0][1]
    bea = t.parse_bea("November 25 8:30 AM N ews Personal Income and Outlays, October 2026 "
                      "December 8 8:30 AM N ews U.S. International Trade in Goods and Services, October 2026 View",
                      date(2026, 11, 20))
    assert bea[0] == (date(2026, 11, 25), "Personal Income and Outlays, October 2026")
    assert bea[1][0] == date(2026, 12, 8)
    assert t.parse_g17("17-November-2026 December 2026 16-December-2026") == [date(2026, 11, 17), date(2026, 12, 16)]


def test_termine_ism_regel():
    from datetime import date
    t = _termine()
    assert t.ism_dates(date(2026, 12, 1), date(2026, 12, 31), 1) == [date(2026, 12, 1)]   # Di. 1.12.
    assert t.ism_dates(date(2026, 12, 1), date(2026, 12, 31), 3) == [date(2026, 12, 3)]
    assert t.ism_dates(date(2027, 1, 1), date(2027, 1, 31), 1) == [date(2027, 1, 4)]     # 1.1. Feiertag, dann Wochenende


def test_termine_werte_umrechnung():
    t = _termine()
    v = t.latest_values([("M/M", "X", "mom"), ("J/J", "X", "yoy"), ("Diff", "X", "diff_k")], get=_fake_get)
    assert v[0]["value"] == "+0,8 %" and v[0]["period"] == "Jun 2026"     # 129/128-1
    assert v[1]["value"] == "10,3 %"                                        # 129/117-1
    assert v[2]["value"] == "+1 Tsd."


def test_termine_notenbanken_vollstaendig_und_sortiert():
    from datetime import date
    t = _termine()
    assert {c[0] for c in t.CENTRAL_BANKS} == {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD"}
    for _ccy, bank, *_, dates in t.CENTRAL_BANKS:
        assert dates == sorted(dates), bank
    out = t.build(today=date(2026, 12, 7), fred_rows=[], pages={"Census": [], "BEA": [], "Fed-G.17": []}, get=_fake_get)
    cb = [e for e in out["events"] if e["kind"] == "cb"]
    assert any(e["ccy"] == "AUD" and e["date"] == "2026-12-08" and e["time"] == "04:30" for e in cb)  # 14:30 Sydney
    assert any(e["ccy"] == "USD" and e["time"] == "20:00" for e in cb)                                 # 14:00 New York
    assert len(out["next_cb"]) == 8


def test_termine_geschuetzte_leerzeichen():
    """&nbsp; zwischen Monat und Tag (kommt bei BoE/BoC vor) darf Termine nicht verschlucken."""
    from datetime import date
    t = _termine()
    bea = t.parse_bea("November&nbsp;25 8:30&nbsp;AM N ews Personal Income and Outlays, October 2026 View", date(2026, 11, 20))
    assert bea == [(date(2026, 11, 25), "Personal Income and Outlays, October 2026")]


def test_termine_ergebnis_oder_letzter_stand():
    """Je Termin eindeutig: Ergebnis (Termin vorbei, neuer Zeitraum da) oder letzter Stand (Termin kommt noch)."""
    from datetime import date
    t = _termine()
    # Welcher Zeitraum erscheint mit dem Termin?
    assert str(t.expected_period("retail", date(2026, 11, 17), "M").date()) == "2026-10-01"
    assert str(t.expected_period("jolts", date(2026, 12, 8), "M").date()) == "2026-10-01"
    assert str(t.expected_period("claims", date(2026, 11, 19), "W").date()) == "2026-11-14"   # Do. -> Sa. davor
    assert str(t.expected_period("claims", date(2026, 11, 25), "W").date()) == "2026-11-21"   # Mi. (Thanksgiving)
    assert str(t.expected_period("gdp", date(2026, 11, 25), "Q").date()) == "2026-07-01"      # Q3
    idx = pd.date_range("2025-01-01", "2026-09-01", freq="MS")                                  # Daten bis Sep
    get = lambda sid: pd.Series(np.arange(len(idx), dtype=float) + 100, index=idx)
    rows = [dict(day=date(2026, 11, 20), rid=91, name="Surveys of Consumers")]
    pages = {"Census": [(date(2026, 11, 17), "Advance Monthly Sales for Retail and Food Services"),
                        (date(2026, 11, 25), "Advance Report on Durable Goods")], "BEA": [], "Fed-G.17": []}
    out = t.build(today=date(2026, 11, 20), fred_rows=rows, pages=pages, get=get)
    ev = {e["title"]: e for e in out["events"]}
    assert ev["Einzelhandelsumsätze"]["vstate"] == "missing"            # vorbei, aber Okt fehlt noch
    assert ev["Auftragseingänge langlebige Güter"]["vstate"] == "before"
    assert ev["Auftragseingänge langlebige Güter"]["vnext"] == "Okt 2026"
    assert "Uni Michigan" in ev["Verbraucherstimmung Uni Michigan"]["vnote"]  # Grund statt leerer Zeile


# ---------- Pruefung 20.11. (Gesamt-Review) ----------
def test_json_ohne_nan():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
    import json
    import data_sources as ds
    s = ds.to_json({"a": float("nan"), "b": [np.float64(1.5), np.inf], "c": np.int64(3)})
    assert json.loads(s) == {"a": None, "b": [1.5, None], "c": 3}


def test_faktor_laufender_monat_zaehlt_nicht():
    """Kurse nur bis Monatsmitte: der laufende Monat darf keine Monatsrendite liefern."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
    import factors
    idx = pd.date_range("2026-01-01", "2026-11-13", freq="B")
    px = {c: pd.Series(np.linspace(1, 2, len(idx)), index=idx) for c in ("EUR", "GBP")}
    spot = pd.DataFrame({c: px[c].resample("ME").last() for c in px})
    spot["USD"] = 1.0
    sp = factors.complete_months(spot, px)
    assert sp.loc["2026-11-30", ["EUR", "GBP"]].isna().all()       # November unvollstaendig
    assert sp.loc["2026-10-31", ["EUR", "GBP"]].notna().all()
    full = {c: pd.Series(1.0, index=pd.date_range("2026-01-01", "2026-11-30", freq="D")) for c in px}
    assert factors.complete_months(spot, full).loc["2026-11-30", ["EUR", "GBP"]].notna().all()


def test_alfred_datenstand_am_monatsende_nicht_doppelt():
    import inspect
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
    import pipeline
    src = inspect.getsource(pipeline.realtime_features)
    assert "vint[-1] != today" in src


def test_termin_heute_morgens_noch_nicht_vorbei():
    """Lauf um 07:47: ein US-Termin um 14:30 desselben Tages ist noch nicht vorbei (nicht "fehlt bei FRED")."""
    from datetime import date
    t = _termine()
    widx = pd.date_range("2026-10-03", "2026-11-14", freq="W-SAT")              # Daten bis Woche 14.11.
    get = lambda sid: pd.Series(np.arange(len(widx), dtype=float) * 1000 + 200000, index=widx)
    rows = [dict(day=date(2026, 11, 25), rid=180, name="Unemployment Insurance Weekly Claims Report")]
    out = t.build(today=date(2026, 11, 25), fred_rows=rows, pages={"Census": [], "BEA": [], "Fed-G.17": []}, get=get)
    cl = next(e for e in out["events"] if e["title"].startswith("Erstanträge"))
    assert cl["vstate"] == "before" and cl["vnext"] == "Woche bis 21.11."


def test_werte_fuer_bestimmten_zeitraum():
    """upto: ein Termin zeigt die Zahl seines eigenen Zeitraums, nicht eine spaeter erschienene."""
    t = _termine()
    widx = pd.date_range("2026-10-03", "2026-11-28", freq="W-SAT")
    get = lambda sid: pd.Series(np.arange(len(widx), dtype=float) * 1000 + 200000, index=widx)
    v = t.latest_values([("Anträge", "ICSA", "k_persons")], get, upto=pd.Timestamp("2026-11-14"))
    assert v[0]["period"] == "Woche bis 14.11." and v[0]["prev_period"] == "Woche bis 07.11."


def test_faktor_gleichstand_wird_geteilt():
    """Gleiche Werte an der Grenze: kein zufaelliger Gewinner, sondern geteilter Platz; Summe long = 1, short = -1."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
    import factors
    sc = pd.DataFrame([[0.0, -0.375, -0.325, 0.125, -1.125, 0.125, 1.375, 1.875]],
                      columns=["USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD"], index=[pd.Timestamp("2016-05-31")])
    w = factors.ls_weights(sc).iloc[0]
    assert abs(w["GBP"] - 1 / 6) < 1e-12 and abs(w["CAD"] - 1 / 6) < 1e-12
    assert abs(w[w > 0].sum() - 1) < 1e-12 and abs(w[w < 0].sum() + 1) < 1e-12
    # Spaltenreihenfolge darf nichts mehr aendern
    w2 = factors.ls_weights(sc[sc.columns[::-1]]).iloc[0]
    assert (w2.reindex(w.index) - w).abs().max() < 1e-12


def test_52w_kein_blick_in_die_zukunft_und_abstand():
    """52-Wochen-Ereignisse nutzen nur die 260 Tage davor; Haeufungen werden auf 20 Handelstage Abstand reduziert."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml" / "research"))
    import hoch_tief_52w as W
    idx = pd.bdate_range("2000-01-03", periods=400)
    s = pd.Series(np.r_[np.linspace(1.0, 1.1, 300), np.linspace(1.1, 0.9, 100)], index=idx)
    ev = W.events(s)
    # Steigender Kurs: ab Tag 260 jeden Tag neues Hoch, gezaehlt nur alle 20 Tage
    nh = ev["new_high"]
    assert len(nh) > 0 and all((b - a).days >= 20 for a, b in zip(nh[:-1], nh[1:]))
    assert nh[0] >= idx[260]                       # vorher keine 260 Tage Historie
    # Zukunftswerte duerfen ein Ereignis nicht veraendern
    s2 = s.copy(); s2.iloc[-50:] = 5.0
    cut = idx[340]
    assert list(W.events(s)["new_high"][W.events(s)["new_high"] <= cut]) == list(W.events(s2)["new_high"][W.events(s2)["new_high"] <= cut])


def test_faktor_gleichstand_ueber_beide_grenzen_bleibt_ausgeglichen():
    """Gleichstand, der Long- und Short-Grenze zugleich beruehrt (7 Waehrungen, Raenge 3-5 gleich): ausgeglichen, netto 0."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
    import factors
    sc = pd.DataFrame([[1, 2, 3, 3, 3, 6, 7]], columns=["USD", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD"],
                      index=[pd.Timestamp("1990-01-31")])
    w = factors.ls_weights(sc).iloc[0]
    assert abs(w.sum()) < 1e-12
    assert abs(w[w > 0].sum() + w[w < 0].sum()) < 1e-12
    assert w["AUD"] == w["NZD"] > 0 and w["USD"] == w["JPY"] < 0


@pytest.mark.parametrize("mode", ["fred", "alfred"])
def test_kalibrierung_aendert_richtung_nicht_und_ist_nicht_schlechter(mode):
    """Kalibrierte P(steigt): gleiche Richtung wie die Roh-Ausgabe (bis auf Rundung bei genau 50 %) und im Test
    ab 2016 (Umrechnung nur mit Daten vor 2016) kein schlechteres Fehlermass als roh."""
    import json
    f = Path(__file__).resolve().parents[1] / "makro_ml" / "output" / f"data_{mode}.json"
    if not f.exists():
        pytest.skip("Pipeline-Ausgabe fehlt")
    d = json.loads(f.read_text())
    C = d.get("calibration") or {}
    if "test_brier_cal" not in C:
        pytest.skip("alte Ausgabe ohne Kalibrierung")
    assert C["test_brier_cal"] <= C["test_brier_raw"]
    assert all(v >= 0 for v in list(C["b_train"].values()) + list(C["b_live"].values()))  # nie Richtungsumkehr
    for m in d["models"]:
        assert 0 < m["prob"] < 1
        if abs(m["prob_raw"] - 0.5) > 0.002 and m["prob"] != 0.5:  # genau 0,5 = gerundet, keine Umkehr
            assert (m["prob"] > 0.5) == (m["prob_raw"] > 0.5), m
        # Audit 3 (F1, Vorab-Registrierung): Die Einordnung folgt der ANGEZEIGTEN, kalibrierten Wahrscheinlichkeit
        # (bisher der Roh-Ausgabe - das war der nachgewiesene Fehler F1)
        want = "Bullish" if m["prob"] >= 0.52 else "Bearish" if m["prob"] <= 0.48 else "Neutral"
        assert m["pred"] == want, m


def test_cockpit_ohne_javascript_fehler():
    """Die Seite muss in allen Reitern ohne JavaScript-Fehler laden (z. B. doppelt deklarierte Variable)."""
    import shutil
    import subprocess
    root = Path(__file__).resolve().parents[1] / "makro_ml"
    if not shutil.which("node") or not (root / "output" / "data_alfred.json").exists():
        pytest.skip("node oder Pipeline-Ausgabe fehlt")
    r = subprocess.run(["node", "pruefe_cockpit.js"], cwd=root, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout + r.stderr


def test_ezb_verlaengerung_aendert_fed_historie_nicht():
    """Live-Kurse: Fed-Werte bleiben exakt, neue Tage = letzter Fed-Wert x EZB-Veraenderung seit dem letzten Fed-Tag."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
    import data_sources as ds
    fed = pd.Series([1.10, 1.11, 1.12], index=pd.to_datetime(["2026-11-11", "2026-11-12", "2026-11-13"]))
    ecb = pd.Series([1.115, 1.13, 1.0], index=pd.to_datetime(["2026-11-13", "2026-11-16", "2026-11-20"]))
    out, last = ds.live_extend(fed, ecb)
    assert (out.loc[fed.index] == fed).all()
    assert abs(out["2026-11-16"] - 1.12 * 1.13 / 1.115) < 1e-12 and last == "2026-11-20"
    same, none = ds.live_extend(fed, ecb[ecb.index <= "2026-11-13"])   # keine neuen EZB-Tage -> unveraendert
    assert none is None and same.equals(fed)


def test_alfred_heutiger_stand_heisst_wie_letzte_veroeffentlichung(tmp_path, monkeypatch):
    """ALFRED benennt den heutigen Datenstand nach dem letzten Veroeffentlichungstag (z. B. 20261120 bei Abfrage am
    21.11.). Der heutige Stand darf dann nicht wegfallen (sonst Rueckfall auf das letzte Monatsende)."""
    import data_sources as ds
    monkeypatch.setattr(ds, "CACHE", tmp_path)

    def fake(url, tries=4):
        dates = url.split("vintage_date=")[1].split(",")
        cols = ["X_20261120" if d == "2026-11-21" else "X_" + d.replace("-", "") for d in dates]
        rows = ["observation_date," + ",".join(cols), "2026-09-01," + ",".join("1" for _ in cols),
                "2026-10-01," + ",".join("" if d == "2026-10-31" else "2" for d in dates)]
        return "\n".join(rows).encode()
    monkeypatch.setattr(ds, "_download", fake)
    monkeypatch.setattr(ds.time, "sleep", lambda s: None)
    V = ds.alfred_vintages("X", [pd.Timestamp("2026-10-31"), pd.Timestamp("2026-11-21")])
    assert list(V.columns) == ["2026-10-31", "2026-11-21"]
    assert V.loc["2026-10-01", "2026-11-21"] == 2          # Stand vom 20.11. (Oktober-Wert bekannt)
    assert pd.isna(V.loc["2026-10-01", "2026-10-31"])      # Monatsende davor: Oktober noch unbekannt


def test_ensemble_zaehlt_keine_angebrochene_woche():
    """Laeuft die Pipeline nicht freitags, ist der letzte Schritt (Freitag -> heute) keine volle Woche."""
    import pipeline as P
    idx = pd.DatetimeIndex(list(pd.date_range("2020-01-03", periods=60, freq="W-FRI")) + [pd.Timestamp("2021-02-23")])
    hst = pd.Series(0.6, index=idx)
    price = pd.Series(np.linspace(1.0, 1.5, len(idx)), index=idx)
    price.iloc[-1] = price.iloc[-2] * 0.5                     # Kurssturz am Dienstag darf nicht als Woche zaehlen
    out = P.ensemble_backtest([("A", hst)], price)
    alle = out["periods"]["2018–2021"]
    assert alle["weeks"] == 59 and alle["hit"] == 100.0


def test_bias_verlauf_ohne_zukunftsdatum():
    import json
    for mode in ("fred", "alfred"):
        f = Path(__file__).resolve().parents[1] / "makro_ml" / "output" / f"data_{mode}.json"
        if not f.exists():
            pytest.skip("Pipeline-Ausgabe fehlt")
        d = json.loads(f.read_text())
        tag = d["generated"][:10]
        assert all(max(h["d"]) <= tag for h in d["history"].values()), mode


def test_wochenraster_ohne_zukunftsdatum():
    """Lauf am Mittwoch: die laufende Woche heisst 'heute', nicht 'kommender Freitag'."""
    import pipeline as P
    price = pd.Series(1.0, index=pd.bdate_range("2026-01-01", "2026-11-18"))   # Kurse bis Mittwoch
    d = P.week_dates(price, pd.Timestamp("2026-11-18"))
    assert d[-1] == pd.Timestamp("2026-11-18") and d[-2] == pd.Timestamp("2026-11-13")
    d = P.week_dates(price[:"2026-11-13"], pd.Timestamp("2026-11-13"))            # Lauf am Freitag
    assert d[-1] == pd.Timestamp("2026-11-13") and d[-2] == pd.Timestamp("2026-11-06")


def test_geldmenge_fluss_rate_und_bruch():
    """12-Monats-Rate aus Flüssen (BoE-Methode) ignoriert Sprünge im Stand; Bruchzeitraum bleibt leer, nicht ersetzt."""
    import makro_daten as md
    idx = pd.date_range("2020-01-01", periods=30, freq="MS")
    stand = pd.Series(100 * 1.01 ** np.arange(30), index=idx)
    stand.iloc[20:] *= 1.5                                  # Neuabgrenzung: Stand springt um 50 %, ...
    fluss = stand.diff()
    fluss.iloc[20] = stand.iloc[19] * 0.01                  # ... der Fluss enthält nur das echte Wachstum (1 %)
    g = md.flow_growth(stand, fluss)
    assert g.index[0] == idx[12] and g.iloc[-1] == pytest.approx((1.01 ** 12 - 1) * 100, abs=1e-9)
    assert g.abs().max() < 13                               # kein Scheinwachstum von +50 %
    y = md.yoy(stand)
    b = md.ohne_bruch(y, "2021-09-01", "2022-08-01")
    assert b.loc["2021-09-01":"2022-08-01"].isna().all() and b.attrs["luecken"]
    rest = b.index[(b.index < "2021-09-01") | (b.index > "2022-08-01")]
    assert b[rest].equals(y[rest])


def test_makrodaten_struktur_und_plausibel():
    """makro.json: alle fuenf Grafiken, gueltige Daten, Realzins = Leitzins - Inflation, plausible Wertebereiche."""
    import json
    f = Path(__file__).resolve().parents[1] / "makro_ml" / "output" / "makro.json"
    if not f.exists():
        pytest.skip("makro_daten.py noch nicht gelaufen")
    d = json.loads(f.read_text())
    neu = ["retail", "sent", "ind", "trade", "credit", "lend"]
    assert set(d["charts"]) == {"infl", "core", "rate", "real", "yld", "spread", "curve", "bip", "gdp", "unr", "ca", "cmd", "debt",
                                "cape", "buffett", "geld", *neu}
    assert list(d["charts"])[-2:] == ["cape", "buffett"]           # Shiller-KGV und Buffett-Indikator am Ende
    assert list(d["charts"])[-9:-2] == [*neu, "geld"]              # Konjunktur-Grafiken und Geldmenge direkt davor
    ks = list(d["charts"])
    assert ks.index("bip") + 1 == ks.index("gdp")                  # BIP absolut direkt vor dem Wachstum
    # BIP (Weltbank): USA zum Wechselkurs = zur Kaufkraft (Bezugsland), über 25 Billionen $; Geldmenge je Land
    bu = d["charts"]["bip"]["series"]
    assert bu["USD_fx"]["v"][-1] == pytest.approx(bu["USD_ppp"]["v"][-1], rel=1e-6) and bu["USD_fx"]["v"][-1] > 25000
    g = d["charts"]["geld"]["series"]
    assert {"USD_M2", "EUR_M3", "GBP_M4", "CHF_M3", "CAD_B", "AUD_B", "JPY_M3", "NZD_M3", "CNY_M2", "DEU_M3",
            "JPY_M0", "JPY_M2", "JPY_B", "CNY_M0", "CNY_M1"} <= set(g)
    b = d["charts"]["buffett"]["series"]["USD"]                    # Gegenrechnung: Dotcom-Hoch 1. Q. 2000 rund 163 %
    assert dict(zip(b["d"], b["v"]))["2000-01"] == pytest.approx(162.6, abs=3)
    assert {c["id"] for c in d["countries"]} >= {"USD", "EUR", "CNY"}
    refs = {r["lab"].split(":")[0]: r["v"] for r in d["charts"]["cape"]["refs"]}
    assert refs["Rekord 12/1999"] == pytest.approx(44.2, abs=0.3) and refs["Hoch 09/1929"] == pytest.approx(32.6, abs=0.3)
    for k, ch in d["charts"].items():
        mind = {"cape": 1, "spread": 7, "curve": 7, "lend": 4, "bip": 18, "geld": 30, "ind": 10, "sent": 20, "trade": 20, "credit": 20}.get(k, 8)
        assert len(ch["series"]) >= mind, k   # CAPE: nur S&P 500; Kreditnachfrage: nur USA und Euroraum
        for cid, s in ch["series"].items():
            assert len(s["d"]) == len(s["v"]) and s["d"] == sorted(s["d"]), (k, cid)
            v = [x for x in s["v"] if x is not None]
            lim = {"infl": (-40, 300), "rate": (-2, 60), "real": (-300, 60), "yld": (-1.5, 25), "unr": (0, 30),
                   "core": (-15, 60), "spread": (-20, 20), "curve": (-8, 8), "gdp": (-30, 30), "ca": (-25, 25),
                   "debt": (0, 300), "cmd": (-100, 100000), "cape": (3, 60), "retail": (-60, 100), "sent": (85, 115),
                   "ind": (-60, 100), "trade": (-80, 400), "credit": (-20, 130), "lend": (-100, 100),
                   "buffett": (1, 400), "bip": (0, 80000), "geld": (-40, 250)}[k]
            assert lim[0] <= min(v) and max(v) <= lim[1], (k, cid, min(v), max(v))
    # Renditen: je Land die 10-J-Reihe, dazu 2/5/30 J wo verfuegbar
    y = d["charts"]["yld"]["series"]
    assert all(f"{c}_10" in y for c in ("USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD"))
    assert all(f"{c}_2" in y for c in ("USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD"))
    # Zinsdifferenz = Land minus USA gleicher Laufzeit; Zinskurve = 10 J minus 2 J (USA: dieselbe Quelle)
    sp, cu = d["charts"]["spread"]["series"], d["charts"]["curve"]["series"]
    for k_, a_, b_ in (("EUR_2", y["EUR_2"], y["USD_2"]), ("GBP_10", y["GBP_10"], y["USD_10"])):
        A, B_ = dict(zip(a_["d"], a_["v"])), dict(zip(b_["d"], b_["v"]))
        for dd, v in list(zip(sp[k_]["d"], sp[k_]["v"]))[-12:]:
            assert v == pytest.approx(A[dd] - B_[dd], abs=2e-3), (k_, dd)
    A, B_ = dict(zip(y["USD_10"]["d"], y["USD_10"]["v"])), dict(zip(y["USD_2"]["d"], y["USD_2"]["v"]))
    for dd, v in list(zip(cu["USD_10-2"]["d"], cu["USD_10-2"]["v"]))[-12:]:
        assert v == pytest.approx(A[dd] - B_[dd], abs=2e-3), dd
    # Rohstoffe: Veraenderung ggue. Vorjahr passt zum Preisniveau 12 Monate vorher
    cm = d["charts"]["cmd"]["series"]
    lv = dict(zip(cm["OIL_BRENT_lvl"]["d"], cm["OIL_BRENT_lvl"]["v"]))
    for dd, v in list(zip(cm["OIL_BRENT_yoy"]["d"], cm["OIL_BRENT_yoy"]["v"]))[-6:]:
        prev = f"{int(dd[:4]) - 1}{dd[4:]}"
        assert v == pytest.approx((lv[dd] / lv[prev] - 1) * 100, abs=0.01), dd
    infl, rate, real = (d["charts"][k]["series"]["USD"] for k in ("infl", "rate", "real"))
    i = dict(zip(infl["d"], infl["v"])); r = dict(zip(rate["d"], rate["v"]))
    for dd, v in list(zip(real["d"], real["v"]))[-24:]:
        assert v == pytest.approx(r[dd] - i[dd], abs=2e-3), dd


def test_makrodaten_monatswert_ein_wert_je_monat():
    import makro_daten as md
    s = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2026-01-05", "2026-01-31", "2026-02-15"]))
    m = md.monthly_end(s)
    assert list(m.index) == [pd.Timestamp("2026-01-01"), pd.Timestamp("2026-02-01")] and list(m) == [2.0, 3.0]


# --- Unternehmensbewertung (firmen.py) -------------------------------------------------------------
def _fact(start, end, val, filed, form="10-K"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form}


def _facts():
    """Kuenstliche SEC-Daten: GJ 2020 und 2021, GJ 2020 wird im Bericht 2021 korrigiert."""
    rev = [_fact("2020-01-01", "2020-12-31", 100e9, "2021-02-15"), _fact("2020-01-01", "2020-12-31", 105e9, "2022-02-15"),
           _fact("2021-01-01", "2021-12-31", 120e9, "2022-02-15"), _fact("2021-01-01", "2021-03-31", 30e9, "2021-05-01", "10-Q")]
    ni = [_fact("2020-01-01", "2020-12-31", 10e9, "2021-02-15"), _fact("2021-01-01", "2021-12-31", 12e9, "2022-02-15")]
    sh = [_fact("2020-01-01", "2020-12-31", 1e9, "2021-02-15"), _fact("2021-01-01", "2021-12-31", 1e9, "2022-02-15")]
    eq = [{"end": "2020-12-31", "val": 50e9, "filed": "2021-02-15", "form": "10-K"},
          {"end": "2021-12-31", "val": 60e9, "filed": "2022-02-15", "form": "10-K"}]
    u = lambda xs, unit="USD": {"units": {unit: xs}}  # noqa: E731
    return {"us-gaap": {"Revenues": u(rev), "NetIncomeLoss": u(ni),
                        "WeightedAverageNumberOfDilutedSharesOutstanding": u(sh, "shares"),
                        "StockholdersEquity": u(eq)}}


def test_firmen_jahreswerte_und_erstveroeffentlichung():
    import firmen
    d = firmen._annual(_facts(), ["Revenues"], instant=False)
    assert list(d.index.year) == [2020, 2021]                     # Quartalswert (10-Q, 3 Monate) ignoriert
    assert d.loc["2020-12-31", "val"] == 105e9                    # zuletzt korrigierter Wert fuer Jahresgrafik
    assert d.loc["2020-12-31", "val0"] == 100e9                   # Erstveroeffentlichung fuer Bewertung
    assert str(d.loc["2020-12-31", "filed0"].date()) == "2021-02-15"


def test_firmen_split_faktor():
    import firmen
    sp = pd.Series([4.0, 7.0], index=pd.to_datetime(["2020-08-31", "2014-06-09"]))
    assert firmen.split_factor(sp, pd.Timestamp("2013-01-01")) == 28.0
    assert firmen.split_factor(sp, pd.Timestamp("2018-01-01")) == 4.0
    assert firmen.split_factor(sp, pd.Timestamp("2021-01-01")) == 1.0
    assert firmen.split_factor(pd.Series(dtype=float), pd.Timestamp("2021-01-01")) == 1.0


def test_firmen_bewertung_ohne_blick_in_die_zukunft():
    import firmen
    f = {k: firmen._annual(_facts(), c, instant=False) for k, c in firmen.DUR.items()}
    fy = set(str(x.date()) for x in f["rev"].index)
    f.update({k: firmen._annual(_facts(), c, instant=True, fy_ends=fy) for k, c in firmen.INST.items()})
    f = {k: {"end": [str(x.date()) for x in d.index], "val": d["val"].tolist(), "filed": [str(x.date()) for x in d["filed"]],
             "val0": d["val0"].tolist(), "filed0": [str(x.date()) for x in d["filed0"]]} for k, d in f.items()}
    close = pd.Series(100.0, index=pd.date_range("2020-06-01", "2022-06-01", freq="MS"))
    m = firmen.compute(f, close, pd.Series(dtype=float))
    pe = dict(zip(m["pe"]["d"], m["pe"]["v"]))
    assert "2021-01" not in pe                                    # GJ 2020 erst ab 15.02.2021 bekannt
    assert pe["2021-02"] == pytest.approx(100 * 1e9 / 10e9)       # ab Februar: Gewinn GJ 2020
    assert pe["2022-01"] == pytest.approx(10.0)                    # GJ 2021 noch nicht veroeffentlicht
    assert pe["2022-02"] == pytest.approx(100 * 1e9 / 12e9, abs=1e-3)
    assert m["rev"]["v"] == [105.0, 120.0]                         # Jahresgrafik mit korrigiertem Wert
    assert m["rev_g"]["v"] == [pytest.approx(120 / 105 * 100 - 100, abs=1e-3)]
    assert m["nm"]["v"] == [pytest.approx(10 / 105 * 100, abs=1e-3), pytest.approx(10.0)]
    assert m["roe"]["v"] == [pytest.approx(20.0), pytest.approx(20.0)]


def test_firmen_ausgabe_struktur():
    out = Path(__file__).resolve().parents[1] / "makro_ml" / "output"
    if not (out / "firmen_index.json").exists():
        pytest.skip("firmen_index.json noch nicht erzeugt")
    import json
    idx = json.loads((out / "firmen_index.json").read_text())
    assert len(idx["firms"]) >= 450 and len(idx["metrics"]) >= 15
    ids = {m["id"] for m in idx["metrics"]}
    for c in sorted({f["c"] for f in idx["firms"]})[:5]:
        for rec in json.loads((out / "firmen" / f"{c}.json").read_text())["firms"]:
            assert set(rec["m"]) <= ids
            for s in rec["m"].values():
                if "m0" in s:                                    # Monatsreihe: Startmonat + Werte
                    assert len(s["m0"]) == 7 and s["v"][0] is not None and s["v"][-1] is not None
                else:
                    assert len(s["d"]) == len(s["v"]) and s["d"] == sorted(s["d"])


def test_firmen_kompaktformat():
    import firmen
    m = {"pe": {"d": ["2020-01", "2020-02", "2020-04", "2020-04"], "v": [10.123456, 11.0, 12.0, 13.0]},
         "rev": {"d": ["2019-12-31", "2020-12-31"], "v": [100.04999, 110.0]}, "eps": {"d": [], "v": []}}
    out = firmen.pack(m, {"pe": "monat", "rev": "jahr"})
    assert out["pe"] == {"m0": "2020-01", "v": [10.12, 11.0, None, 13.0]}   # Luecke Maerz, doppelter April -> letzter
    assert out["rev"] == {"d": ["2019-12-31", "2020-12-31"], "v": [100.0, 110.0]}
    assert "eps" not in out


# --- Kurscharts (kurse.py) ---------------------------------------------------------------------------
def test_kurse_kodierung_verlustfrei():
    import kurse
    s = pd.Series([np.nan, np.nan, 100.0, 101.25, np.nan, 99.99, 3500.5])
    e = kurse.encode(s, len(s))
    assert e["o"] == 2 and e["a"] == 10000
    assert kurse.decode(e) == [100.0, 101.25, 101.25, 99.99, 3500.5]   # Luecke mit letztem Kurs aufgefuellt
    assert kurse.encode(pd.Series([np.nan, np.nan]), 2) is None
    fein = kurse.encode(pd.Series([0.0985, 0.1012, 0.1250]), 3)          # alte, split-bereinigte Kurse
    assert fein["p"] == 5 and kurse.decode(fein) == [0.0985, 0.1012, 0.125]


def test_kurse_buendelung_intraday_ab_handelsbeginn():
    import kurse
    idx = pd.date_range("2026-11-24 09:30", "2026-11-24 15:59", freq="1min", tz="America/New_York")
    c = pd.DataFrame({"X": np.arange(len(idx), dtype=float)}, index=idx)
    h4 = kurse.bundle_intraday(c, 240)
    assert [t.strftime("%H:%M") for t in h4.index.tz_convert("America/New_York")] == ["09:30", "13:30"]
    assert h4["X"].tolist() == [239.0, float(len(idx) - 1)]        # letzter Kurs je Kerze
    m30 = kurse.bundle_intraday(c, 30)
    assert len(m30) == 13 and m30.index[1].tz_convert("America/New_York").strftime("%H:%M") == "10:00"


def test_kurse_buendelung_kalender():
    import kurse
    idx = pd.bdate_range("2025-01-02", "2026-12-31")
    c = pd.DataFrame({"X": np.arange(len(idx), dtype=float)}, index=idx)
    y = kurse.bundle_calendar(c, "Y")
    assert [str(t.date()) for t in y.index] == ["2025-01-02", "2026-01-01"] and y["X"].iloc[0] == idx.get_loc(pd.Timestamp("2025-12-31"))
    h = kurse.bundle_calendar(c, "6M")
    assert len(h) == 4 and str(h.index[1].date()) == "2025-07-01"
    w = kurse.bundle_calendar(c, "W")
    assert all(t.weekday() == 0 for t in w.index[1:])               # Woche beginnt am Montag


# --- Ausfall einer Quelle (z. B. Yahoo): letzter Stand bleibt, als veraltet markiert -------------------
def test_ausfall_mit_altem_stand_wird_veraltet(tmp_path):
    import pipeline
    (tmp_path / "firmen_index.json").write_text('{"generated": "2026-11-26T07:50Z"}')
    stale, failed = {}, []

    def yahoo_weg():
        raise ConnectionError("Yahoo nicht erreichbar")
    pipeline.run_soft("Unternehmen", "firmen", "firmen_index.json", yahoo_weg, stale, failed, out=tmp_path)
    assert failed == [] and stale["firmen"]["seit"] == "2026-11-26T07:50Z" and "Yahoo" in stale["firmen"]["grund"]
    pipeline.run_soft("Kurscharts", "kurse", "kurse_index.json", lambda: 1, stale, failed, out=tmp_path)
    assert failed == ["Kurscharts"]                                  # kein alter Stand -> echter Fehler
    stale2, failed2 = {}, []
    pipeline.run_soft("Unternehmen", "firmen", "firmen_index.json", lambda: 0, stale2, failed2, out=tmp_path)
    assert stale2 == {} and failed2 == []                            # Normalfall


def test_firmen_fcf_ohne_investitionen_leer():
    import firmen
    f = {k: firmen._annual(_facts(), c, instant=False) for k, c in firmen.DUR.items()}
    f = {k: {"end": [str(x.date()) for x in d.index], "val": d["val"].tolist(), "filed": [str(x.date()) for x in d["filed"]],
             "val0": d["val0"].tolist(), "filed0": [str(x.date()) for x in d["filed0"]]} for k, d in f.items()}
    f["ocf"] = {"end": ["2020-12-31", "2021-12-31"], "val": [20e9, 25e9], "filed": ["2021-02-15", "2022-02-15"],
                "val0": [20e9, 25e9], "filed0": ["2021-02-15", "2022-02-15"]}
    f["capex"] = {"end": ["2020-12-31"], "val": [5e9], "filed": ["2021-02-15"], "val0": [5e9], "filed0": ["2021-02-15"]}
    m = firmen.compute(f, pd.Series(100.0, index=pd.date_range("2021-01-01", "2022-06-01", freq="MS")), pd.Series(dtype=float))
    assert m["fcf"]["d"] == ["2020-12-31"] and m["fcf"]["v"] == [15.0]    # 2021 ohne Investitionen -> kein FCF statt 25


def test_firmen_richtiger_sec_posten():
    import firmen

    def fy(*rows):  # (Ende, Wert) -> Tabelle wie _annual
        d = pd.DataFrame([(pd.Timestamp(e), v, pd.Timestamp("2026-02-15"), v, pd.Timestamp("2026-02-15")) for e, v in rows],
                         columns=["end", "val", "filed", "val0", "filed0"]).set_index("end")
        return d
    leer = fy()
    # Bank ohne Umsatz-Summe: Zinsueberschuss + uebrige Ertraege, nicht nur Gebuehren
    rev = firmen._prefer(leer, leer, firmen._combine(fy(("2025-12-31", 6.9)), fy(("2025-12-31", 2.7))), fy(("2025-12-31", 1.7)))
    assert rev["val"].tolist() == [pytest.approx(9.6)]
    # Sachanlagen + separat gemeldete Bauinvestitionen; nur einer vorhanden -> dieser
    cx = firmen._add_opt(fy(("2024-12-31", 3.0), ("2025-12-31", 3.5)), fy(("2025-12-31", 8.5)))
    assert cx["val"].tolist() == [3.0, pytest.approx(12.0)]
    # Eigenkapital inkl. Anteil Dritter minus Anteil Dritter
    eq = firmen._prefer(leer, firmen._combine(fy(("2025-12-31", 126.5)), fy(("2025-12-31", 16.0)), -1))
    assert eq["val"].tolist() == [pytest.approx(110.5)]


def test_firmen_ersatzposten_investitionen(tmp_path, monkeypatch):
    import firmen

    def dur(val, end="2025-12-31"):
        return {"units": {"USD": [{"start": "2025-01-01", "end": end, "val": val, "filed": "2026-02-15", "form": "10-K"}]}}
    base = {"Revenues": dur(100e9), "NetIncomeLoss": dur(10e9), "NetCashProvidedByUsedInOperatingActivities": dur(20e9)}
    monkeypatch.setattr(firmen, "SEC_DIR", tmp_path)
    monkeypatch.setattr(firmen, "_report_capex", lambda *a: pd.DataFrame(columns=["val", "filed", "val0", "filed0"]))  # kein Netz
    # vollstaendige Ersatzzeile (sonstige Sachanlagen) wird uebernommen
    monkeypatch.setattr(firmen, "_facts", lambda cik: {"us-gaap": {**base, "PaymentsToAcquireOtherPropertyPlantAndEquipment": dur(4e9),
                                                                   "DepreciationDepletionAndAmortization": dur(5e9)}})
    assert firmen.fundamentals(1, refresh=True)["capex"]["val"] == [4e9]
    # offensichtlich unvollstaendig (unter 30 % der Abschreibungen) -> keine Angabe statt zu hohem Free Cashflow
    monkeypatch.setattr(firmen, "_facts", lambda cik: {"us-gaap": {**base, "PaymentsForCapitalImprovements": dur(0.05e9),
                                                                   "DepreciationDepletionAndAmortization": dur(0.45e9)}})
    assert firmen.fundamentals(2, refresh=True)["capex"]["val"] == []


def test_berichte_investitionszeile_eindeutig():
    import berichte

    def row(el, lab, v):
        return {"el": el, "label": lab, "vals": {"2025-12-31": v}}
    ab = row("us-gaap_NetCashProvidedByUsedInInvestingActivitiesAbstract", "Investing", None)
    ab["vals"] = {}
    tot = row("us-gaap_NetCashProvidedByUsedInInvestingActivities", "Net cash used", -1)
    # Weyerhaeuser-Fall: firmeneigener Posten + Aufforstung, Kauf von Waeldern zaehlt nicht
    cf = {"dates": ["2025-12-31"], "rows": [ab, row("wy_PaymentsForCapitalExpenditures", "Capital expenditures for property and equipment", -423e6),
                                          row("us-gaap_PaymentsForCapitalImprovements", "Capital expenditures for timberlands reforestation", -51e6),
                                          row("us-gaap_PaymentsToAcquireTimberlands", "Acquisition of timberlands (Note 4)", -469e6),
                                          row("us-gaap_PaymentsForProceedsFromOtherInvestingActivities", "Other", 2e6), tot,
                                          # zweiter Block (Tochterfirma) darf nicht mitgezaehlt werden
                                          ab, row("us-gaap_PaymentsToAcquirePropertyPlantAndEquipment", "Capital expenditures", -99e6), tot]}
    assert sum(r["vals"]["2025-12-31"] for r in berichte.capex_rows(cf)) == -474e6
    # NextEra-Fall: grosser unklarer Abfluss neben der Investitionszeile -> keine Angabe (None)
    cf2 = {"dates": ["2025-12-31"], "rows": [ab, row("nee_CapitalExpendituresOfFPL", "Capital expenditures of FPL", -8.7e9),
                                           row("nee_IndependentPowerInvestments", "Independent power and other investments of NEER", -15.3e9),
                                           tot]}
    assert berichte.capex_rows(cf2) is None


def test_berichte_tabelle_einlesen():
    import berichte
    h = """<table><tr><th class="tl"><div><strong>CASH FLOWS - USD ($)<br> $ in Millions</strong></div></th></tr>
    <tr><th class="th"><div>Dec. 31, 2025</div></th><th class="th"><div>Dec. 31, 2024</div></th></tr>
    <tr><td class="pl"><a onclick="Show.showAR( this, 'defref_us-gaap_PaymentsToAcquirePropertyPlantAndEquipment', window );">Capital expenditures</a></td>
    <td class="nump">(1,234)</td><td class="nump">$ 56</td></tr>
    <tr><td class="pl"><a onclick="Show.showAR( this, 'defref_us-gaap_EarningsPerShareDiluted', window );">Diluted EPS</a></td>
    <td class="nump">$ 6.70</td><td class="nump">$ 5.10</td></tr></table>"""
    t = berichte.parse_table(h)
    assert t["dates"] == ["2025-12-31", "2024-12-31"] and t["scale"] == 1e6
    assert t["rows"][0]["vals"] == {"2025-12-31": -1234e6, "2024-12-31": 56e6}
    assert t["rows"][1]["vals"]["2025-12-31"] == 6.70          # je Aktie: nicht mit Millionen multipliziert


def test_firmen_shiller_kgv_einzelaktie():
    import firmen
    years = list(range(2010, 2022))
    ser = lambda vals: {"end": [f"{y}-12-31" for y in years], "val": vals, "filed": [f"{y + 1}-02-15" for y in years],  # noqa: E731
                        "val0": vals, "filed0": [f"{y + 1}-02-15" for y in years]}
    eps = [float(i + 1) for i in range(len(years))]            # 1, 2, ..., 12 $ je Aktie
    f = {"rev": ser([100e9] * len(years)), "ni": ser([10e9] * len(years)), "eps": ser(eps), "shares": ser([1e9] * len(years))}
    close = pd.Series(100.0, index=pd.date_range("2019-01-01", "2023-06-01", freq="MS"))
    cpi = pd.Series(100.0, index=pd.date_range("2005-01-01", "2023-12-01", freq="MS"))   # ohne Inflation
    m = firmen.compute(f, close, pd.Series(dtype=float), cpi=cpi)
    cape = dict(zip(m["cape"]["d"], m["cape"]["v"]))
    assert "2020-01" not in cape                                  # erst 10 Jahre (2010-2019) ab 15.02.2020 bekannt
    assert cape["2020-02"] == pytest.approx(100 / 5.5, abs=1e-3)   # Mittel 1..10 = 5,5
    assert cape["2023-03"] == pytest.approx(100 / 7.5, abs=1e-3)   # 2012-2021: Mittel 3..12 = 7,5
    cpi2 = cpi.copy(); cpi2[cpi2.index >= "2015-01-01"] = 200.0    # Preise verdoppeln sich 2015
    m2 = firmen.compute(f, close, pd.Series(dtype=float), cpi=cpi2)
    real = [e * 2 for e in eps[:5]] + eps[5:10]                    # Gewinne vor 2015 in heutiger Kaufkraft doppelt
    assert dict(zip(m2["cape"]["d"], m2["cape"]["v"]))["2020-02"] == pytest.approx(100 / np.mean(real), abs=1e-3)


def test_firmen_letzte_12_monate():
    import firmen

    def f(s, e, v, filed, form):
        return {"start": s, "end": e, "val": v, "filed": filed, "form": form}
    facts = {"us-gaap": {"NetIncomeLoss": {"units": {"USD": [
        f("2024-01-01", "2024-12-31", 100.0, "2025-02-15", "10-K"),
        f("2024-01-01", "2024-03-31", 20.0, "2024-05-01", "10-Q"), f("2025-01-01", "2025-03-31", 30.0, "2025-05-01", "10-Q"),
        f("2024-01-01", "2024-06-30", 45.0, "2024-08-01", "10-Q"), f("2025-01-01", "2025-06-30", 70.0, "2025-08-01", "10-Q"),
        f("2025-04-01", "2025-06-30", 40.0, "2025-08-01", "10-Q"),              # Einzelquartal: kein Jahresbeginn -> ignoriert
        f("2025-01-01", "2025-12-31", 140.0, "2026-02-15", "10-K")]}}}}
    t = firmen._ttm(facts, ["NetIncomeLoss"])
    got = {str(e.date()): (v, str(fd.date())) for e, v, fd in zip(t.index, t["val"], t["filed"])}
    assert got["2025-03-31"] == (110.0, "2025-05-01")     # 100 + 30 - 20, bekannt ab Quartalsbericht
    assert got["2025-06-30"] == (125.0, "2025-08-01")     # 100 + 70 - 45
    assert got["2025-12-31"] == (140.0, "2026-02-15")     # Geschaeftsjahresende = Jahreswert
    assert "2024-03-31" not in got                        # ohne Vorjahres-Geschaeftsjahr nicht berechenbar


# --- Audit 2: Unternehmensbewertung (Schulden, Stichtage, Aktienzahl, Leerverkaeufe, Finanzierungssparte) -----------
def _ser(rows):
    """[(Ende, Wert, Einreichung)] -> Reihe im Format von firmen.fundamentals."""
    return {"end": [e for e, _, _ in rows], "val": [v for _, v, _ in rows], "filed": [fl for _, _, fl in rows],
            "val0": [v for _, v, _ in rows], "filed0": [fl for _, _, fl in rows]}



def test_firmen_gesamtgewinn_nur_mit_eps_probe_derselben_basis():
    import firmen

    def d(s, e, v, f="2026-02-20"):
        return {"start": s, "end": e, "val": v, "filed": f, "form": "10-K", "accn": "0000000001-" + f}

    def facts(pl, mi=(), nci=(), eps_d=(), sh_d=(), eps_b=(), sh_b=()):
        g = {"ProfitLoss": {"units": {"USD": list(pl)}}}
        if mi:
            g["MinorityInterest"] = {"units": {"USD": [{"end": e, "val": v, "filed": "2026-02-20", "form": "10-K"} for e, v in mi]}}
        if nci:
            g["NetIncomeLossAttributableToNoncontrollingInterest"] = {"units": {"USD": list(nci)}}
        for c, u, xs in (("EarningsPerShareDiluted", "USD/shares", eps_d), ("WeightedAverageNumberOfDilutedSharesOutstanding", "shares", sh_d),
                         ("EarningsPerShareBasic", "USD/shares", eps_b), ("WeightedAverageNumberOfSharesOutstandingBasic", "shares", sh_b)):
            if xs:
                g[c] = {"units": {u: list(xs)}}
        return {"us-gaap": g}
    kept = lambda f: [(x["start"], x["end"]) for x in firmen._parent_profitloss(f)["us-gaap"]["ProfitLoss"]["units"]["USD"]]  # noqa: E731
    y24, y25 = ("2024-01-01", "2024-12-31"), ("2025-01-01", "2025-12-31")
    pl = [d(*y24, 790e6), d(*y25, 826e6)]
    # VRSN-Fall: keine Minderheiten in diesen Jahren -> Gesamtgewinn zulaessig
    assert kept(facts(pl)) == [y24, y25]
    # Gewinnanteil Dritter fuer denselben Zeitraum gemeldet -> nie allein (dann gilt Gesamt - Anteil Dritter)
    assert kept(facts(pl, nci=[d(*y25, 5e6)])) == [y24]
    # ITW-Fall: Minderheitsanteil in der Bilanz, verwaesserte EPS x verwaesserte Aktien desselben Zeitraums bestaetigen
    mi = [("2024-12-31", 1e6), ("2025-12-31", 1e6)]
    ok = facts(pl, mi, eps_d=[d(*y24, 7.90), d(*y25, 8.26)], sh_d=[d(*y24, 100e6), d(*y25, 100e6)])
    assert kept(ok) == [y24, y25]
    # Basis gemischt (verwaesserte EPS, nur unverwaesserte Aktien) -> nicht bestaetigt
    mixed = facts(pl, mi, eps_d=[d(*y24, 7.90), d(*y25, 8.26)], sh_b=[d(*y24, 100e6), d(*y25, 100e6)])
    assert kept(mixed) == []
    # anderer Zeitraum (Aktienzahl nur fuer ein Quartal) -> nicht bestaetigt
    other = facts(pl, mi, eps_d=[d(*y25, 8.26)], sh_d=[d("2025-10-01", "2025-12-31", 100e6)])
    assert kept(other) == []
    # LYB-Fall: Minderheitsanteil, keine Aktienzahl -> kein Wert; Abweichung > 1 % -> kein Wert
    assert kept(facts(pl, mi, eps_d=[d(*y25, 8.26)])) == []
    assert kept(facts(pl, mi, eps_d=[d(*y25, 8.26)], sh_d=[d(*y25, 95e6)])) == []
    # 12 Monate entstehen nur aus bestaetigten Teilzeitraeumen
    q = [d("2025-01-01", "2025-09-30", 600e6, "2025-11-01"), d("2026-01-01", "2026-09-30", 650e6, "2026-11-01")]
    f12 = facts(pl + q, mi + [("2025-09-30", 1e6), ("2026-09-30", 1e6)],
                eps_d=[d(*y25, 8.26), d("2025-01-01", "2025-09-30", 6.00, "2025-11-01")],
                sh_d=[d(*y25, 100e6), d("2025-01-01", "2025-09-30", 100e6, "2025-11-01")])
    t = firmen._ttm(firmen._parent_profitloss(f12), ["ProfitLoss"])
    assert pd.Timestamp("2026-09-30") not in t.index          # YTD 2026 nicht bestaetigt -> kein 12-Monats-Wert



def _sec_facts(rows, mi=()):
    """[(Posten, Beginn, Ende, Wert, Einreichung, eingereicht)] -> companyfacts-Ausschnitt (10-K)."""
    unit = {"ProfitLoss": "USD", "EarningsPerShareDiluted": "USD/shares", "WeightedAverageNumberOfDilutedSharesOutstanding": "shares"}
    g = {}
    for c, st, en, v, accn, fl in rows:
        g.setdefault(c, {"units": {unit[c]: []}})["units"][unit[c]].append(
            {"start": st, "end": en, "val": v, "accn": accn, "filed": fl, "form": "10-K"})
    if mi:
        g["MinorityInterest"] = {"units": {"USD": [{"end": e, "val": v, "accn": "x", "filed": "2026-01-01", "form": "10-K"}
                                                    for e, v in mi]}}
    return {"us-gaap": g}


# Echte SEC-Angaben (companyfacts): Agilent (CIK 1090872) und ITW (CIK 49826) mit spaeteren Neudarstellungen
_AGILENT = [("ProfitLoss", "2012-11-01", "2013-10-31", 724e6, "0001090872-13-000029", "2013-12-19"),
            ("ProfitLoss", "2012-11-01", "2013-10-31", 724e6, "0001090872-14-000045", "2014-12-22"),
            ("ProfitLoss", "2012-11-01", "2013-10-31", 734e6, "0001090872-15-000051", "2015-12-21"),
            ("ProfitLoss", "2013-11-01", "2014-10-31", 504e6, "0001090872-14-000045", "2014-12-22"),
            ("ProfitLoss", "2013-11-01", "2014-10-31", 549e6, "0001090872-15-000051", "2015-12-21"),
            ("EarningsPerShareDiluted", "2012-11-01", "2013-10-31", 2.10, "0001090872-13-000029", "2013-12-19"),
            ("EarningsPerShareDiluted", "2012-11-01", "2013-10-31", 2.10, "0001090872-14-000045", "2014-12-22"),
            ("EarningsPerShareDiluted", "2012-11-01", "2013-10-31", 2.13, "0001090872-15-000051", "2015-12-21"),
            ("EarningsPerShareDiluted", "2013-11-01", "2014-10-31", 1.49, "0001090872-14-000045", "2014-12-22"),
            ("EarningsPerShareDiluted", "2013-11-01", "2014-10-31", 1.62, "0001090872-15-000051", "2015-12-21"),
            *[("WeightedAverageNumberOfDilutedSharesOutstanding", "2012-11-01", "2013-10-31", 345e6, a, f) for a, f in
              (("0001090872-13-000029", "2013-12-19"), ("0001090872-14-000045", "2014-12-22"), ("0001090872-15-000051", "2015-12-21"))],
            *[("WeightedAverageNumberOfDilutedSharesOutstanding", "2013-11-01", "2014-10-31", 338e6, a, f) for a, f in
              (("0001090872-14-000045", "2014-12-22"), ("0001090872-15-000051", "2015-12-21"))]]
_ITW = [("ProfitLoss", "2009-01-01", "2009-12-31", 947.009e6, "0000950123-10-017817", "2010-02-26"),
        ("ProfitLoss", "2009-01-01", "2009-12-31", 947.009e6, "0000950123-11-019620", "2011-02-28"),
        ("ProfitLoss", "2009-01-01", "2009-12-31", 972.697e6, "0001193125-12-067004", "2012-02-17"),
        ("ProfitLoss", "2010-01-01", "2010-12-31", 1527.193e6, "0000950123-11-019620", "2011-02-28"),
        ("ProfitLoss", "2010-01-01", "2010-12-31", 1502.952e6, "0001193125-12-067004", "2012-02-17"),
        ("ProfitLoss", "2010-01-01", "2010-12-31", 1503.0e6, "0000049826-13-000007", "2013-02-19"),
        ("EarningsPerShareDiluted", "2009-01-01", "2009-12-31", 1.89, "0000950123-11-019620", "2011-02-28"),
        ("EarningsPerShareDiluted", "2009-01-01", "2009-12-31", 1.94, "0001193125-12-067004", "2012-02-17"),
        ("EarningsPerShareDiluted", "2010-01-01", "2010-12-31", 3.03, "0000950123-11-019620", "2011-02-28"),
        ("EarningsPerShareDiluted", "2010-01-01", "2010-12-31", 2.99, "0001193125-12-067004", "2012-02-17"),
        ("EarningsPerShareDiluted", "2010-01-01", "2010-12-31", 2.99, "0000049826-13-000007", "2013-02-19"),
        ("WeightedAverageNumberOfDilutedSharesOutstanding", "2009-01-01", "2009-12-31", 501.921e6, "0000950123-11-019620", "2011-02-28"),
        ("WeightedAverageNumberOfDilutedSharesOutstanding", "2009-01-01", "2009-12-31", 501.921e6, "0001193125-12-067004", "2012-02-17"),
        ("WeightedAverageNumberOfDilutedSharesOutstanding", "2010-01-01", "2010-12-31", 503.35e6, "0000950123-11-019620", "2011-02-28"),
        ("WeightedAverageNumberOfDilutedSharesOutstanding", "2010-01-01", "2010-12-31", 503.35e6, "0001193125-12-067004", "2012-02-17")]


def test_firmen_gesamtgewinn_neudarstellung_aus_derselben_einreichung():
    import firmen
    # Agilent: Neudarstellungen 2013 (734 Mio.) und 2014 (549 Mio.) im Bericht 2015, bestaetigt durch EPS x Aktien
    # DESSELBEN Berichts (2,13 x 345 Mio.; 1,62 x 338 Mio.) -> Jahreswert = Neudarstellung, Erstveroeffentlichung bleibt
    a = firmen._annual(firmen._parent_profitloss(_sec_facts(_AGILENT, [("2013-10-31", 3e6), ("2014-10-31", 3e6)])),
                       ["ProfitLoss"], instant=False)
    assert a.loc[pd.Timestamp("2013-10-31"), "val"] == 734e6 and a.loc[pd.Timestamp("2013-10-31"), "val0"] == 724e6
    assert a.loc[pd.Timestamp("2014-10-31"), "val"] == 549e6 and a.loc[pd.Timestamp("2014-10-31"), "val0"] == 504e6
    # ITW: Neudarstellungen 2009 (972,7 Mio.) und 2010 (1.502,95 Mio.) im Bericht 2012 bestaetigt; der Bericht 2013
    # nennt fuer 2010 keine Aktienzahl -> nicht bestaetigbar, die bestaetigte Neudarstellung 2012 gilt
    i = firmen._annual(firmen._parent_profitloss(_sec_facts(_ITW, [("2009-12-31", 9.669e6), ("2010-12-31", 10.97e6)])),
                       ["ProfitLoss"], instant=False)
    assert i.loc[pd.Timestamp("2009-12-31"), "val"] == 972.697e6
    assert i.loc[pd.Timestamp("2010-12-31"), "val"] == 1502.952e6
    # Erstveroeffentlichung 2010 (1.527,2 Mio., Bericht 2011): EPS 3,03 x 503,35 Mio. desselben Berichts -> bestaetigt
    assert i.loc[pd.Timestamp("2010-12-31"), "val0"] == 1527.193e6


def test_firmen_gesamtgewinn_nie_eps_aus_anderer_einreichung():
    import firmen
    # Negativtest: Gewinn aus Bericht B, EPS und Aktienzahl nur aus Bericht A (gleicher Zeitraum, rechnerisch passend)
    # -> keine Kombination ueber Einreichungen hinweg, kein Wert
    rows = [("ProfitLoss", "2025-01-01", "2025-12-31", 826e6, "0000000001-26-000002", "2026-02-20"),
            ("EarningsPerShareDiluted", "2025-01-01", "2025-12-31", 8.26, "0000000001-26-000001", "2026-02-10"),
            ("WeightedAverageNumberOfDilutedSharesOutstanding", "2025-01-01", "2025-12-31", 100e6, "0000000001-26-000001", "2026-02-10")]
    out = firmen._parent_profitloss(_sec_facts(rows, [("2025-12-31", 1e6)]))
    assert out["us-gaap"]["ProfitLoss"]["units"]["USD"] == []
    # EPS aus derselben Einreichung, Aktienzahl aus einer anderen -> ebenfalls kein Wert
    rows2 = [rows[0], ("EarningsPerShareDiluted", "2025-01-01", "2025-12-31", 8.26, "0000000001-26-000002", "2026-02-20"), rows[2]]
    assert firmen._parent_profitloss(_sec_facts(rows2, [("2025-12-31", 1e6)]))["us-gaap"]["ProfitLoss"]["units"]["USD"] == []
    # Agilent-Fall mit altem Verfahren (Gewinn 2015 gegen EPS 2013): 734 Mio. vs 2,10 x 345 Mio. = 724,5 Mio. -> haette
    # die Neudarstellung verworfen; mit derselben Einreichung bleibt sie erhalten
    kept = firmen._parent_profitloss(_sec_facts(_AGILENT, [("2013-10-31", 3e6)]))["us-gaap"]["ProfitLoss"]["units"]["USD"]
    assert ("0001090872-15-000051", 734e6) in [(x["accn"], x["val"]) for x in kept]

def test_firmen_aktienzahl_nur_einheitenfehler_ersetzt():
    import firmen
    sh = pd.Series([1e9, 716.0, np.nan, 80e6, 2e9])
    ni = pd.Series([10e9, 8e9, 9e9, 10e6, 10e9])
    eps = pd.Series([10.0, 11.2, 12.5, 0.02, 10.0])
    out = firmen.checked_shares(sh, ni, eps)
    assert out[0] == 1e9 and out[4] == 2e9                    # passende bzw. nur doppelt so grosse Zahl bleibt
    assert out[1] == pytest.approx(8e9 / 11.2)                 # McDonald's-Fall: Einheit (Mio. statt Stueck) korrigiert
    assert np.isnan(out[2])                                    # fehlt -> bleibt leer, keine Ersatzzahl
    assert out[3] == 80e6                                      # TKO-Fall: EPS 0,02 zu ungenau -> nie ersetzt (nicht 500 Mio.)
    assert firmen.checked_shares(pd.Series([716.0]), pd.Series([8e9]), pd.Series([11.2]), single_class=False)[0] == 716.0


def test_firmen_aktienzahl_falsche_eps_ersetzt_nicht():
    """Halliburton 2021 (SEC-Zwischenspeicher, 12-Monats-Werte): EPS 3.519.996,66 bzw. 3.789.996,66 $ im 2. und 3. Quartal
    sind falsch skaliert - die richtige Aktienzahl (890 Mio.) darf nicht durch "41 Aktien" ersetzt werden (KGV 0,
    Dividendenrendite 19 Mio. % auf der Seite). Aktienzahl 0 gilt als nicht gemeldet."""
    import firmen
    sh = pd.Series([887e6, 889e6, 890e6, 894e6, 899e6, 903e6])
    ni = pd.Series([-2.9e9, -1.758e9, 1.45e8, 3.98e8, 1.457e9, 1.55e9])
    eps = pd.Series([-3.26, -1.99, 3519996.66, 3789996.66, 1.63, 1.74])
    out = firmen.checked_shares(sh, ni, eps)
    assert list(out) == list(sh)
    # durchgehend in Tausend gemeldet (CIK 820318): jede Ersatzzahl passt zu den Nachbarn -> alle korrigiert
    sh_k = pd.Series([60164.0, 61504.0, 63612.0, 64000.0])
    ni_k = pd.Series([36.7e6, 38.7e6, 82.7e6, 70e6])
    eps_k = pd.Series([0.61, 0.63, 1.30, 1.09])
    assert (firmen.checked_shares(sh_k, ni_k, eps_k) > 5e7).all()
    assert np.isnan(firmen.checked_shares(pd.Series([0.0, 1e9]), pd.Series([1e9, 1e9]), pd.Series([1.0, 1.0]))[0])
    # Einheitenfehler nur bei Faktor 1.000 / 1 Mio. / 1 Mrd. (Rest 1/3 bis 3): 480,2 "Mio." gegen 1,16 Mrd. -> ersetzt;
    # GE 2021 (umgekehrter Split, Faktor 120) und 40,7 Mio. gegen 155.000 (Faktor 263) -> gemeldete Zahl bleibt
    out = firmen.checked_shares(pd.Series([480.2, 1.105e9, 40.71e6]), pd.Series([7.32e8, -4.1e7, 8.0e5]), pd.Series([0.63, -4.44, 5.15]))
    assert out[0] == pytest.approx(7.32e8 / 0.63) and out[1] == 1.105e9 and out[2] == 40.71e6


def test_firmen_schulden_regeln_ohne_doppelzaehlung():
    import firmen
    d = firmen.debt_from_tags
    # AT&T 10-Q 30.09.2026 (0000732717-26-000372): DebtCurrent 9.483 + LongTermDebtAndCapitalLeaseObligations 150.144
    v, _, st, _ = d({"DebtCurrent": 9.483e9, "LongTermDebtAndCapitalLeaseObligations": 150.144e9}, True)
    assert st == "ok" and v == pytest.approx(159.627e9)
    # Gesamtposten nie neben seinen Teilen: LongTermDebt (100) = Noncurrent (90) + Current (10), dazu Kredite 5
    v, _, st, _ = d({"LongTermDebt": 100e9, "LongTermDebtNoncurrent": 90e9, "LongTermDebtCurrent": 10e9,
                     "ShortTermBorrowings": 5e9}, True)
    assert st == "ok" and v == pytest.approx(105e9)
    # DebtCurrent enthaelt faellige Teile und Kredite: nicht nochmals addieren
    v, _, st, _ = d({"DebtCurrent": 15e9, "LongTermDebtCurrent": 10e9, "ShortTermBorrowings": 5e9,
                     "LongTermDebtNoncurrent": 90e9}, True)
    assert st == "ok" and v == pytest.approx(105e9)
    # Commercial Paper ist Teil der kurzfristigen Kredite
    v, _, st, _ = d({"LongTermDebt": 100e9, "ShortTermBorrowings": 5e9, "CommercialPaper": 3e9}, True)
    assert st == "ok" and v == pytest.approx(105e9)
    # Identitaet verletzt -> unvollstaendig statt Summe
    assert d({"LongTermDebt": 100e9, "LongTermDebtNoncurrent": 90e9, "LongTermDebtCurrent": 20e9}, False)[2] == "unvollständig"
    # DebtCurrent kleiner als sein Teil -> unvollstaendig
    assert d({"DebtCurrent": 5e9, "ShortTermBorrowings": 10e9, "LongTermDebtNoncurrent": 50e9}, True)[2] == "unvollständig"
    # nur langfristig: ok, wenn nie kurzfristige Kredite gemeldet; sonst fehlt der kurzfristige Teil -> unvollstaendig
    assert d({"LongTermDebt": 100e9}, False)[:1] == (100e9,) and d({"LongTermDebt": 100e9}, False)[2] == "ok"
    assert d({"LongTermDebt": 100e9}, True)[2] == "unvollständig"
    # mehrdeutiger Posten ohne Bilanzbeleg, Gegenpruefung mit der Gesamtsumme, widerspruechliche Formeln
    assert d({"LongTermDebt": 100e9, "ShortTermBorrowings": 5e9, "NotesAndLoansPayable": 20e9}, True)[2] == "unvollständig"
    assert d({"LongTermDebt": 100e9, "ShortTermBorrowings": 5e9, "DebtLongtermAndShorttermCombinedAmount": 150e9}, True)[2] == "unvollständig"
    assert d({"DebtCurrent": 10e9, "LongTermDebtNoncurrent": 90e9, "LongTermDebtAndCapitalLeaseObligations": 120e9}, True)[2] == "unvollständig"
    # Devon 10-Q 30.09.2026: "Short-term debt" 822 Mio. als ShortTermBorrowings = LongTermDebtCurrent, beide in
    # LongTermDebt 10.636 enthalten -> nicht 11.458 (Doppelzaehlung), sondern unvollstaendig (Bilanz entscheidet)
    dvn = d({"ShortTermBorrowings": 822e6, "CommercialPaper": 0.0, "LongTermDebt": 10.636e9, "LongTermDebtNoncurrent": 9.814e9,
             "LongTermDebtCurrent": 822e6}, True)
    assert dvn[0] is None and dvn[2] == "unvollständig"
    # gar nichts gemeldet -> 'fehlt' (keine stille Null)
    assert d({}, False) == (None, "", "fehlt", "keine Schuldenposten gemeldet")


def _bs_row(el, label, v=None, d="2026-09-30"):
    return {"el": el, "label": label, "vals": {} if v is None else {d: v}}


def test_berichte_bilanz_schuldenzeilen_und_finanzierungssparte():
    import berichte
    # AT&T-Fall: eine Konzern-Bilanz, Leasing und Zinsen zaehlen nicht, Minderheiten getrennt
    bs = {"dates": ["2026-09-30"], "rows": [
        _bs_row("us-gaap_LiabilitiesCurrentAbstract", "Current Liabilities"),
        _bs_row("us-gaap_DebtCurrent", "Debt maturing within one year", 9.483e9),
        _bs_row("us-gaap_InterestPayableCurrent", "Accrued interest", 2e9),
        _bs_row("us-gaap_LiabilitiesCurrent", "Total current liabilities", 50e9),
        _bs_row("us-gaap_LongTermDebtAndCapitalLeaseObligations", "Long-Term Debt", 150.144e9),
        _bs_row("us-gaap_OperatingLeaseLiabilityNoncurrent", "Operating lease liabilities", 20e9),
        _bs_row("us-gaap_StockholdersEquityAbstract", "Stockholders' Equity"),
        _bs_row("us-gaap_MinorityInterest", "Noncontrolling interest", 15.98e9)]}
    b = berichte.bs_items(bs)
    assert b["sum"] == pytest.approx(159.627e9) and b["dup"] == [] and b["nci"] == 15.98e9 and b["nci_line"]
    # Devon-Fall: Passivseite ohne Kopfzeile "kurzfristige Verbindlichkeiten" -> kurzfristige Schuldenzeile zaehlt trotzdem
    dv = berichte.bs_items({"dates": ["2026-09-30"], "rows": [
        _bs_row("us-gaap_LiabilitiesAndStockholdersEquityAbstract", "LIABILITIES AND EQUITY"),
        _bs_row("us-gaap_ShortTermBorrowings", "Short-term debt", 822e6),
        _bs_row("us-gaap_LiabilitiesCurrent", "Total current liabilities", 6.849e9),
        _bs_row("us-gaap_LongTermDebtNoncurrent", "Long-term debt", 9.814e9),
        _bs_row("dvn_LeaseLiabilitiesNoncurrent", "Lease liabilities", 404e6),
        _bs_row("us-gaap_StockholdersEquityAbstract", "Stockholders' equity:")]})
    assert dv["sum"] == pytest.approx(10.636e9) and {x["sec"] for x in dv["lines"]} == {"offen", "lang"}
    # General-Motors-Fall: Schulden nur in Segmentbloecken (Automotive / GM Financial), dieselben Posten doppelt
    rows = [_bs_row("us-gaap_LiabilitiesAbstract", "Liabilities")]
    for seg, cur, lt in (("Automotive [Member]", 2.0e9, 13.799e9), ("GM Financial [Member]", 40.0e9, 72.944e9)):
        rows += [_bs_row("srt_ConsolidationItemsAxis", seg), _bs_row("us-gaap_LiabilitiesCurrentAbstract", "Current liabilities"),
                 _bs_row("us-gaap_DebtCurrent", "Short-term debt and current portion of long-term debt", cur),
                 _bs_row("us-gaap_LiabilitiesNoncurrentAbstract", "Non-current liabilities"),
                 _bs_row("us-gaap_LongTermDebtAndCapitalLeaseObligations", "Long-term debt", lt)]
    g = berichte.bs_items({"dates": ["2026-09-30"], "rows": rows})
    assert g["sum"] == pytest.approx(128.743e9)
    assert g["dup"] == ["us-gaap_DebtCurrent", "us-gaap_LongTermDebtAndCapitalLeaseObligations"]
    import firmen
    assert any(firmen.FIN_ARM.search(x) for x in g["groups"])                      # Finanzierungssparte erkannt
    assert not any(firmen.FIN_ARM.search(x) for x in ["Insurance and Other", "Railroad, Utilities and Energy"])  # Berkshire nicht



def test_berichte_bilanz_segmentbloecke_und_minderheiten():
    import berichte
    # CAT-Fall: Schulden nur in Segmentbloecken unterhalb der Bilanz (nach dem Eigenkapital), derselbe Posten in
    # zwei Gruppen -> Zeilen erkannt, Finanzierungssparte erkannt
    bs = {"dates": ["2026-09-30"], "rows": [
        _bs_row("us-gaap_LiabilitiesCurrent", "Total current liabilities", 40.666e9),
        _bs_row("us-gaap_StockholdersEquityIncludingPortionAttributableToNoncontrollingInterestAbstract", "Shareholders' equity"),
        _bs_row("us-gaap_MinorityInterest", "Noncontrolling interests", -1e6),
        _bs_row("srt_ProductOrServiceAxis", "Financial Products"),
        _bs_row("us-gaap_ShortTermBorrowingsAbstract", "Short-term borrowings:"),
        _bs_row("us-gaap_ShortTermBorrowings", "Short-term borrowings", 4.855e9),
        _bs_row("us-gaap_LongTermDebtCurrentAbstract", "Long-term debt due within one year:"),
        _bs_row("us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", "Long-term debt due within one year", 8.144e9),
        _bs_row("us-gaap_LongTermDebtNoncurrentAbstract", "Long-term debt due after one year:"),
        _bs_row("us-gaap_LongTermDebtAndCapitalLeaseObligations", "Long-term debt due after one year", 21.552e9),
        _bs_row("srt_ProductOrServiceAxis", "Sales of Machinery, Power & Energy"),
        _bs_row("us-gaap_LongTermDebtCurrentAbstract", "Long-term debt due within one year:"),
        _bs_row("us-gaap_LongTermDebtAndCapitalLeaseObligationsCurrent", "Long-term debt due within one year", 0.036e9),
        _bs_row("us-gaap_LongTermDebtNoncurrentAbstract", "Long-term debt due after one year:"),
        _bs_row("us-gaap_LongTermDebtAndCapitalLeaseObligations", "Long-term debt due after one year", 10.614e9)]}
    b = berichte.bs_items(bs)
    assert b["sum"] == pytest.approx(45.201e9) and b["debt_hint"]
    assert [x["sec"] for x in b["lines"]] == ["kurz", "kurz", "lang", "kurz", "lang"]
    assert "Financial Products" in b["groups"] and b["dup"]
    assert b["nci"] == -1e6
    # APA-Fall: die Summenzeile "Liabilities, noncontrolling interests, and equity" ist kein Minderheitsanteil
    bs2 = {"dates": ["2026-09-30"], "rows": [
        _bs_row("us-gaap_LiabilitiesAndStockholdersEquity", "LIABILITIES, NONCONTROLLING INTERESTS, AND EQUITY", 17.883e9),
        _bs_row("srt_ConsolidatedEntitiesAxis", "Noncontrolling Interest"),
        _bs_row("us-gaap_MinorityInterest", "Noncontrolling interest", 0.926e9)]}
    assert berichte.bs_items(bs2)["nci"] == 0.926e9
    bs3 = {"dates": ["2026-09-30"], "rows": [bs2["rows"][0]]}
    assert berichte.bs_items(bs3)["nci_line"] is False


def test_berichte_deckblatt_einheit_milliarden():
    import berichte
    # NVDA-Fall: Tabellenkopf "shares in Billions" -> 24,1 Mrd. Aktien, nicht 24,1
    h = _cover_html(["Jul. 26, 2026", "Aug. 21, 2026"], [
        ("dei_Security12bTitle", "Title", ["Common Stock", ""]),
        ("dei_TradingSymbol", "Symbol", ["NVDA", ""]),
        ("dei_EntityCommonStockSharesOutstanding", "Shares", ["", "24.1"])]).replace(
        "Cover - shares", "Cover - shares shares in Billions")
    c = berichte.parse_cover(h)
    assert c["classes"][0]["shares"] == pytest.approx(24.1e9) and c["date"] == "2026-08-21"

def _base(rows):
    cols = ["ni", "rev", "fcf", "eq", "div", "ebitda", "debt", "debt_st", "debt_g", "cash", "nci", "pref", "sec", "oplease",
            "shares", "eps", "filed"]
    df = pd.DataFrame([{**{c: np.nan for c in cols}, "debt_st": "ok", "debt_g": "", **r} for _, r in rows],
                      index=pd.DatetimeIndex([e for e, _ in rows]))
    df["filed"] = pd.to_datetime(df["filed"])
    return df


def _full(**kw):
    r = dict(ni=10e9, rev=100e9, fcf=8e9, eq=50e9, div=2e9, ebitda=20e9, debt=30e9, cash=5e9, nci=1e9, pref=0.0, sec=2e9,
             shares=1e9, eps=10.0)
    r.update(kw)
    return r


def _ctx(**kw):
    c = dict(splits=pd.Series(dtype=float), multi=False, finance_arm=False, cover_shares=1e9, cover_date="2026-10-20",
             yahoo_shares=None)
    c.update(kw)
    return c


def test_firmen_heutige_bewertung_gleicher_stichtag_ohne_auffuellen():
    import firmen
    base = _base([("2026-06-30", _full(filed="2026-08-01")),
                  ("2026-09-30", _full(ni=12e9, ebitda=np.nan, filed="2026-11-01"))])   # EBITDA zum 30.09. fehlt
    now, meta, mcap = firmen.now_values(base, _ctx(), 100.0, pd.Timestamp("2026-11-28"))
    assert mcap == pytest.approx(100e9)
    assert now["pe"] == pytest.approx(100e9 / 12e9) and meta["pe"]["d"] == "2026-09-30"
    # EV/EBITDA komplett vom 30.06. (alle Teile desselben Stichtags), nicht EBITDA 30.06. mit Schulden 30.09.
    assert meta["ev_ebitda"]["d"] == "2026-06-30" and meta["ev_ebitda"]["st"] == "ok"
    assert now["ev_ebitda"] == pytest.approx((100e9 + 30e9 + 1e9 + 0 - 5e9 - 2e9) / 20e9)
    # Schulden nicht eindeutig -> kein EV/EBITDA, Grund sichtbar
    b2 = _base([("2026-09-30", _full(debt=np.nan, debt_st="unvollständig", debt_g="Posten widersprechen sich", filed="2026-11-01"))])
    n2, m2, _ = firmen.now_values(b2, _ctx(), 100.0, pd.Timestamp("2026-11-28"))
    assert "ev_ebitda" not in n2 and m2["ev_ebitda"]["st"] == "nicht verfügbar" and "unvollständig" in m2["ev_ebitda"]["g"]
    # juengster vollstaendiger Stand > 190 Tage vor der juengsten Meldung -> veraltet; > 2 Jahre -> nicht verfuegbar
    b3 = _base([("2026-01-31", _full(filed="2026-03-01")), ("2026-09-30", _full(ebitda=np.nan, filed="2026-11-01"))])
    assert firmen.now_values(b3, _ctx(), 100.0, pd.Timestamp("2026-11-28"))[1]["ev_ebitda"]["st"] == "veraltet"
    b4 = _base([("2017-09-30", _full(filed="2017-11-01")), ("2026-09-30", _full(ebitda=np.nan, filed="2026-11-01"))])
    n4, m4, _ = firmen.now_values(b4, _ctx(), 100.0, pd.Timestamp("2026-11-28"))
    assert "ev_ebitda" not in n4 and m4["ev_ebitda"]["st"] == "nicht verfügbar"          # DVN-Fall (EBIT seit 2017 nicht gemeldet)
    # Konzern mit Finanzierungssparte: EV/EBITDA nicht vergleichbar (GM), uebrige Kennzahlen normal
    n5, m5, _ = firmen.now_values(base, _ctx(finance_arm=True, arm_groups=["Automotive", "GM Financial"]), 100.0, pd.Timestamp("2026-11-28"))
    assert "ev_ebitda" not in n5 and m5["ev_ebitda"]["st"] == "nicht vergleichbar" and "pe" in n5


def test_firmen_ev_bestandteil_keine_stille_null():
    import firmen
    f = {"b_nci": _ser([("2025-12-31", 3e9, "2026-02-15"), ("2026-06-30", 3.1e9, "2026-08-01")])}
    assert firmen._optional(f, "b_nci", pd.Timestamp("2026-06-30")) == (3.1e9, "gemeldet")
    assert firmen._optional(f, "b_nci", pd.Timestamp("2026-03-31"))[0] is None            # Luecke -> leer, nicht 0
    assert firmen._optional({}, "b_nci", pd.Timestamp("2026-03-31")) == (0.0, "nicht vorhanden")   # nie gemeldet -> 0


def test_firmen_aktienzahl_deckblatt_gueltigkeit():
    import firmen
    base = _base([("2026-09-30", _full(filed="2026-11-01"))])
    sp = pd.Series([2.0], index=pd.to_datetime(["2026-11-01"]))                          # 2:1-Split nach dem Deckblatt
    sh, m = firmen.shares_now(base, _ctx(splits=sp), pd.Timestamp("2026-11-28"))
    assert sh == 2e9 and m["st"] == "ok"
    assert firmen.shares_now(base, _ctx(), pd.Timestamp("2027-04-01"))[1]["st"] == "veraltet"       # > 135 Tage alt
    sh2, m2 = firmen.shares_now(base, _ctx(yahoo_shares=1.3e9), pd.Timestamp("2026-11-28"))
    assert sh2 == 1e9 and m2["st"] == "veraltet" and "Kapitalmaßnahme" in m2["g"]                  # Yahoo nur Ausloeser



def test_firmen_aktienzahl_deckblatt_widerspricht_gewinn_je_aktie():
    import firmen
    # ACN-Fall: Deckblatt 669 Mio., Gewinn / EPS desselben Berichts 617 Mio., Yahoo 591 Mio. -> nicht bestaetigt
    base = _base([("2026-08-31", _full(ni=8.367e9, eps=13.56, filed="2026-10-16"))])
    sh, m = firmen.shares_now(base, _ctx(cover_shares=668.7e6, cover_date="2026-10-02", yahoo_shares=591e6),
                              pd.Timestamp("2026-11-28"))
    assert sh is None and m["st"] == "nicht verfügbar" and "Gewinn ÷ EPS" in m["g"]
    now, meta, mcap = firmen.now_values(base, _ctx(cover_shares=668.7e6, cover_date="2026-10-02", yahoo_shares=591e6),
                                        241.84, pd.Timestamp("2026-11-28"))
    assert mcap is None and not now and meta["pe"]["st"] == "nicht verfügbar"
    # Deckblatt passt zu Gewinn / EPS (617 Mio.), nur Yahoo weicht ab -> Kapitalmassnahme danach moeglich: veraltet
    sh2, m2 = firmen.shares_now(base, _ctx(cover_shares=620e6, cover_date="2026-10-02", yahoo_shares=700e6),
                                pd.Timestamp("2026-11-28"))
    assert sh2 == 620e6 and m2["st"] == "veraltet"


def test_firmen_keine_null_schulden_bei_unzugeordneten_posten():
    import berichte
    import firmen
    # Schulden-Kopfzeile in der Bilanz, aber keine erkannte Schuldenzeile und keine SEC-Posten -> nicht 0, unvollstaendig
    bs = {"dates": ["2026-09-30"], "rows": [
        _bs_row("us-gaap_LiabilitiesCurrentAbstract", "Current liabilities"),
        _bs_row("us-gaap_ShortTermBorrowingsAbstract", "Short-term borrowings:"),
        _bs_row("us-gaap_AccountsPayableCurrent", "Accounts payable", 10e9),
        _bs_row("us-gaap_LiabilitiesCurrent", "Total current liabilities", 40e9)]}
    bsi = berichte.bs_items(bs)
    assert bsi["sum"] is None and bsi["debt_hint"]
    base = _base([("2026-09-30", _full(debt=np.nan, filed="2026-11-01"))])
    base["debt_st"] = "fehlt"
    out = firmen.apply_statement(base, {}, {"bs": bsi})
    assert pd.isna(out["debt"].iloc[-1]) and out["debt_st"].iloc[-1] == "unvollständig"
    # Bilanz ganz ohne Schuldenposten (z. B. ANET) -> 0 zulaessig
    bs0 = {"dates": ["2026-09-30"], "rows": [r for r in bs["rows"] if "Borrowings" not in r["el"]]}
    bsi0 = berichte.bs_items(bs0)
    assert not bsi0["debt_hint"]
    out0 = firmen.apply_statement(base, {}, {"bs": bsi0})
    assert out0["debt"].iloc[-1] == 0 and out0["debt_st"].iloc[-1] == "ok"

def test_firmen_mehrere_gattungen_nur_bestaetigt():
    import firmen
    # Berkshire 10-Q 30.09.2026 (Deckblatt 28.10.2026): 480.476 A x 1.500 + 1.403.805.594 B = 2.124.519.594 B-Aequivalente
    brk = 480476 * 1500 + 1403805594
    assert brk == 2124519594
    base = _base([("2025-12-31", _full(shares=2.157e9, filed="2026-02-28"))])           # Gewinn / EPS je B-Aktie (31,04)
    ctx = _ctx(multi=True, cover_shares=None, cover_date="2026-10-28",
               class_cands={"gehandelte Gattung": 1403805594.0, "alle Gattungen 1:1": 1404286070.0, "Gewinnanteil je Gattung": float(brk)})
    sh, m = firmen.shares_now(base, ctx, pd.Timestamp("2026-11-28"))
    assert sh == brk and m["st"] == "ok" and "Gewinnanteil" in m["g"]
    # keine Deckblatt-Variante trifft Gewinn / EPS -> nicht verfuegbar statt geraten
    ctx2 = dict(ctx, class_cands={"gehandelte Gattung": 1403805594.0, "alle Gattungen 1:1": 1404286070.0})
    sh2, m2 = firmen.shares_now(base, ctx2, pd.Timestamp("2026-11-28"))
    assert sh2 is None and m2["st"] == "nicht verfügbar"
    # TKO: Klasse B (116,2 Mio.) ohne Gewinnanteil -> gehandelte Gattung (72,4 Mio.), nicht 188,6 Mio.
    tko = _base([("2026-09-30", _full(shares=78e6, filed="2026-11-05"))])
    sh3, _ = firmen.shares_now(tko, _ctx(multi=True, cover_date="2026-10-30",
                                         class_cands={"gehandelte Gattung": 72440231.0, "alle Gattungen 1:1": 188598846.0}),
                               pd.Timestamp("2026-11-28"))
    assert sh3 == 72440231.0
    # GOOGL: 5.888 + 5.579 + 827 Mio. = 12.294 Mio. (gleicher Gewinn je Aktie in allen Gattungen)
    gg = _base([("2026-09-30", _full(shares=12.25e9, filed="2026-10-30"))])
    sh4, _ = firmen.shares_now(gg, _ctx(multi=True, cover_date="2026-10-21",
                                        class_cands={"gehandelte Gattung": 5.888e9, "alle Gattungen 1:1": 12.294e9}), pd.Timestamp("2026-11-28"))
    assert sh4 == pytest.approx(12.294e9)


def test_firmen_aktiengattungen_zuordnung():
    import firmen
    brk = {"classes": [{"symbol": "BRK.A", "shares": 480476.0, "member": "Common Class A [Member]"},
                       {"symbol": "BRK.B", "shares": 1403805594.0, "member": "Common Class B [Member]"}]}
    assert [c["symbol"] for c in firmen.economic_classes(brk)] == ["BRK.A", "BRK.B"]      # gehandelte Kleinst-Gattung zaehlt
    chtr = {"classes": [{"symbol": "CHTR", "shares": 114454220.0}, {"symbol": None, "shares": 1.0}]}
    assert len(firmen.economic_classes(chtr)) == 1 and firmen.traded_class(chtr, "CHTR") == 114454220.0
    assert firmen.traded_class(brk, "BRK-B") == 1403805594.0
    k = firmen.class_key
    assert k("Common Class B [Member]") == k("Equivalent Class B [Member]") == "b"
    assert k("Class B-1 common stock") == "b-1" and k("Common Stock") == k("Common stock") == "common" and k(None) is None


def test_berichte_eps_je_gattung():
    import berichte
    d = "2026-09-30"
    tab = {"dates": [d], "rows": [
        _bs_row("us-gaap_StatementClassOfStockAxis", "Class A common stock", d=d),
        _bs_row("us-gaap_EarningsPerShareBasic", "Basic", 12.34, d), _bs_row("us-gaap_EarningsPerShareDiluted", "Diluted", 12.32, d),
        _bs_row("us-gaap_StatementClassOfStockAxis", "Class C common stock", d=d),
        _bs_row("us-gaap_EarningsPerShareBasic", "Basic", 49.35, d), _bs_row("us-gaap_EarningsPerShareDiluted", "Diluted", 49.3, d)]}
    assert berichte.class_eps(tab, "2026-09-30") == {"blocks": {"Class A common stock": 12.32, "Class C common stock": 49.3}, "plain": None}
    plain = {"dates": [d], "rows": [_bs_row("us-gaap_EarningsPerShareDiluted", "Diluted", 10.81, d)]}
    assert berichte.class_eps(plain, "2026-09-28") == {"blocks": {}, "plain": 10.81}
    assert berichte.class_eps(plain, "2025-09-30") == {"blocks": {}, "plain": None}      # anderer Stichtag


def _cover_html(dates, rows):
    th = "".join(f'<th class="th"><div>{x}</div></th>' for x in dates)
    tr = "".join(f'<tr><td class="pl"><a onclick="Show.showAR( this, \'defref_{el}\', window );">{lab}</a></td>'
                 + "".join(f"<td>{c}</td>" for c in cells) + "</tr>" for el, lab, cells in rows)
    return f'<table><tr><th class="tl"><div><strong>Cover - shares</strong></div></th>{th}</tr>{tr}</table>'


def test_berichte_deckblatt_gattungen_und_stichtag():
    import berichte
    import firmen
    # Jahresbericht: Spalten Geschaeftsjahresende, Stichtag der Aktienzahl, Stichtag des Streubesitzes
    h = _cover_html(["Dec. 31, 2025", "Feb. 10, 2026", "Jun. 30, 2025"], [
        ("dei_EntityPublicFloat", "Public float", ["", "", "1,000,000"]),
        ("us-gaap_StatementClassOfStockAxis", "Common Class A [Member]", ["", "", ""]),
        ("dei_EntityCommonStockSharesOutstanding", "Shares", ["", "480,476", ""]),
        ("dei_Security12bTitle", "Title", ["Class A Common Stock", "", ""]),
        ("dei_TradingSymbol", "Symbol", ["BRK.A", "", ""]),
        ("us-gaap_StatementClassOfStockAxis", "Common Class B [Member]", ["", "", ""]),
        ("dei_EntityCommonStockSharesOutstanding", "Shares", ["", "1,403,805,594", ""]),
        ("dei_Security12bTitle", "Title", ["Class B Common Stock", "", ""]),
        ("dei_TradingSymbol", "Symbol", ["BRK.B", "", ""]),
        ("us-gaap_StatementClassOfStockAxis", "1.125% Senior Notes due 2027 [Member]", ["", "", ""]),
        ("dei_Security12bTitle", "Title", ["1.125% Senior Notes due 2027", "", ""]),
        ("dei_TradingSymbol", "Symbol", ["BRK27", "", ""])])
    c = berichte.parse_cover(h)
    assert c["date"] == "2026-02-10"                                       # nicht der Streubesitz-Stichtag
    assert [(x["symbol"], x["shares"], x["member"]) for x in c["classes"]] == [
        ("BRK.A", 480476.0, "Common Class A [Member]"), ("BRK.B", 1403805594.0, "Common Class B [Member]")]   # Anleihe ohne Aktien
    # Hershey-Fall: Titel/Symbol vor den Gattungsbloecken, Aktienzahl je Block -> der Reihe nach zugeordnet
    h2 = _cover_html(["Sep. 27, 2026", "Oct. 26, 2026"], [
        ("dei_Security12bTitle", "Title", ["Common Stock, one dollar par value", ""]),
        ("dei_TradingSymbol", "Symbol", ["HSY", ""]),
        ("us-gaap_StatementClassOfStockAxis", "Common Stock", ["", ""]),
        ("dei_EntityCommonStockSharesOutstanding", "Shares", ["", "146,366,875"]),
        ("us-gaap_StatementClassOfStockAxis", "Class B common stock", ["", ""]),
        ("dei_EntityCommonStockSharesOutstanding", "Shares", ["", "54,613,514"])])
    c2 = berichte.parse_cover(h2)
    assert c2["date"] == "2026-10-26"
    assert [(x["symbol"], x["shares"]) for x in c2["classes"]] == [("HSY", 146366875.0), (None, 54613514.0)]
    # A.-O.-Smith-Fall: Titel/Symbol vor den Bloecken, gehandelte Gattung ist aber der ZWEITE Block (Titel = dessen Name)
    h3 = _cover_html(["Sep. 30, 2026", "Oct. 27, 2026"], [
        ("dei_Security12bTitle", "Title", ["Common Stock (par value $1.00 per share)", ""]),
        ("dei_TradingSymbol", "Symbol", ["AOS", ""]),
        ("us-gaap_StatementClassOfStockAxis", "Class A Common Stock", ["", ""]),
        ("dei_EntityCommonStockSharesOutstanding", "Shares", ["", "25,860,239"]),
        ("us-gaap_StatementClassOfStockAxis", "Common Stock", ["", ""]),
        ("dei_EntityCommonStockSharesOutstanding", "Shares", ["", "108,468,717"])])
    c3 = berichte.parse_cover(h3)
    assert [(x["symbol"], x["shares"]) for x in c3["classes"]] == [(None, 25860239.0), ("AOS", 108468717.0)]
    assert firmen.traded_class(c3, "AOS") == 108468717.0
    # Nike-Fall als zwischengespeichertes Deckblatt (alte Zuordnung): wird beim Lesen korrigiert
    nke = {"date": "2026-09-28", "classes": [
        {"symbol": "NKE", "title": "Class B Common Stock", "shares": 281387752.0, "member": "Class A Common Stock"},
        {"symbol": None, "title": None, "shares": 1203921077.0, "member": "Class B Common Stock"}]}
    assert firmen.traded_class(berichte.fix_symbol_class(nke), "NKE") == 1203921077.0
    assert nke["classes"][0]["symbol"] is None
    # passt der Titel zur eigenen Gattung, bleibt alles wie es ist (BRK)
    assert berichte.fix_symbol_class(c)["classes"][1]["symbol"] == "BRK.B"


def test_firmen_short_quote_deckblatt_nenner():
    import firmen
    splits = pd.Series([4.0], index=pd.to_datetime(["2020-08-31"]))
    hist = [(pd.Timestamp("2019-12-20"), 100e6), (pd.Timestamp("2020-07-20"), 100e6)]     # vor dem 4:1-Split
    rows = [{"d": "2020-01-15", "q": 10e6, "dtc": 2.0}, {"d": "2020-08-31", "q": 10e6, "dtc": 1.0},
            {"d": "2021-06-15", "q": 30e6, "dtc": 5.5}]                                   # letzter: Deckblatt > 135 Tage alt
    short, dtc, meta = firmen.short_series(rows, hist, splits)
    assert short["d"] == ["2020-01-15", "2020-08-31"]                                      # zu alter Nenner -> kein Wert
    assert short["v"] == [pytest.approx(10.0), pytest.approx(10.0)]                        # 10 Mio. x 4 / (100 Mio. x 4); am Split-Tag noch vor dem Split
    assert meta["st"] == "ok" and dtc["v"] == [2.0, 1.0]
    # Kapitalmassnahme zwischen zwei Deckblaettern (+30 %): Stichtag dazwischen bekommt keinen Wert
    hist2 = [(pd.Timestamp("2021-01-20"), 400e6), (pd.Timestamp("2021-04-20"), 520e6)]
    assert firmen.short_series([{"d": "2021-03-15", "q": 10e6, "dtc": 1.0}], hist2, splits) is None
    # DVN-Fall: Nenner = juengstes Deckblatt (1.139,7 Mio. am 23.10.2026), nicht die Jahres-Aktienzahl (627 Mio.)
    dvn = firmen.short_series([{"d": "2026-11-13", "q": 25753104, "dtc": 1.98}],
                              [(pd.Timestamp("2026-07-22"), 1.1e9), (pd.Timestamp("2026-10-23"), 1139714310.0)], pd.Series(dtype=float))
    assert dvn[0]["v"][0] == pytest.approx(2.26, abs=0.005)
    # ohne Deckblatt-Daten: Quartals-Aktienzahl, ausdruecklich als Naeherung
    base = _base([("2020-03-31", _full(shares=400e6, filed="2020-05-01"))])
    s4 = firmen.short_series([{"d": "2020-01-15", "q": 10e6, "dtc": 2.0}], [], splits, base)
    assert s4[2]["st"] == "Näherung" and s4[0]["v"] == [pytest.approx(10.0)]


# Referenzwerte aus dem erzeugten Stand (nur, wenn der Stand die Referenz-Stichtage enthaelt)
def _firm(t):
    out = Path(__file__).resolve().parents[1] / "makro_ml" / "output"
    if not (out / "firmen_index.json").exists():
        pytest.skip("firmen_index.json noch nicht erzeugt")
    import json
    idx = json.loads((out / "firmen_index.json").read_text())
    f0 = next((x for x in idx["firms"] if x["t"] == t), None)
    if f0 is None:
        pytest.skip(f"{t} nicht im Stand")
    return next(x for x in json.loads((out / "firmen" / f"{f0['c']}.json").read_text())["firms"] if x["t"] == t)


def test_firmen_referenzen_aus_dem_stand():
    a = _firm("AAPL")
    if "meta" not in a:
        pytest.skip("Stand vor Audit 2")
    y, mo = map(int, a["m"]["pe"]["m0"].split("-"))
    pe = {}
    for v in a["m"]["pe"]["v"]:
        pe[f"{y}-{mo:02d}"] = v
        y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    assert pe["2025-09"] == pytest.approx(38.34, abs=0.01) and pe["2025-10"] == pytest.approx(36.22, abs=0.01)
    assert pe["2026-02"] == pytest.approx(33.22, abs=0.01)
    t = _firm("T")["meta"]["ev_ebitda"]
    if t.get("d") == "2026-09-30":
        assert t["teile"]["Finanzschulden"] == pytest.approx(159.627e9, rel=5e-4)
    k = _firm("KO")["meta"]["ev_ebitda"]
    if k.get("d") == "2026-10-02":
        assert k["teile"]["Finanzschulden"] == pytest.approx(41.619e9, rel=5e-4)
    gm = _firm("GM")
    assert "ev_ebitda" not in gm["now"] and gm["meta"]["ev_ebitda"]["st"] == "nicht vergleichbar"
    b = _firm("BRK.B")
    if b["meta"]["shares"].get("d") == "2026-10-28":
        assert b["mcap"] * 1e9 / b["px"] == pytest.approx(2124519594, rel=5e-4)
    # nirgends ein heutiger Wert ohne Status, nie "ok" mit fehlendem Bestandteil
    for tk in ("AAPL", "T", "KO", "GM", "BRK.B", "DVN"):
        r = _firm(tk)
        assert set(r["now"]) <= set(r["meta"])


# --- Fairer Wert (KGV x EPS, Graham-Formel, Graham-Zahl) ---------------------------------------------
def _fv_base():
    """Quartalsbasis: Gewinn 12 Monate 10 je Aktie (100 Aktien), Buchwert 40 je Aktie, eingereicht 15.02. jedes Jahr."""
    idx = pd.to_datetime([f"{y}-12-31" for y in range(2010, 2026)])
    return pd.DataFrame({"ni": 1000.0, "eq": 4000.0, "shares": 100.0,
                         "filed": pd.to_datetime([f"{y + 1}-02-15" for y in range(2010, 2026)])}, index=idx)


def test_fair_value_formeln_und_kein_vorgriff():
    import firmen
    base = _fv_base()
    close = pd.Series(200.0, index=pd.date_range("2011-01-01", "2026-12-01", freq="MS"))   # KGV immer 20
    fy = pd.DataFrame({"eps": [10.0 * 1.1 ** i for i in range(16)],
                       "filed": base["filed"].values}, index=base.index)
    aaa = pd.Series(5.5, index=pd.date_range("2000-01-01", "2026-12-01", freq="MS"))
    fv = firmen.fair_value(base, close, fy, aaa)
    # Januar 2011: erster Bericht erst am 15.02.2011 eingereicht -> noch kein Wert (kein Vorgriff)
    assert pd.Timestamp("2011-01-01") not in fv["gz"] and pd.Timestamp("2011-02-01") in fv["gz"]
    # Graham-Zahl = Wurzel(22,5 x 10 x 40) = 94,87
    assert fv["gz"][pd.Timestamp("2020-06-01")] == pytest.approx((22.5 * 10 * 40) ** 0.5)
    # Ziel-KGV erst nach 36 Monatswerten; dann 10 x Median 20 = 200
    assert pd.Timestamp("2013-12-01") not in fv["kgv"]
    assert fv["kgv"][pd.Timestamp("2014-01-01")] == pytest.approx(200.0)
    # Graham-Formel: Wachstum 10 %/J (5 Jahre), Y = 5,5 -> 10 x (8,5 + 20) x 4,4 / 5,5 = 228
    assert fv["gf"][pd.Timestamp("2020-06-01")] == pytest.approx(10 * (8.5 + 2 * 10.0) * 4.4 / 5.5, rel=1e-3)
    # vor 6 veroeffentlichten Jahreswerten kein Wachstum -> keine Graham-Formel
    assert pd.Timestamp("2015-06-01") not in fv["gf"] and pd.Timestamp("2016-03-01") in fv["gf"]
    assert fv["info"]["monat"] == "2026-12" and fv["info"]["n_pe"] == 120


def test_fair_value_verlust_und_negatives_eigenkapital():
    import firmen
    base = _fv_base()
    base.loc[base.index[-1], "ni"] = -500.0
    base.loc[base.index[-2], "eq"] = -100.0
    close = pd.Series(200.0, index=pd.date_range("2011-01-01", "2026-12-01", freq="MS"))
    fv = firmen.fair_value(base, close, pd.DataFrame(columns=["eps", "filed"]), None)
    assert pd.Timestamp("2026-06-01") not in fv["kgv"] and pd.Timestamp("2026-06-01") not in fv["gz"]   # Verlust
    assert pd.Timestamp("2025-06-01") in fv["kgv"] and pd.Timestamp("2025-06-01") not in fv["gz"]       # EK negativ
    assert fv["gf"] == {}                                                                              # ohne Zins/Wachstum
    val, info = firmen.fair_now(fv, 200.0, 12.0)
    assert info["eps"] == -5.0 and set(val) == {"kgv"}           # Verlust heute: nur Kursziel mit erwartetem Gewinn
    assert val["kgv"]["v"] == pytest.approx(12.0 * 20.0)
    assert firmen.fair_now(fv, 200.0, None)[0] == {}             # ohne Schaetzung: kein Wert


def test_eps_wachstum_begrenzt_und_nur_veroeffentlicht():
    import firmen
    d = pd.to_datetime([f"{y}-12-31" for y in range(2015, 2022)])
    fy = pd.DataFrame({"eps": [1.0, 1.2, 1.5, 2.0, 3.0, 4.0, 8.0], "filed": d + pd.Timedelta(days=50)}, index=d)
    assert firmen.eps_growth(fy, 4) is None                           # erst 5 Jahreswerte veroeffentlicht
    assert firmen.eps_growth(fy, 5) == pytest.approx(15.0)            # 4^(1/5)-1 = 32 % -> Obergrenze 15 %
    fy2 = fy.copy(); fy2["eps"] = [2.0, 1.9, 1.8, 1.7, 1.6, 1.5, 1.4]
    assert firmen.eps_growth(fy2, 5) == 0.0                           # Rueckgang -> Untergrenze 0 %
    fy3 = fy.copy(); fy3.iloc[1, 0] = -0.5
    assert firmen.eps_growth(fy3, 6) is None                          # Startjahr mit Verlust
    fy4 = fy.copy(); fy4.iloc[0, 0] = 2.0
    assert firmen.eps_growth(fy4, 5) == pytest.approx(((4.0 / 2.0) ** (1 / 5) - 1) * 100, rel=1e-3)


def test_fair_now_analystenschaetzung_und_abstand():
    import firmen
    fv = {"px": {pd.Timestamp("2026-11-01"): 280.0, pd.Timestamp("2026-12-01"): 300.0}, "kgv": {}, "gf": {}, "gz": {},
          "info": {"eps": 10.0, "bv": 40.0, "zk": 20.0, "n_pe": 120, "stand": "2026-09-30", "monat": "2026-12",
                   "g_now": 5.0, "y_now": 5.0}}
    val, _ = firmen.fair_now(fv, 300.0, 12.0)
    assert val["kgv"]["v"] == pytest.approx(240.0) and val["kgv"]["abst"] == pytest.approx(25.0)
    assert "Analysten" in val["kgv"]["how"]
    assert val["gf"]["v"] == pytest.approx(10 * (8.5 + 10) * 4.4 / 5)
    assert val["gz"]["v"] == pytest.approx((22.5 * 10 * 40) ** 0.5)
    val2, _ = firmen.fair_now(fv, 300.0, None)                        # ohne Schaetzung: Gewinn 12 Monate
    assert val2["kgv"]["v"] == pytest.approx(200.0) and "keine Analystenschätzung" in val2["kgv"]["how"]
    assert val["kgv12"]["v"] == pytest.approx(200.0) and val["kgv12"]["abst"] == pytest.approx(50.0)
    # heutige Kennzahlen des Cockpits (KGV, KBV mit Status ok) haben Vorrang: Gewinn je Aktie = Kurs / KGV
    val4, info4 = firmen.fair_now(fv, 300.0, None, {"pe": 25.0, "pb": 6.0, "d": "2026-10-31"})
    assert info4["eps"] == pytest.approx(12.0) and info4["bv"] == pytest.approx(50.0) and info4["stand"] == "2026-10-31"
    assert val4["kgv12"]["v"] == pytest.approx(240.0) and val4["gz"]["v"] == pytest.approx((22.5 * 12 * 50) ** 0.5)
    # Bewertungsbasis nicht fuer den letzten Kursmonat vollstaendig: ohne heutige Kennzahlen kein Wert
    fv["px"][pd.Timestamp("2027-01-01")] = 310.0
    val3, info3 = firmen.fair_now(fv, 310.0, 12.0)
    assert val3 == {} and info3["alt"] is True and "alt" not in fv["info"]
    # ... mit heutigen Kennzahlen: Graham ja, KGV-Methoden nein (keine aktuelle KGV-Historie)
    val5, _ = firmen.fair_now(fv, 310.0, 12.0, {"pe": 31.0, "pb": 6.2})
    assert set(val5) == {"gf", "gz"}


def test_fair_value_kgv_ohne_obergrenze_mit_hinweis():
    import firmen
    base = _fv_base()
    # Kurs 1.000 bei Gewinn 10 je Aktie = KGV 100 bis Ende 2019, danach Kurs 200 = KGV 20
    close = pd.Series(1000.0, index=pd.date_range("2011-01-01", "2026-12-01", freq="MS"))
    close[close.index >= "2020-01-01"] = 200.0
    fv = firmen.fair_value(base, close, pd.DataFrame(columns=["eps", "filed"]), None)
    assert fv["kgv"][pd.Timestamp("2014-01-01")] == pytest.approx(1000.0)   # KGV 100 zaehlt mit (keine Obergrenze)
    assert fv["info"]["zk"] == pytest.approx(20.0) and fv["info"]["n_pe"] == 120   # 2017-2026: 36 x 100, 84 x 20
    val, _ = firmen.fair_now(fv, 200.0, None)
    assert "Achtung" not in val["kgv12"]["how"]
    close[:] = 1000.0                                                      # immer KGV 100 -> Hinweis
    val2, _ = firmen.fair_now(firmen.fair_value(base, close, pd.DataFrame(columns=["eps", "filed"]), None), 1000.0, None)
    assert "Achtung: Ziel-KGV über 60" in val2["kgv12"]["how"] and "Achtung" in val2["kgv"]["how"]


def test_piotroski_wie_gurufocus_beispiel_nvda():
    """F-Score mit den SEC-Zahlen von NVIDIA (Mio. $, Quartal bis 25.10.2026): alle Einzelwerte wie bei GuruFocus
    (ROA 1,4040 / 1,0332, Verschuldung 38.148 / 263.977 gegen 9.482 / 126.951,2, Current Ratio 4,0837 / 4,4676,
    Aktien 24.186 / 24.483, Bruttomarge 0,7492 / 0,7005, Umschlag 2,2452 / 1,9491) -> Fragen 1,2,3,7,8,9 = 1, 4,5,6 = 0 = 6."""
    import firmen
    q = pd.DatetimeIndex(["2024-10-27", "2025-01-26", "2025-04-27", "2025-07-27", "2025-10-26", "2026-01-25", "2026-04-26",
                          "2026-07-26", "2026-10-25"])
    S = lambda *v: pd.Series(v, index=q, dtype=float)  # noqa: E731
    na4 = [np.nan] * 4
    fs = firmen.piotroski(ni=S(*na4, 99198, np.nan, np.nan, np.nan, 226257), ocf=S(*na4, 83159, np.nan, np.nan, np.nan, 158863),
                          rev=S(*na4, 187142, np.nan, np.nan, np.nan, 361808), gross=S(*na4, 131093, np.nan, np.nan, np.nan, 271069),
                          assets=S(96013, 111601, 125254, 140740, 161148, 206803, 259474, 320272, 372188),
                          ca=S(*na4, 116492, np.nan, np.nan, np.nan, 221994), cl=S(*na4, 26075, np.nan, np.nan, np.nan, 54361),
                          ltd=S(*na4, 7468 + 2014, np.nan, np.nan, np.nan, 32371 + 5777),
                          shares=S(*na4, 24483, np.nan, np.nan, np.nan, 24186))
    r = fs[-1]
    assert r["d"] == "2026-10-25" and r["d_v"] == "2025-10-26"
    assert r["q"] == [1, 1, 1, 0, 0, 0, 1, 1, 1] and r["s"] == 6 and r["n"] == 9
    x = r["x"]
    assert x["avg_a"] == pytest.approx(263977.0) and x["avg_a_v"] == pytest.approx(126951.2)
    assert x["lev"] == pytest.approx(0.14451259) and x["lev_v"] == pytest.approx(0.07469012)
    assert x["roa_v"] == pytest.approx(1.03317259) and x["cr"] == pytest.approx(4.08369971) and x["cr_v"] == pytest.approx(4.4675743)
    assert x["gm_v"] == pytest.approx(0.70050015) and x["at_v"] == pytest.approx(1.94913189)


def test_piotroski_fehlende_posten_zaehlen_nicht():
    """Bank ohne Umlaufvermoegen und Bruttogewinn: Fragen 6 und 8 leer, n = 7; ohne Vorjahresquartal kein Wert."""
    import firmen
    q = pd.DatetimeIndex(["2022-12-31", "2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31", "2024-03-31", "2024-06-30",
                          "2024-09-30", "2024-12-31"])
    S = lambda *v: pd.Series(v, index=q, dtype=float)  # noqa: E731
    e = pd.Series(dtype=float)
    fs = firmen.piotroski(ni=S(*[np.nan] * 4, 8, np.nan, np.nan, np.nan, -2), ocf=S(*[np.nan] * 8, 1),
                          rev=S(*[np.nan] * 4, 50, np.nan, np.nan, np.nan, 60), gross=e, assets=S(*[100] * 9), ca=e, cl=e,
                          ltd=S(*[np.nan] * 4, 10, np.nan, np.nan, np.nan, 9), shares=S(*[np.nan] * 4, 2, np.nan, np.nan, np.nan, 2))
    r = fs[-1]
    assert r["n"] == 7 and r["q"][5] is None and r["q"][7] is None
    assert r["q"][0] == 0 and r["q"][1] == 1 and r["q"][2] == 0 and r["q"][3] == 1 and r["q"][4] == 1 and r["q"][6] == 1 and r["q"][8] == 1
    one = pd.Series([1.0], index=q[-1:])
    assert firmen.piotroski(one, one, one, one, one, one, one, one, one) == []


def test_analystenschaetzung_tabelle_vor_forward_eps():
    """Erwarteter Gewinn: Yahoos Schaetzungstabelle (+1y) hat Vorrang vor dem teils veralteten Feld forwardEps (TPL nach
    dem Split 3:1: 10,71 statt 73,12); forwardEps nur, wenn die Tabelle fehlt."""
    import firmen
    assert firmen._fwd_pick(10.71, 73.12) == (10.71, "Schätzungstabelle +1y")
    assert firmen._fwd_pick(None, 4.76) == (4.76, "forwardEps")
    assert firmen._fwd_pick(float("nan"), 4.76) == (4.76, "forwardEps")
    assert firmen._fwd_pick(None, None) == (None, None)


def test_altman_z_wie_gurufocus_beispiel_nvda():
    """NVIDIA, Quartal bis 25.10.2026, Zahlen und Boersenwert von GuruFocus (Mio. $, Zinsaufwand negativ gemeldet):
    X1 0,4504, X2 0,6889, X3 0,7298, X4 29,1264, X5 0,9721, Z = 22,36; Zone sicher."""
    import firmen
    r = firmen.altman_z(372188, 221994, 54361, 256394, 270824, -802, 361807, 105522, 3073473)
    assert [round(v, 4) for v in r["x"]] == [0.4504, 0.6889, 0.7298, 29.1264, 0.9721]
    assert round(r["z"], 2) == 22.36 and r["z"] >= firmen.AZ_ZONE[1] and not r["int0"]
    # Zinsaufwand positiv gemeldet (SEC) ergibt dasselbe
    assert abs(firmen.altman_z(372188, 221994, 54361, 256394, 270824, 802, 361807, 105522, 3073473)["z"] - r["z"]) < 1e-12


def test_altman_z_fehlende_posten():
    """Fehlt ein Posten (z. B. Bank ohne Umlaufvermoegen) oder ist X4/X5 null: kein Wert; fehlender Zinsaufwand = 0
    mit Vermerk; im Verlauf je Quartal ebenso."""
    import firmen
    assert firmen.altman_z(100, None, 10, 5, 3, 1, 50, 40, 80) is None
    assert firmen.altman_z(100, 20, 10, 5, 3, 1, 0, 40, 80) is None
    assert firmen.altman_z(100, 20, 10, 5, 3, 1, 50, 40, 0) is None
    r = firmen.altman_z(100, 20, 10, 5, 3, None, 50, 40, 80)
    assert r["int0"] and abs(r["z"] - (1.2 * 0.1 + 1.4 * 0.05 + 3.3 * 0.03 + 0.6 * 2 + 0.5)) < 1e-12
    q = pd.DatetimeIndex(["2024-03-31", "2024-06-30"])
    S = lambda *v: pd.Series(v, index=q, dtype=float)  # noqa: E731
    zs = firmen.altman(S(100, 100), S(20, 20), S(10, 10), S(5, 5), S(3, 3), S(1, np.nan), S(50, 50), S(40, 40), S(80, 80))
    assert len(zs) == 2 and not zs[0]["int0"] and zs[1]["int0"]


def test_altman_ohne_boersenwert_zum_quartal_und_zins_unter_zwei_namen():
    """Fehlt nur der Boersenwert zum Quartalsende, bleibt das Quartal fuer den heutigen Wert erhalten (z = None, kein
    Verlaufspunkt). Zinsaufwand: Jahresbericht und Quartalsberichte unter verschiedenen Namen ergeben zusammen 12 Monate."""
    import firmen
    q = pd.DatetimeIndex(["2024-03-31"])
    S = lambda v: pd.Series([v], index=q, dtype=float)  # noqa: E731
    zs = firmen.altman(S(100), S(20), S(10), S(5), S(3), S(1), S(50), S(40), pd.Series(dtype=float))
    assert len(zs) == 1 and zs[0]["z"] is None and zs[0]["in"]["liab"] == 40 and not zs[0]["int0"]
    r = lambda c, s, e, v, f: (c, {"start": s, "end": e, "val": v, "filed": f, "form": "10-K" if s[5:7] == "01" and e[5:7] == "12" else "10-Q"})  # noqa: E731
    rows = [r("InterestExpense", "2023-01-01", "2023-12-31", 40.0, "2024-02-15"),
            r("InterestExpenseNonoperating", "2024-01-01", "2024-03-31", 12.0, "2024-05-01"),
            r("InterestExpenseNonoperating", "2023-01-01", "2023-03-31", 10.0, "2024-05-01")]
    facts = {"us-gaap": {}}
    for c, x in rows:
        facts["us-gaap"].setdefault(c, {"units": {"USD": []}})["units"]["USD"].append(x)
    assert pd.Timestamp("2024-03-31") not in firmen._ttm(facts, firmen.AZ_INT).index   # je Name allein: keine 12 Monate
    m = firmen._ttm(firmen._merged(facts, firmen.AZ_INT, "_int"), ["_int"])
    assert float(m.loc[pd.Timestamp("2024-03-31"), "val"]) == 42.0


def test_altman_zinssaldo_nur_wenn_kein_zinsaufwand():
    """Zinsaufwand gemeldet: er gilt. Nur Zinssaldo gemeldet: negativer Saldo = Aufwand (Vermerk intn), positiver = 0."""
    import firmen
    q = pd.DatetimeIndex(["2024-03-31", "2024-06-30", "2024-09-30"])
    S = lambda *v: pd.Series(v, index=q, dtype=float)  # noqa: E731
    gross = pd.Series([5.0], index=q[:1])
    net = S(-9, -4, 2)
    net_only = (-net).clip(lower=0.0)[~net.index.isin(gross.index)]
    zs = firmen.altman(S(100, 100, 100), S(20, 20, 20), S(10, 10, 10), S(5, 5, 5), S(3, 3, 3), pd.concat([gross, net_only]).sort_index(),
                       S(50, 50, 50), S(40, 40, 40), S(80, 80, 80), intnet=net_only.index)
    assert [(z["in"]["int"], z["intn"], z["int0"]) for z in zs] == [(5.0, False, False), (4.0, True, False), (0.0, True, False)]


def test_beneish_m_wie_gurufocus_beispiel_nvda():
    """NVIDIA, 12 Monate bis 25.10.2026 gegen 26.10.2025, Posten von GuruFocus (Mio. $): DSRI 1,2552, GMI 0,935,
    AQI 1,6549, SGI 1,9333, DEPI 1,2511, SGAI 0,6826, LVGI 1,1265, TATA 0,114; M = -0,61 (ueber -1,78)."""
    import firmen
    t = {"rev": 361807, "gross": 271068, "rec": 81033, "ca": 221994, "ppe": 25610, "ta": 372188, "da": 4189, "sga": 5638,
         "debt": 38148, "cl": 54361, "ni": 226256, "noi": 24953, "ocf": 158863}
    v = {"rev": 187142, "gross": 131093, "rec": 33391, "ca": 116492, "ppe": 12061, "ta": 161148, "da": 2574, "sga": 4272,
         "debt": 9482, "cl": 26075}
    r = firmen.beneish_m(t, v)
    want = {"dsri": 1.2552, "gmi": 0.935, "aqi": 1.6549, "sgi": 1.9333, "depi": 1.2511, "sgai": 0.6826, "lvgi": 1.1265}
    assert {k: round(r["x"][k], 4) for k in want} == {**want, "gmi": 0.9350}
    assert round(r["x"]["tata"], 4) == 0.1140 and round(r["m"], 2) == -0.61 and r["m"] > firmen.MS_LIM and not r["neutral"]


def test_beneish_m_fehlende_posten():
    """Pflichtposten fehlt (Umlaufvermoegen): kein Wert. Fehlen Forderungen, Abschreibungen oder nicht-operatives
    Ergebnis: Kennzahl neutral (1 bzw. 0) mit Vermerk."""
    import firmen
    t = {"rev": 120, "gross": 60, "rec": 12, "ca": 50, "ppe": 20, "ta": 100, "da": 5, "sga": 10, "debt": 10, "cl": 20,
         "ni": 10, "noi": 1, "ocf": 8}
    v = {"rev": 100, "gross": 50, "rec": 10, "ca": 50, "ppe": 20, "ta": 100, "da": 5, "sga": 10, "debt": 10, "cl": 20}
    assert firmen.beneish_m({**t, "ca": None}, v) is None
    r = firmen.beneish_m({**t, "rec": None, "da": None, "noi": None}, v)
    assert r["neutral"] == ["dsri", "depi", "tata"] and r["x"]["dsri"] == 1.0 and r["x"]["depi"] == 1.0
    assert abs(r["x"]["tata"] - 0.02) < 1e-12
    # Verlauf je Quartal: Vergleich mit dem Quartal ein Jahr zuvor
    q = pd.DatetimeIndex(["2024-03-31", "2025-03-31"])
    s = {k: pd.Series([v.get(k, t[k]), t[k]], index=q, dtype=float) for k in t}
    ms = firmen.beneish(s)
    assert len(ms) == 1 and ms[0]["d"] == "2025-03-31" and ms[0]["d_v"] == "2024-03-31"
    assert abs(ms[0]["m"] - firmen.beneish_m(t, v)["m"]) < 1e-12


def test_wertschoepfung_jahre_substanz_liquidation_nopat():
    """firmen.wertschoepfung_jahre: NOPAT mit Steuersatz (Ersatz 25 % bei Verlust), investiertes Kapital, ROIC auf
    Mittelkapital, Substanzwert ohne Goodwill/immaterielle Werte, Liquidationswert nach Graham, Ersatz fuer fehlende
    Verbindlichkeiten."""
    import firmen
    idx = pd.to_datetime(["2020-12-31", "2021-12-31", "2022-12-31"])
    S = lambda *v: pd.Series(v, index=idx, dtype=float)  # noqa: E731
    raw = {"pretax": S(100, -50, 100), "tax": S(21, 5, 80), "cash": S(10, 10, 10), "liab": S(60, np.nan, 60),
           "gw": S(5, np.nan, 5), "intang": S(3, 3, 3), "int": S(-4, 4, 4)}
    col = lambda k: raw.get(k, pd.Series(np.nan, index=idx))  # noqa: E731
    eq, assets, ca, debt = S(40, 40, 40), S(100, 110, 100), S(50, 50, 50), S(20, 20, 20)
    ebit, ni, sh = S(120, -40, 120), S(79, -55, 20), S(2, 2, 2)
    w = firmen.wertschoepfung_jahre({"gw": {}, "intang": {}}, col, eq, assets, ca, debt, ebit, ni, sh)
    assert list(w["tax_r"]) == pytest.approx([21.0, 25.0, 25.0])      # Verlust / Satz ueber 50 % -> 25 %
    assert list(w["tax_ok"]) == [1.0, 0.0, 0.0]
    assert w["nopat"].iloc[0] == pytest.approx(120 * 0.79 / 1e9)
    assert list(w["ic"] * 1e9) == pytest.approx([50.0, 50.0, 50.0])
    assert np.isnan(w["roic"].iloc[0]) and w["roic"].iloc[2] == pytest.approx(120 * 0.75 / 50 * 100)
    assert list(w["bv_ps"]) == pytest.approx([20.0, 20.0, 20.0])
    assert list(w["tbv_ps"]) == pytest.approx([16.0, 18.5, 16.0])     # fehlender Goodwill im Jahr = 0
    assert w["ncav_ps"].iloc[0] == pytest.approx((50 - 60) / 2)
    assert w["ncav_ps"].iloc[1] == pytest.approx((50 - 70) / 2)        # Bilanzsumme - Eigenkapital
    # Vorzugs-/Zwischenkapital ausserhalb der Verbindlichkeiten (z. B. vor dem Boersengang) wird mit abgezogen
    raw["liab"] = S(30, 30, 30)
    w3 = firmen.wertschoepfung_jahre({"gw": {}, "intang": {}}, col, eq, assets, ca, debt, ebit, ni, sh)
    assert list(w3["ncav_ps"]) == pytest.approx([(50 - 60) / 2, (50 - 70) / 2, (50 - 60) / 2])
    assert (w3["ncav_ps"] <= w3["bv_ps"]).all()
    assert w["liab"].iloc[1] * 1e9 == pytest.approx(110 - 40)          # ohne Posten: Bilanzsumme - Eigenkapital
    assert list(w["int"] * 1e9) == pytest.approx([4.0, 4.0, 4.0])
    # Alte Zwischenspeicher-Datei ohne Goodwill-Posten: Substanzwert leer statt zu hoch
    w2 = firmen.wertschoepfung_jahre({}, col, eq, assets, ca, debt, ebit, ni, sh)
    assert w2["tbv_ps"].isna().all()


def test_dechow_f_score_und_sloan_accruals_von_hand():
    """Dechow F-Score Modell 1 und Accruals nach Sloan mit von Hand gerechneten Zahlen; Pflichtposten, neutrale
    Behandlung fehlender Vorraete, Bareinnahmen mit Forderungen."""
    import math
    import firmen
    t = {"rev": 110.0, "ni": 12.0, "ocf": 8.0, "ta": 220.0, "ca": 90.0, "eqt": 105.0, "cash": 20.0, "ppe": 60.0,
         "rec": 30.0, "inv": None, "iss_eq": 0.0, "iss_debt": 5.0}
    v = {"rev": 100.0, "ni": 10.0, "ocf": 9.0, "ta": 180.0, "ca": 80.0, "eqt": 100.0, "cash": 25.0, "ppe": 55.0,
         "rec": 20.0, "inv": None}
    w = {"ta": 160.0, "rec": 18.0}
    r = firmen.dechow_f(t, v, w)
    tam, tamv = 200.0, 170.0
    x = {"rsst": ((105 - 100) - (20 - 25)) / tam, "ch_rec": 10 / tam, "ch_inv": 0.0, "soft": (220 - 60 - 20) / 220,
         "ch_cs": (110 - 10) / (100 - 2) - 1, "ch_roa": 12 / tam - 10 / tamv, "issue": 1.0}
    z = -7.893 + 0.790 * x["rsst"] + 2.518 * x["ch_rec"] + 1.191 * x["ch_inv"] + 1.979 * x["soft"] + 0.171 * x["ch_cs"] \
        - 0.932 * x["ch_roa"] + 1.029 * x["issue"]
    assert r["x"] == pytest.approx(x)
    assert r["f"] == pytest.approx(1 / (1 + math.exp(-z)) / 0.0037)
    assert r["acc"] == pytest.approx((12 - 8) / tam * 100)
    assert r["neutral"] == ["ch_inv"]
    assert firmen.dechow_f({**t, "ca": None}, v, w) is None          # Banken/Versicherer (kein Umlaufvermoegen): kein Wert
    assert firmen.dechow_f({**t, "iss_debt": None}, v, w)["x"]["issue"] == 0.0
