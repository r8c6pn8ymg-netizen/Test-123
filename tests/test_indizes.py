"""Index-Auswahl im Reiter Unternehmensbewertung (firmen.universe): Mitgliederlisten aus Wikipedia-HTML."""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import firmen  # noqa: E402
import stimmung as st  # noqa: E402

SP_HTML = """<table id="constituents"><tbody>
<tr><th>Symbol</th><th>Security</th></tr>
<tr id="a"><td><a href="x">GOOGL</a></td><td><a rel="mw:WikiLink" href="https://en.wikipedia.org/wiki/Alphabet_Inc." title="A">Alphabet (A)</a></td></tr>
<tr id="b"><td><a href="x">GOOG</a></td><td><a href="/wiki/Alphabet_Inc.">Alphabet (C)</a></td></tr>
<tr><td>JNJ</td><td><a href="/wiki/Johnson_%26_Johnson">J&amp;J</a></td></tr>
<tr><td>PG</td><td><a href="https://en.wikipedia.org/wiki/Procter_&amp;_Gamble">P&amp;G</a></td></tr>
</tbody></table><table><tr><td>X</td><td><a href="/wiki/Other">Nicht im Index</a></td></tr></table>"""


def test_sp_artikel_ticker_erste_gattung_und_entities():
    m = firmen.sp_article_tickers(SP_HTML)
    assert m == {"Alphabet_Inc.": "GOOGL", "Johnson_&_Johnson": "JNJ", "Procter_&_Gamble": "PG"}


def test_dow_aus_navigationsleiste_nur_bekannte_artikel():
    nav = ('<a href="/wiki/Dow_Jones_Industrial_Average">Dow</a><div class="navbox-list">'
           '<a href="/wiki/Procter_&amp;_Gamble">P&amp;G</a><a href="/wiki/Alphabet_Inc.">Alphabet</a>'
           '<a href="/wiki/Template:Foo">t</a><a href="/wiki/Unbekannt">u</a></div>')
    assert firmen.dji_members(nav, firmen.sp_article_tickers(SP_HTML)) == ["PG", "GOOGL"]


def test_nasdaq_tabelle_ticker_punkt_zu_strich():
    rows = "".join(f"<tr><td>T{i}</td><td>Firma {i}</td><td>X</td><td>Technology</td></tr>" for i in range(95))
    html = ("<table><tr><th>Ticker</th><th>Company</th><th>ISIN</th><th>ICB Industry[2]</th></tr>"
            "<tr><td>BRK.B</td><td>Berkshire</td><td>X</td><td>Financials</td></tr>" + rows + "</table>")
    nd = firmen.ndx_members(html)
    assert len(nd) == 96 and nd.iloc[0].tolist() == ["BRK-B", "Berkshire", "Financials"]
    assert firmen.ICB_GICS[nd.iloc[1]["icb"]] == "Information Technology"


def test_median_short_nur_sp500_firmen(tmp_path):
    (tmp_path / "A.json").write_text(json.dumps({"firms": [
        {"t": "A", "x": ["SPX", "NDX"], "m": {"short": {"d": ["2025-01-15"], "v": [1.0]}}},
        {"t": "ALNY", "x": ["NDX"], "m": {"short": {"d": ["2025-01-15"], "v": [9.0]}}},
        {"t": "OLD", "m": {"short": {"d": ["2025-01-15"], "v": [2.0]}}}]}))   # alter Stand ohne x = S&P 500
    assert [s["v"][0] for s in st.firm_short_series(tmp_path)] == [1.0, 2.0]


