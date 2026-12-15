"""Anleihen (makro_ml/anleihen.py): Kennzahlen gegen unabhaengige Formeln, Hilfsfunktionen mit synthetischen Reihen.
Kein Netz."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "makro_ml"))
import anleihen  # noqa: E402


def _preis(y, n, kupon):
    """Unabhaengig: Kurs einer Anleihe mit jaehrlichem Kupon (in %) und n Jahren Restlaufzeit."""
    return sum(kupon / (1 + y) ** t for t in range(1, n + 1)) + 100 / (1 + y) ** n


@pytest.mark.parametrize("y_pct,lz", [(4.88, 10), (0.5, 2), (1.5, 30), (8.0, 5), (2.0, 40)])
def test_kennzahlen_parianleihe(y_pct, lz):
    k = anleihen.kennzahlen(y_pct, lz)
    y = y_pct / 100
    assert k["preis"] == pytest.approx(100, abs=1e-3)              # Kupon = Rendite -> Kurs 100
    mac = (1 + y) / y * (1 - 1 / (1 + y) ** lz)                     # geschlossene Formel fuer Parianleihen
    assert k["mac"] == pytest.approx(mac, abs=0.006)
    assert k["mod"] == pytest.approx(mac / (1 + y), abs=0.006)
    h = 1e-5                                                         # numerische Ableitungen des Kurses
    p0, pu, pd_ = _preis(y, lz, y_pct), _preis(y + h, lz, y_pct), _preis(y - h, lz, y_pct)
    assert k["mod"] == pytest.approx(-(pu - pd_) / (2 * h) / p0, abs=0.006)
    assert k["konv"] == pytest.approx((pu + pd_ - 2 * p0) / h ** 2 / p0, rel=2e-3, abs=0.06)
    assert k["dv01"] == pytest.approx(p0 * k["mod"] / 1e4, abs=1e-4)
    assert k["auf1"] == pytest.approx(_preis(y + 0.01, lz, y_pct) - 100, abs=0.006)
    assert k["ab1"] == pytest.approx(_preis(y - 0.01, lz, y_pct) - 100, abs=0.006)
    assert k["auf1"] < 0 < k["ab1"] and abs(k["ab1"]) > abs(k["auf1"])   # Konvexitaet: Gewinn > Verlust


def test_kennzahlen_us10_wie_angezeigt():
    assert anleihen.kennzahlen(4.88, 10) == {"preis": 100.0, "mac": 8.15, "mod": 7.77, "konv": 75.7,
                                             "dv01": 0.0777, "auf1": -7.4, "ab1": 8.16}


def test_kennzahlen_nullkupon_unter_einem_jahr():
    k = anleihen.kennzahlen(4.0, 0.25)
    assert k["mac"] == pytest.approx(0.25, abs=0.006)
    assert k["mod"] == pytest.approx(0.25 / 1.04, abs=0.006)
    assert k["preis"] == pytest.approx(100, abs=1e-3)


def test_aenderung_und_perzentil():
    idx = pd.date_range("2014-01-03", periods=600, freq="W-FRI")
    s = pd.Series(np.linspace(1.0, 4.0, len(idx)), index=idx)
    alt = s[s.index <= s.index[-1] - pd.Timedelta(days=365)].iloc[-1]
    assert anleihen._aenderung(s, 365) == round((s.iloc[-1] - alt) * 100)
    assert anleihen._aenderung(s.iloc[:3], 365) is None              # zu kurz -> leer, nicht geschaetzt
    assert anleihen._perz(s) == 100.0                                 # steigende Reihe: heute hoechster Wert
    assert anleihen._perz(-s) == 0.0
    assert anleihen._perz(s.iloc[:10]) is None


def test_woche_nur_vergangene_werte():
    idx = pd.date_range("2020-01-01", periods=60, freq="B")
    s = pd.Series(np.arange(60, dtype=float), index=idx)
    w = anleihen._woche(s, ab="2019-01-01")
    assert (w.index.dayofweek == 4).all()
    for d, v in w.items():                                            # Wochenwert = letzter Tageswert bis Freitag
        assert v == s[s.index <= d].iloc[-1]
    m = pd.Series([1.0, 2.0, 3.0], index=pd.to_datetime(["2020-01-01", "2020-02-01", "2020-03-01"]))
    assert anleihen._woche(m, ab="2019-01-01").equals(m)             # Monatswerte bleiben unveraendert


_XML = """<?xml version="1.0"?><edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData>
<genInfo><seriesId>S000016772</seriesId><repPdDate>2026-08-31</repPdDate></genInfo><invstOrSecs>
<invstOrSec><name>ACME CORP</name><lei>LEI1</lei><title>Acme Corp</title><cusip>000000AA1</cusip><pctVal>1.5</pctVal>
<assetCat>DBT</assetCat><invCountry>US</invCountry><debtSec><maturityDt>2030-01-15</maturityDt><annualizedRt>6.0</annualizedRt>
<isDefault>N</isDefault></debtSec></invstOrSec>
<invstOrSec><name>ACME CORP</name><lei>LEI1</lei><title>Acme Corp</title><cusip>000000AB9</cusip><pctVal>0.5</pctVal>
<assetCat>DBT</assetCat><invCountry>US</invCountry><debtSec><maturityDt>2032-01-15</maturityDt><annualizedRt>8.0</annualizedRt>
<isDefault>Y</isDefault></debtSec></invstOrSec>
<invstOrSec><name>BETA INC</name><lei>N/A</lei><title>Beta Inc</title><cusip>000000BB1</cusip><pctVal>1.0</pctVal>
<assetCat>DBT</assetCat><invCountry>CA</invCountry><debtSec><maturityDt>2029-06-01</maturityDt><annualizedRt>5.0</annualizedRt>
<isDefault>N</isDefault></debtSec></invstOrSec>
<invstOrSec><name>CASH FUND</name><lei>N/A</lei><title>Cash Fund</title><pctVal>2.0</pctVal><assetCat>STIV</assetCat></invstOrSec>
</invstOrSecs></formData></edgarSubmission>"""


def test_nport_emittenten_ohne_netz(monkeypatch):
    atom = ("<feed><filing-href>https://www.sec.gov/Archives/edgar/data/1100663/000141036826108075/"
            "0001410368-26-108075-index.htm</filing-href></feed>")
    monkeypatch.setattr(anleihen, "_raw", lambda name, url, refresh, post=False, kopf=None:
                        (atom if name.endswith(".atom") else _XML).encode())
    d = anleihen.nport("HYG", False)
    assert d["stand"] == "2026-08-31" and d["n"] == 3 and d["n_emittenten"] == 2     # Bargeld-Fonds nicht mitgezaehlt
    assert d["ausgefallen"] == 1 and d["anteil_ausgefallen"] == 0.5
    assert d["kupon_mittel"] == pytest.approx((6 * 1.5 + 8 * 0.5 + 5 * 1.0) / 3.0, abs=1e-3)
    assert d["top"][0]["name"] == "ACME CORP" and d["top"][0]["anteil"] == 2.0 and d["top"][0]["n"] == 2
    assert [x[1] for x in d["pos"]] == ["000000AA1", "000000BB1", "000000AB9"]       # nach Anteil sortiert
    with pytest.raises(ValueError):                                                     # falsche Serie -> Fehler statt falscher Daten
        monkeypatch.setitem(anleihen.NPORT, "LQD", "S000004361")
        anleihen.nport("LQD", False)


def test_namensabgleich_nur_exakt():
    n = anleihen._norm
    assert n("JPMORGAN CHASE & CO") == n("JPMorgan Chase")
    assert n("AMAZON.COM INC") == n("Amazon")
    assert n("META PLATFORMS INC") == n("Meta Platforms")
    assert n("VERIZON COMMUNICATIONS") != n("Verizon")        # keine unscharfe Zuordnung
    assert n("Ford Motor Credit Co LLC") != n("Ford Motor")
