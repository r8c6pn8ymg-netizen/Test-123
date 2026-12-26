"""Selbsttests fuer alle_us.py (alle US-Aktien an NYSE/Nasdaq, Indizes aus N-PORT) und die herausgeloeste
Firmenrechnung firmen.firma_rechnen. Nur synthetische Daten, kein Netz."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import alle_us  # noqa: E402
import firmen  # noqa: E402


def test_stammaktie_statt_vorzug_optionsschein_einheit():
    assert alle_us.stamm_ticker([("BAC-PK", "NYSE"), ("BAC", "NYSE")]) == "BAC"
    assert alle_us.stamm_ticker([("ABCDW", "Nasdaq"), ("ABCDU", "Nasdaq"), ("ABCD", "Nasdaq")]) == "ABCD"
    assert alle_us.stamm_ticker([("SLMBP", "Nasdaq")]) is None          # nur Vorzugsaktie
    assert alle_us.stamm_ticker([("XYZ-WT", "NYSE"), ("XYZ-U", "NYSE")]) is None
    assert alle_us.stamm_ticker([("GOOGL", "Nasdaq")]) == "GOOGL"        # 5. Buchstabe L bleibt
    assert alle_us.stamm_ticker([("BRK-B", "NYSE")]) == "BRK-B"          # Gattung B ist Stammaktie


def test_sektor_aus_sic():
    assert alle_us.sektor("7372") == "Information Technology"
    assert alle_us.sektor(2834) == "Health Care"
    assert alle_us.sektor("6798") == "Real Estate"                       # REIT vor Finanzen 6700-6799
    assert alle_us.sektor("6022") == "Financials"
    assert alle_us.sektor(None) == "–"
    assert alle_us.sektor("9999") == "–"


def test_gruppe_fest_und_im_bereich():
    g = {alle_us.gruppe(t) for t in ["AAPL", "ZZZ", "ABCD", "X"]}
    assert all(x.startswith("u") and 0 <= int(x[1:]) < alle_us.GRUPPEN for x in g)
    assert alle_us.gruppe("ABCD") == alle_us.gruppe("ABCD")


NPORT = """<?xml version="1.0"?><edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData>
<genInfo><seriesId>S000000001</seriesId><repPdDate>2026-09-30</repPdDate></genInfo><invstOrSecs>
{pos}
<invstOrSec><name>Schuld</name><title>Note</title><cusip>999999999</cusip><balance>1</balance><units>PA</units><assetCat>DBT</assetCat></invstOrSec>
</invstOrSecs></formData></edgarSubmission>"""


def test_nport_nur_aktien(monkeypatch, tmp_path):
    pos = "".join(f"<invstOrSec><name>Firma {i} Inc.</name><title>Firma {i}</title><cusip>00000{i:04d}</cusip>"
                  f"<identifiers><isin value='US0'/>{'<ticker value=%sT%d%s/>' % (chr(34), i, chr(34)) if i % 2 else ''}</identifiers>"
                  "<balance>10</balance><units>NS</units><assetCat>EC</assetCat><invCountry>US</invCountry></invstOrSec>" for i in range(320))
    atom = "<filing-href>https://www.sec.gov/Archives/edgar/data/1100663/000110066326000001/</filing-href>"
    monkeypatch.setattr(alle_us, "CACHE", tmp_path)
    monkeypatch.setattr(firmen, "_get", lambda url, ua, timeout=60: atom.encode() if "browse-edgar" in url else NPORT.format(pos=pos).encode())
    p, stand, quelle = alle_us.nport_mitglieder("TEST", "S000000001")
    assert len(p) == 320 and stand == "2026-09-30" and quelle.endswith("primary_doc.xml")
    assert p[1]["ticker"] == "T1" and p[0]["ticker"] is None and p[0]["name"] == "Firma 0 Inc."


def test_firma_rechnen_ohne_jahresbericht():
    """Ohne 10-K: Datensatz mit Hinweis, Eintrag in der gewuenschten Dateigruppe, Meldung 'failed'."""
    r = pd.Series({"ticker": "NEU", "name": "Neu Inc", "sector": "Industrials", "industry": "", "cik": 1, "idx": ["USA"], "form": None})
    Row = type("Row", (), {})
    row = Row()
    for k, v in r.items():
        setattr(row, k, v)
    G = dict(close=pd.DataFrame(), splits=pd.DataFrame(), last=pd.Series({"NEU": 2.5}), last_d=pd.Series({"NEU": pd.Timestamp("2026-12-24")}),
             cpi=None, aaa=None, fwd={}, hist={}, today="2026-12-25", KINDS={}, gruppe=alle_us.gruppe)
    rec, ent, fehler = firmen.firma_rechnen(row, G)
    assert ent["c"] == alle_us.gruppe("NEU") and ent["x"] == ["USA"] and ent["fy"] is None
    assert rec["px"] == 2.5 and "Jahresbericht" in rec["hint"]
    assert fehler == ("failed", "NEU (_NoUSReport)")


def test_auslandsfirma_20f_nur_kurs(monkeypatch):
    """20-F (ADS-Verhaeltnis ungeprueft): nur Kurs, eigener Hinweis, Meldung 'ads' statt Fehler."""
    from collections import namedtuple
    Row = namedtuple("Row", "ticker name sector industry cik idx form boerse")
    row = Row("ADR", "Adr Plc", "Industrials", "", 2, ["USA"], "20-F", "NYSE")
    monkeypatch.setattr(alle_us, "_G", dict(close=pd.DataFrame(), splits=pd.DataFrame(), last=pd.Series({"ADR": 10.0}),
                                            last_d=pd.Series({"ADR": pd.Timestamp("2026-12-24")}), cpi=None, aaa=None,
                                            fwd={}, hist={}, today="2026-12-25", KINDS={}, gruppe=alle_us.gruppe))
    rec, ent, fehler = alle_us._eine(row)
    assert fehler == ("ads", "ADR (20-F)") and rec["hint"] == alle_us.ADS_HINWEIS
    assert rec["px"] == 10.0 and not rec.get("now")


def test_etp_namen():
    """SIC 6221: Rohstoff-/Krypto-/Waehrungs-Produkte raus, echte Firmen derselben SIC-Nummer bleiben."""
    for n in ("SPDR GOLD TRUST", "United States Oil Fund, LP", "iShares Bitcoin Trust ETF", "Invesco DB Commodity Index Tracking Fund"):
        assert alle_us.FONDS_NAME.search(n)
    for n in ("Antalpha Platform Holding Co", "AIB Data Centers Inc.", "AI Financial Corp"):
        assert not alle_us.FONDS_NAME.search(n)


def test_ads_verhaeltnis_aus_deckblatt_und_text():
    """Deckblatt hat Vorrang (auch Fussnote unter der Tabelle), sonst Mehrheit im Text, direkt gelistet = 1."""
    deck = ("Securities registered or to be registered pursuant to Section 12(b) of the Act: Title of Each Class Trading Symbol(s) "
            "American Depositary Shares, each representing five ordinary shares NTES Nasdaq "
            "Securities registered or to be registered pursuant to Section 12(g) of the Act: None")
    d = alle_us._deckblatt("REGISTRATION STATEMENT PURSUANT TO SECTION 12(b) OR 12(g) OF THE ACT " + deck)
    assert alle_us.ads_aus_text(d, [], 3, False)["r"] == 5.0
    # Fussnote nach der 12(g)-Angabe (wie TSMC): Deckblatt ohne Zahl -> Mehrheit im Text
    tsm = ("Title of Each Class Common Shares* TSM NYSE Securities registered or to be registered pursuant to Section 12(g) "
           "of the Act: None * Not for trading, but only in connection with American Depositary Shares representing such "
           "Common Shares. TABLE OF CONTENTS")
    assert alle_us.ads_aus_text(alle_us._deckblatt(tsm), [5.0, 5.0, 1.0], 9, False)["r"] == 5.0
    direkt = "Title of each class Ordinary shares UBS NYSE Securities registered or to be registered pursuant to Section 12(g) of the Act: None"
    assert alle_us.ads_aus_text(alle_us._deckblatt(direkt), [], 0, False) == {"r": 1.0, "art": "Deckblatt ohne ADS (Aktien direkt gelistet)"}
    assert alle_us.ads_aus_text("", [2.0, 1.0], 4, False)["r"] is None                     # widerspruechlich
    assert alle_us.ads_aus_text("", [], 0, True)["r"] == 1.0                                # ADR-Programm beendet
    assert alle_us._ads_werte("each ADS represents 3/5 of one share of common stock") == [0.6]
    assert alle_us._ads_werte("ADSs, each representing ten (10) ordinary shares") == [10.0]


def test_20f_gegenprobe_mit_yahoo(monkeypatch, tmp_path):
    """Boersenwert aus SEC-Aktien / Verhaeltnis muss zur Yahoo-Aktienzahl passen, sonst nur Kurs."""
    from collections import namedtuple
    Row = namedtuple("Row", "ticker name sector industry cik idx form boerse")
    row = Row("ADR", "Adr Plc", "Industrials", "", 2, ["USA"], "20-F", "NYSE")
    monkeypatch.setattr(alle_us, "_G", dict(ads={2: {"r": 5.0, "art": "Deckblatt des 20-F", "datum": "2026-04-01"}},
                                            close=pd.DataFrame(), splits=pd.DataFrame(), last=pd.Series({"ADR": 10.0}),
                                            last_d=pd.Series({"ADR": pd.Timestamp("2026-12-24")}), cpi=None, aaa=None,
                                            fwd={}, hist={}, today="2026-12-25", KINDS={}, gruppe=alle_us.gruppe))
    monkeypatch.setattr(firmen, "ADS_RATIO", {})
    monkeypatch.setattr(alle_us, "CACHE", tmp_path)
    neu_geladen = []
    monkeypatch.setattr(firmen, "fundamentals", lambda cik, refresh: neu_geladen.append((cik, refresh)))
    ok = ({"t": "ADR", "px": 10.0, "mcap": 50.0, "note": "Auslaendische Firma"}, {"t": "ADR", "c": "u01"}, None)
    monkeypatch.setattr(firmen, "firma_rechnen", lambda r, G: ok if r.form == "20-F" else ({"t": "ADR", "px": 10.0}, {"t": "ADR"}, ("failed", "x")))
    monkeypatch.setattr(firmen, "SHARES_YAHOO", {"ADR": 5e9})              # 5 Mrd. ADS x 10 $ = 50 Mrd. $ -> passt
    rec, ent, fehler = alle_us._eine(row)
    assert fehler is None and "1 ADS = 5 Aktien" in rec["note"] and "gegengeprüft" in rec["note"]
    assert firmen.ADS_RATIO[2] == 5.0
    assert neu_geladen == [(2, True)]                                      # SEC-Zahlen einmal mit dem Verhaeltnis neu
    monkeypatch.setattr(firmen, "SHARES_YAHOO", {"ADR": 1e9})              # 10 Mrd. $ laut Yahoo -> Faktor 5 -> nur Kurs
    rec, ent, fehler = alle_us._eine(row)
    assert fehler == ("ads", "ADR (20-F)") and "passt nicht" in rec["hint"]
    assert neu_geladen == [(2, True)]                                      # Verhaeltnis unveraendert: kein neuer Abruf


def test_gepackte_fassung_gleich_und_reproduzierbar(tmp_path):
    """<ordner>_gz/<datei>.json (gzip, Base64) entpackt = <ordner>/<datei>.json, ohne Zeitstempel (reproduzierbar)."""
    import base64
    import gzip
    import json
    (tmp_path / "firmen_us").mkdir()
    p = tmp_path / "firmen_us" / "u00.json"
    firmen.schreibe_mit_gz(p, '{"firms":[{"t":"ÄÖ"}]}')
    g = tmp_path / "firmen_us_gz" / "u00.json"
    assert firmen.gz_pfad(p) == g
    a = g.read_bytes()
    assert gzip.decompress(base64.b64decode(json.loads(a)["gzip_base64"])) == p.read_bytes() == '{"firms":[{"t":"ÄÖ"}]}'.encode("utf-8")
    firmen.schreibe_mit_gz(p, '{"firms":[{"t":"ÄÖ"}]}')
    assert g.read_bytes() == a
