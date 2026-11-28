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
        # Einordnung passt zur gespeicherten Roh-Ausgabe (ab 6 Nachkommastellen; ältere Ausgaben mit 3 Stellen
        # konnten 0,5198 als 0,520 zeigen, obwohl das Modell korrekt "Neutral" war)
        if m["prob_raw"] != round(m["prob_raw"], 3):
            want = "Bullish" if m["prob_raw"] >= 0.52 else "Bearish" if m["prob_raw"] <= 0.48 else "Neutral"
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


def test_makrodaten_struktur_und_plausibel():
    """makro.json: alle fuenf Grafiken, gueltige Daten, Realzins = Leitzins - Inflation, plausible Wertebereiche."""
    import json
    f = Path(__file__).resolve().parents[1] / "makro_ml" / "output" / "makro.json"
    if not f.exists():
        pytest.skip("makro_daten.py noch nicht gelaufen")
    d = json.loads(f.read_text())
    assert set(d["charts"]) == {"infl", "core", "rate", "real", "yld", "spread", "curve", "gdp", "unr", "ca", "cmd", "debt", "cape"}
    assert list(d["charts"])[-1] == "cape"                         # Shiller-KGV als letzte Grafik
    refs = {r["lab"].split(":")[0]: r["v"] for r in d["charts"]["cape"]["refs"]}
    assert refs["Rekord 12/1999"] == pytest.approx(44.2, abs=0.3) and refs["Hoch 09/1929"] == pytest.approx(32.6, abs=0.3)
    for k, ch in d["charts"].items():
        assert len(ch["series"]) >= (1 if k == "cape" else 7 if k == "spread" or k == "curve" else 8), k   # CAPE: nur S&P 500
        for cid, s in ch["series"].items():
            assert len(s["d"]) == len(s["v"]) and s["d"] == sorted(s["d"]), (k, cid)
            v = [x for x in s["v"] if x is not None]
            lim = {"infl": (-40, 300), "rate": (-2, 60), "real": (-300, 60), "yld": (-1.5, 25), "unr": (0, 30),
                   "core": (-15, 60), "spread": (-20, 20), "curve": (-8, 8), "gdp": (-30, 30), "ca": (-25, 25),
                   "debt": (0, 300), "cmd": (-100, 100000), "cape": (3, 60)}[k]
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


def test_firmen_aktienzahl_gegenpruefung():
    import firmen
    sh = pd.Series([1e9, 716.0, np.nan, 1.1e9])        # 2. Wert falsche Einheit, 3. fehlt
    ni = pd.Series([10e9, 8e9, 9e9, 11e9])
    eps = pd.Series([10.0, 11.2, 12.5, 10.0])
    out = firmen.checked_shares(sh, ni, eps)
    assert out[0] == 1e9 and out[3] == 1.1e9            # passende Werte bleiben
    assert out[1] == pytest.approx(8e9 / 11.2) and out[2] == pytest.approx(9e9 / 12.5)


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


def test_firmen_ersatz_aktienzahl():
    import firmen
    f = {k: firmen._annual(_facts(), c, instant=False) for k, c in firmen.DUR.items()}
    fy = set(str(x.date()) for x in f["rev"].index)
    f.update({k: firmen._annual(_facts(), c, instant=True, fy_ends=fy) for k, c in firmen.INST.items()})
    f = {k: {"end": [str(x.date()) for x in d.index], "val": d["val"].tolist(), "filed": [str(x.date()) for x in d["filed"]],
             "val0": d["val0"].tolist(), "filed0": [str(x.date()) for x in d["filed0"]]} for k, d in f.items()}
    close = pd.Series(100.0, index=pd.date_range("2021-01-01", "2022-06-01", freq="MS"))
    alt = pd.Series([2e9, 4e9], index=pd.to_datetime(["2021-01-10", "2022-03-15"]))
    m = firmen.compute(f, close, pd.Series(dtype=float), alt_shares=alt, sec_shares=False)
    pe = dict(zip(m["pe"]["d"], m["pe"]["v"]))
    assert pe["2021-02"] == pytest.approx(100 * 2e9 / 10e9)          # Ersatz-Aktienzahl statt SEC (1 Mrd.)
    assert pe["2022-02"] == pytest.approx(100 * 2e9 / 12e9, abs=1e-3)  # neuer Wert erst ab Maerz bekannt
    assert pe["2022-03"] == pytest.approx(100 * 4e9 / 12e9, abs=1e-3)
    assert m["_mcap_shares"] is None and m["_shares_any"] is None     # SEC-Aktienzahl bewusst nicht genutzt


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


def test_firmen_short_quote():
    import firmen
    rows = [{"d": "2020-01-15", "q": 10e6, "dtc": 2.0}, {"d": "2021-01-15", "q": 30e6, "dtc": 5.5}]
    shares = pd.Series([400e6], index=pd.to_datetime(["2019-12-31"]))   # heutige Basis (nach 4:1-Split)
    splits = pd.Series([4.0], index=pd.to_datetime(["2020-08-31"]))
    short, dtc = firmen.short_series(rows, shares, splits)
    assert short["v"] == [pytest.approx(10.0), pytest.approx(7.5)]     # 10 Mio. x 4 / 400 Mio.; 30 Mio. / 400 Mio.
    assert dtc == {"d": ["2020-01-15", "2021-01-15"], "v": [2.0, 5.5]}
    # FINRA-Stichtag genau am Split-Tag zaehlt noch die Aktien vor dem Split
    s2, _ = firmen.short_series([{"d": "2020-08-31", "q": 10e6, "dtc": 1.0}], shares, splits)
    assert s2["v"] == [pytest.approx(10.0)]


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
