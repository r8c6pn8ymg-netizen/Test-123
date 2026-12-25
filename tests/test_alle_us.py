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
