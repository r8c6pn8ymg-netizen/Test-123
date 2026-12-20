"""Kurzinfos (makro_ml/firmenprofil.py, makro_ml/info_texte.json): Gruendungsjahr und Sitz nur aus ausdruecklichen
Angaben, Aufbereitung der Yahoo-Felder, und ein Erklaerungstext fuer jede Krypto, jeden Rohstoff und jede Anleihe.
Kein Netz."""
import json
import sys
from pathlib import Path

import pytest

ML = Path(__file__).resolve().parents[1] / "makro_ml"
sys.path.insert(0, str(ML))
import anleihen  # noqa: E402
import firmenprofil as fp  # noqa: E402
import krypto  # noqa: E402

TEXTE = json.loads((ML / "info_texte.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("text,jahr,art", [
    ("Apple Inc. was founded in 1976 and is headquartered in Cupertino, California.", 1976, "gegründet"),
    ("The company was incorporated in 1998 and is headquartered in Omaha, Nebraska.", 1998, "eingetragen"),
    ("Alexandria Real Estate Equities, Inc. was established on 5th January 1994 and was incorporated in Maryland.",
     1994, "gegründet"),
    ("Camden Property Trust was established on May 25, 1993, and incorporated in Texas.", 1993, "gegründet"),
    ("X Corp. was founded in March 2001 and is based in Berlin, Germany.", 2001, "gegründet"),
    # spaetere Umbenennung zaehlt nicht, nur die ausdrueckliche Gruendung (letzte Nennung)
    ("It was formerly known as Y and changed its name in 2007. The company was founded in 1886.", 1886, "gegründet"),
])
def test_gruendung_ausdruecklich(text, jahr, art):
    assert fp.gruendung(text) == {"jahr": jahr, "art": art}


@pytest.mark.parametrize("text", [
    "The company was incorporated in Maryland.",                 # Ort, kein Jahr
    "The company changed its name in May 1999.",                 # kein Gruendungsverb
    "Alliant Energy Corporation is headquartered in Madison, Wisconsin.",
    "",
    "The company was founded in 3020.",                          # Zukunft -> nicht plausibel
])
def test_gruendung_ohne_angabe_leer(text):
    assert fp.gruendung(text) == {}


def test_sitz_aus_schlusssatz():
    assert fp.sitz("The company was founded in 1886 and is based in New Brunswick, New Jersey.") == \
        "New Brunswick, New Jersey"
    assert fp.sitz("Toyota was founded in 1933 and is headquartered in Toyota, Japan.") == "Toyota, Japan"
    assert fp.sitz("No location here.") is None


def test_profil_aufbereitung():
    roh = {"sector": "Technology", "industry": "Consumer Electronics", "fullTimeEmployees": 167000,
           "longBusinessSummary": "Apple designs phones. Apple Inc. was founded in 1976 and is headquartered in "
                                  "Cupertino, California.", "city": "Cupertino", "country": "United States",
           "website": None}
    p = fp.profil(roh, {"Consumer Electronics": "Unterhaltungselektronik"})
    assert p == {"sektor": "Informationstechnologie", "branche": "Unterhaltungselektronik",
                 "text": roh["longBusinessSummary"], "mitarbeiter": 167000, "sitz": "Cupertino, California",
                 "gruendung": 1976, "gruendung_art": "gegründet"}
    # fehlende Angaben bleiben weg (nichts geschaetzt); unbekannte Branche bleibt im Original
    q = fp.profil({"sector": "Energy", "industry": "Uranium", "city": "Denver", "country": "United States"})
    assert q == {"sektor": "Energie", "branche": "Uranium", "sitz": "Denver, United States"}


def test_alle_yahoo_sektoren_uebersetzt():
    import firmen
    assert set(fp.SEKTOR_DE) == set(firmen.YF_GICS)


def test_text_fuer_jede_krypto_und_jeden_rohstoff():
    for a in krypto.ASSETS:
        t = TEXTE["krypto"].get(a["id"])
        assert t and len(t["text"]) > 80 and t.get("seit"), a["id"]
    for r in krypto.ROHSTOFFE:
        t = TEXTE["rohstoffe"].get(r["id"])
        assert t and len(t["text"]) > 80 and t.get("art"), r["id"]
    assert set(TEXTE["krypto"]) == {a["id"] for a in krypto.ASSETS}
    assert set(TEXTE["rohstoffe"]) == {r["id"] for r in krypto.ROHSTOFFE}


def test_text_fuer_jede_anleihe():
    laender = {x[1] for x in anleihen.LAENDER} | {x[1] for x in anleihen.EURO10}
    assert laender <= set(TEXTE["anleihen_land"])
    ids = {k[0] for k in anleihen.KORP} | {"etf_" + e[0].lower() for e in anleihen.ETFS}
    assert ids <= set(TEXTE["anleihen"]), ids - set(TEXTE["anleihen"])
    assert all(len(t["text"]) > 40 for t in [*TEXTE["anleihen_land"].values(), *TEXTE["anleihen"].values()])


DE = json.loads((ML / "firmen_de.json").read_text(encoding="utf-8"))["firmen"]


@pytest.mark.parametrize("text,satz", [
    ("Apple Inc. designs smartphones. It was founded in 1976.", "Apple Inc. designs smartphones."),
    ("A. O. Smith Corporation makes water heaters in the U.S. and internationally. More text.",
     "A. O. Smith Corporation makes water heaters in the U.S. and internationally."),
    ("Arthur J. Gallagher & Co. provides insurance brokerage. The company was founded in 1927.",
     "Arthur J. Gallagher & Co. provides insurance brokerage."),
    ("Nur ein Satz ohne Punkt", "Nur ein Satz ohne Punkt"),
])
def test_erster_satz(text, satz):
    assert fp.erster_satz(text) == satz


def test_deutsch_nur_bei_passendem_originalsatz():
    p = {"text": "X Corp. makes widgets. It was founded in 1990."}
    assert not fp.deutsch(p, {"en": "X Corp. makes gadgets.", "de": "Stellt Geräte her."}) and "text_de" not in p
    assert not fp.deutsch(p, None) and "text_de" not in p
    assert fp.deutsch(p, {"en": "X Corp. makes widgets.", "de": "Stellt Widgets her."})
    assert p["text_de"] == "Stellt Widgets her."


def test_uebersetzungen_vollstaendig_und_nicht_leer():
    assert len(DE) >= 900
    for t, e in DE.items():
        assert e["en"].strip() and 15 <= len(e["de"]) <= 200 and e["de"] != e["en"], t


def test_jede_firma_mit_profil_hat_deutschen_text():
    out = ML / "output" / "profile.json"
    if not out.exists():
        pytest.skip("output/ fehlt")
    P = json.loads(out.read_text(encoding="utf-8"))
    ohne = [t for t, p in P["firmen"].items() if p.get("text") and "text_de" not in p]
    assert ohne == P.get("de_veraltet", []) and len(ohne) <= 20, ohne[:20]