def test_universe_ohne_listen_bleibt_sp500(monkeypatch):
    sp = pd.DataFrame({"ticker": ["AAA", "BBB"], "name": ["A", "B"], "sector": ["x", "y"], "industry": ["", ""], "cik": [1, 2]})
    monkeypatch.setattr(firmen, "sp500", lambda refresh: sp.copy())
    monkeypatch.setattr(firmen, "_cached_page", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    u, missing = firmen.universe(False)
    assert u["ticker"].tolist() == ["AAA", "BBB"] and all(x == ["SPX"] for x in u["idx"])
    assert len(missing) == 6 and missing[0].startswith("Dow-Jones-Liste") and missing[1].startswith("Nasdaq-100-Liste")
    assert [m.split(" (")[0] for m in missing[2:]] == ["DAX-Liste", "Euro-Stoxx-50-Liste", "Nikkei-225-Liste", "Hang-Seng-Liste"]


def _fx(v):
    return pd.Series([v] * 400, index=pd.date_range("2024-11-01", periods=400, freq="D"))


def test_auslaendisch_ifrs_waehrung_ads_und_formular():
    facts = {"ifrs-full": {
        "Revenue": {"units": {"EUR": [{"start": "2025-01-01", "end": "2025-12-31", "val": 100.0, "accn": "a1", "form": "20-F", "filed": "2026-02-01"}],
                              "USD": [{"start": "2025-01-01", "end": "2025-12-31", "val": 999.0, "accn": "a1", "form": "20-F", "filed": "2026-02-01"}]}},
        "Assets": {"units": {"EUR": [{"end": "2025-12-31", "val": 50.0, "accn": "a1", "form": "20-F", "filed": "2026-02-01"}]}},
        "BasicEarningsLossPerShare": {"units": {"EUR/shares": [{"start": "2025-01-01", "end": "2025-12-31", "val": 2.0, "accn": "a1", "form": "20-F", "filed": "2026-02-01"}]}},
        "WeightedAverageShares": {"units": {"shares": [{"start": "2025-01-01", "end": "2025-12-31", "val": 400.0, "accn": "a1", "form": "20-F", "filed": "2026-02-01"}]}}}}
    rate = pd.Series([1.0] * 365 + [1.2] * 35, index=pd.date_range("2025-01-01", periods=400, freq="D"))
    g = firmen.normalize_foreign(facts, ratio=4.0, rates={"EUR": rate})["us-gaap"]
    rev = g["Revenues"]["units"]["USD"]
    assert len(rev) == 1 and rev[0]["val"] == 100.0 and rev[0]["form"] == "10-K"      # Jahresdurchschnitt 1.0, Komfort-Dollar entfaellt
    assert g["Assets"]["units"]["USD"][0]["val"] == 50.0                                  # Stichtag 31.12.: Kurs 1.0
    assert g["EarningsPerShareBasic"]["units"]["USD/shares"][0]["val"] == 8.0            # 2 EUR je Aktie x 4 Aktien je ADS
    assert g["WeightedAverageNumberOfSharesOutstandingBasic"]["units"]["shares"][0]["val"] == 100.0


def test_auslaendisch_ohne_wechselkurs_kein_wert():
    facts = {"us-gaap": {"Revenues": {"units": {"RUB": [{"start": "2020-01-01", "end": "2020-12-31", "val": 5.0, "accn": "b", "form": "20-F", "filed": "2021-03-01"}],
                                               "USD": [{"start": "2025-01-01", "end": "2025-12-31", "val": 7.0, "accn": "c", "form": "20-F", "filed": "2026-03-01"}]}}}}
    g = firmen.normalize_foreign(facts, rates={"RUB": pd.Series(dtype=float)})["us-gaap"]
    assert [x["val"] for x in g["Revenues"]["units"]["USD"]] == [7.0]                    # nie geschaetzt: RUB-Jahr entfaellt
    assert firmen.fx_rate(_fx(1.1), None, "2025-06-30") == 1.1 and firmen.fx_rate(_fx(1.1), None, "2030-01-01") is None


def test_analystenschaetzung_in_dollar(monkeypatch):
    """Yahoo-Schaetzung in Heimatwaehrung (PDD: Yuan) wird mit dem letzten Kurs in Dollar umgerechnet;
    ohne Kurs oder bei unbekannter Waehrung einer auslaendischen Firma gibt es keinen Wert."""
    cny = pd.Series([0.14, 0.138], index=pd.to_datetime(["2026-12-01", "2026-12-08"]))
    monkeypatch.setitem(firmen._FX_CACHE, "CNY", cny)
    monkeypatch.setitem(firmen._FX_CACHE, "XYZ", pd.Series(dtype=float))
    assert firmen.fwd_in_usd(84.24, "CNY", True, "2026-12-14") == 84.24 * 0.138
    assert firmen.fwd_in_usd(84.24, "CNY", True, "2026-12-30") is None     # Kurs älter als 14 Tage
    assert firmen.fwd_in_usd(84.24, "XYZ", True, "2026-12-14") is None     # keine Kursreihe
    assert firmen.fwd_in_usd(5.0, None, True, "2026-12-14") is None        # Waehrung unbekannt, ausländisch
    assert firmen.fwd_in_usd(5.0, None, False, "2026-12-14") == 5.0        # US-Firma wie bisher
    assert firmen.fwd_in_usd(5.0, "USD", True, "2026-12-14") == 5.0
    assert firmen.fwd_in_usd(None, "CNY", True, "2026-12-14") is None


DAX_HTML = """<table id="constituents"><tbody><tr><th>Ticker</th><th>Logo</th><th>Company</th><th>Sector</th></tr>
<tr><td>SIE.DE</td><td></td><td><a href="/wiki/Siemens">Siemens</a></td><td>Industrials</td></tr>
<tr><td>AIR.PA</td><td></td><td>Airbus</td><td>Aerospace &amp; Defence</td></tr>
<tr><td>Fußnote</td><td></td><td>x</td><td>y</td></tr></tbody></table>"""


def test_dax_liste_und_yahoo_ticker():
    d = firmen.dax_members(DAX_HTML)
    assert d["ticker"].tolist() == ["SIE.DE", "AIR.PA"]
    assert d["sector"].tolist() == ["Industrials", "Industrials"]
    assert firmen.yahoo_sym("SIE.DE") == "SIE.DE" and firmen.yahoo_sym("BRK.B") == "BRK-B"


def _yahoo_tb():
    q = {"2025-12-31": 10.0, "2026-03-31": 11.0, "2026-06-30": 12.0, "2026-09-30": 13.0}
    return {"cur": "EUR", "fetched": "2026-12-14",
            "income_stmt": {"2025-12-31": {"Operating Revenue": 40.0, "Net Income Common Stockholders": 4.0}},
            "cashflow": {"2025-12-31": {"Capital Expenditure": -2.0}},
            "balance_sheet": {"2025-12-31": {"Stockholders Equity": 50.0, "Ordinary Shares Number": 2.0}},
            "quarterly_income_stmt": {e: {"Operating Revenue": v} for e, v in q.items()},
            "quarterly_cashflow": {}, "quarterly_balance_sheet": {"2026-09-30": {"Ordinary Shares Number": 1.9}}}


def test_yahoo_tabellen_in_sec_form():
    f = firmen.yahoo_facts(_yahoo_tb())["us-gaap"]
    rev = f["Revenues"]["units"]["EUR"]
    fy = [x for x in rev if x["form"] == "10-K"][0]
    assert fy["val"] == 40.0 and fy["start"] == "2025-01-01" and fy["filed"] == "2026-04-30"   # Frist 120 Tage
    ttm = [x for x in rev if x["end"] == "2026-09-30" and x["start"] == "2025-10-01"]
    assert ttm and ttm[0]["val"] == 46.0 and ttm[0]["filed"] == "2026-12-14"   # Frist nach Abruf -> Abrufdatum
    assert f["PaymentsToAcquirePropertyPlantAndEquipment"]["units"]["EUR"][0]["val"] == 2.0   # Auszahlung positiv
    sh = f["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"]["shares"]
    assert {(x["end"], x["val"]) for x in sh} == {("2025-12-31", 2.0), ("2026-09-30", 1.9)}
    ytd = [x for x in rev if x["end"] == "2026-09-30" and x["start"] == "2026-01-01"]
    assert ytd and ytd[0]["val"] == 36.0   # aufgelaufen seit Geschäftsjahresbeginn


SX5E_HTML = """<table id="constituents"><tbody><tr><th>Ticker</th><th>Main listing</th><th>Name</th><th>Form</th><th>Office</th><th>Sector</th><th>Founded</th></tr>
<tr><td>ASML.AS</td><td>Euronext Amsterdam: ASML</td><td>ASML Holding</td><td>NV</td><td>Netherlands</td><td>Information Technology</td><td>1984</td></tr>
<tr><td>NDA-FI.HE</td><td>Nasdaq Helsinki</td><td>Nordea</td><td>Oyj</td><td>Finland</td><td>Financials</td><td>2000</td></tr>
<tr><td>DTE.DE</td><td>FWB</td><td>Deutsche Telekom</td><td>AG</td><td>Germany</td><td>Communication</td><td>1995</td></tr></tbody></table>"""
N225_HTML = """<h2 id="Components">Components</h2><ul><li>Energy (0.30%)</li></ul>
<h3 id="Air_transport">Air transport</h3><ul><li><a href="x">ANA Holdings</a> Inc. (<a href="y">TYO</a><span>: </span><a href="z">9202</a>)</li></ul>
<h3 id="Banking">Banking</h3><ul><li>Kioxia Holdings Corp. (TYO: 285A)</li><li>Mitsubishi UFJ (TYO: 8306)</li></ul>
<h3 id="Glass_&amp;_ceramics">Glass &amp; ceramics</h3><ul><li>AGC Inc. (TYO: 5201)</li></ul><h2 id="See_also">See also</h2><ul><li>X (TYO: 1111)</li></ul>"""
HSI_HTML = """<table id="constituents"><tbody><tr><th>Ticker</th><th>Name</th><th>Sub-index</th></tr>
<tr><td>SEHK: 5</td><td>HSBC Holdings plc</td><td>Finance</td></tr>
<tr><td>SEHK: 700</td><td>Tencent</td><td>Commerce &amp; Industry</td></tr></tbody></table>"""


def test_euro_stoxx_nikkei_hang_seng_listen():
    d = firmen.sx5e_members(SX5E_HTML)
    assert d["ticker"].tolist() == ["ASML.AS", "NDA-FI.HE", "DTE.DE"]
    assert d["sector"].tolist() == ["Information Technology", "Financials", "Communication Services"]
    n = firmen.n225_members(N225_HTML)
    assert n.values.tolist() == [["9202.T", "ANA Holdings Inc.", "Industrials"], ["285A.T", "Kioxia Holdings Corp.", "Financials"],
                                 ["8306.T", "Mitsubishi UFJ", "Financials"], ["5201.T", "AGC Inc.", "Materials"]]
    h = firmen.hsi_members(HSI_HTML)
    assert h.values.tolist() == [["0005.HK", "HSBC Holdings plc", "Financials"], ["0700.HK", "Tencent", ""]]


def test_heimatboerse_und_yahoo_ticker():
    assert [firmen.exch(t) for t in ("SIE.DE", "7203.T", "0700.HK", "NDA-FI.HE", "BRK.B", "AAPL")] == ["DE", "T", "HK", "HE", None, None]
    assert [firmen.yahoo_sym(t) for t in ("7203.T", "0700.HK", "NDA-FI.HE", "BRK.B", "BF.B")] == ["7203.T", "0700.HK", "NDA-FI.HE", "BRK-B", "BF-B"]
    import kurse
    assert [kurse.group(t) for t in ("AAPL", "BRK.B", "SIE.DE", "NOKIA.HE", "7203.T", "0700.HK")] == ["US", "US", "EU", "EU", "JP", "HK"]


def test_universe_firma_in_mehreren_auslandsindizes(monkeypatch):
    """SIE.DE in DAX und Euro Stoxx 50 nur einmal (beide Indizes), SAP.DE ueber den US-Ticker SAP mit SEC-Bericht."""
    sp = pd.DataFrame({"ticker": ["AAA"], "name": ["A"], "sector": ["x"], "industry": [""], "cik": [1]})
    monkeypatch.setattr(firmen, "sp500", lambda refresh: sp.copy())
    dax = "".join(f"<tr><td>D{i:02d}.DE</td><td></td><td>D{i}</td><td>Industrials</td></tr>" for i in range(37))
    dax_html = ('<table id="constituents"><tr><th>T</th></tr><tr><td>SIE.DE</td><td></td><td>Siemens</td><td>Industrials</td></tr>'
                '<tr><td>SAP.DE</td><td></td><td>SAP</td><td>Technology</td></tr>' + dax + "</table>")
    sx = "".join(f"<tr><td>E{i:02d}.PA</td><td></td><td>E{i}</td><td></td><td></td><td>Energy</td></tr>" for i in range(47))
    sx_html = ('<table id="constituents"><tr><th>T</th></tr><tr><td>SIE.DE</td><td></td><td>Siemens AG</td><td></td><td></td><td>Industrials</td></tr>'
               '<tr><td>SAP.DE</td><td></td><td>SAP</td><td></td><td></td><td>Information Technology</td></tr>' + sx + "</table>")
    pages = {"dax_wiki.html": dax_html, "sx5e_wiki.html": sx_html}

    def page(name, *a, **k):
        if name in pages:
            return pages[name]
        raise OSError("offline")
    monkeypatch.setattr(firmen, "_cached_page", page)
    u, missing = firmen.universe(False)
    sie = u[u["ticker"] == "SIE.DE"]
    assert len(sie) == 1 and sie.iloc[0]["idx"] == ["DAX", "SX5E"] and sie.iloc[0]["form"] == "YAHOO"
    sap = u[u["ticker"] == "SAP"]
    assert len(sap) == 1 and sap.iloc[0]["idx"] == ["DAX", "SX5E"] and sap.iloc[0]["form"] == "20-F"
    assert (u["idx"].map(lambda x: "SX5E" in x)).sum() == 49 and not u["ticker"].duplicated().any()
    assert [m.split(" (")[0] for m in missing] == ["Dow-Jones-Liste", "Nasdaq-100-Liste", "Nikkei-225-Liste", "Hang-Seng-Liste"]


def test_markt_gewinn_aus_shiller(tmp_path, monkeypatch):
    """S&P-500-Gewinn je Anteil (Spalte E) fuer die Investoren-Checkliste: Monatsreihe ab 1990, Luecken als None,
    1990.1 = Oktober wie in shiller_cape, ohne Datei kein Schreiben."""
    monkeypatch.setattr(firmen, "OUT", tmp_path)
    monkeypatch.setattr(firmen.ds, "CACHE", tmp_path)
    assert firmen.markt_gewinn() is False and not (tmp_path / "markt_gewinn.json").exists()
    rows = [["x"] * 4, ["Date", "P", "D", "E"], [1989.12, 1, 1, 9.0]]
    rows += [[round(y + m / 100, 2), 1, 1, float(y - 1989 + m)] for y in range(1990, 2001) for m in range(1, 13)
             if not (y == 1995 and m == 6)]
    rows += [[2001.01, 1, 1, None]]
    (tmp_path / "shiller_ie_data.xls").write_bytes(b"x")
    monkeypatch.setattr(firmen.pd, "read_excel", lambda *a, **k: pd.DataFrame(rows))
    assert firmen.markt_gewinn() is True
    d = json.loads((tmp_path / "markt_gewinn.json").read_text())
    assert d["m0"] == "1990-01" and d["stand"] == "2000-12" and len(d["v"]) == 132
    assert d["v"][0] == 2.0 and d["v"][9] == 11.0      # 1990.1 -> Oktober 1990 (1 + 10)
    assert d["v"][5 * 12 + 5] is None                  # Juni 1995 fehlt
    assert d["v"][-1] == 23.0
