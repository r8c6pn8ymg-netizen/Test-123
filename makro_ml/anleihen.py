"""Anleihen: Staatsanleihen je Land und Laufzeit, Unternehmensanleihen-Indizes (Rating-Klassen, High Yield) und
handelbare Anleihe-ETFs. Nur offizielle bzw. Anbieter-Quellen, nichts geschaetzt.

Quellen
- USA: Fed (H.15) ueber FRED, taeglich. Japan: Finanzministerium, taeglich. Euroraum: EZB-Zinskurve (AAA und alle
  Staaten), taeglich; einzelne Euro-Laender: EZB-Konvergenzrenditen 10 J., monatlich. Kanada: Bank of Canada (Valet),
  taeglich. Australien: RBA Tabelle F2, taeglich. Schweiz: SNB, monatlich. Grossbritannien: Bank of England
  (Kassazinskurve, Monatsende). China: ChinaBond (Kurve des Finanzministeriums), taeglich.
- Unternehmensanleihen: Moody's Aaa/Baa (FRED, taeglich seit 1986) und ICE-BofA-Indizes je Rating (FRED stellt nur die
  letzten rund 3 Jahre bereit), Rendite und Risikoaufschlag (OAS).
- ETFs: Kurse (bereinigt um Ausschuettungen = Gesamtertrag) von Yahoo; Duration, Rendite, Spread, Kosten von iShares.

Kennzahlen fuer Staatsanleihen (Rechenwerte, ausdruecklich so gekennzeichnet): fuer eine Anleihe zum Nennwert
(Kupon = heutige Rendite, jaehrliche Zahlung) mit genau dieser Restlaufzeit: Macaulay-Duration, modifizierte
Duration, Konvexitaet, DV01 und Kursaenderung bei +/- 1 Prozentpunkt. Unter 1 Jahr: Nullkupon.

Aufruf: python3 -W ignore anleihen.py [--cache] -> output/anleihen/index.json und output/anleihen/<id>.json
"""
from __future__ import annotations

import io
import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

import data_sources as ds

HERE = Path(__file__).parent
OUT = HERE / "output" / "anleihen"
UA = {"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"}
CB = "https://yield.chinabond.com.cn/cbweb-czb-web/czb/"

# Staatsanleihen: (Land-ID, Anzeigename, Waehrung, Quelle, Laufzeiten fuer Einzelwerte)
LAENDER = [
    ("us", "USA", "USD", "Fed H.15 (FRED), täglich", [0.25, 1, 2, 5, 10, 30]),
    ("jp", "Japan", "JPY", "Finanzministerium Japan, täglich", [1, 2, 5, 10, 20, 30, 40]),
    ("ea", "Euroraum AAA", "EUR", "EZB-Zinskurve (AAA-Staaten), täglich", [0.25, 1, 2, 5, 10, 30]),
    ("eaall", "Euroraum alle Staaten", "EUR", "EZB-Zinskurve (alle Euro-Staaten), täglich", [2, 10, 30]),
    ("gb", "Großbritannien", "GBP", "Bank of England, Kassazinskurve, Monatsende", [2, 5, 10, 30]),
    ("ca", "Kanada", "CAD", "Bank of Canada (Valet), täglich", [2, 5, 10, 30]),
    ("au", "Australien", "AUD", "RBA Tabelle F2, täglich", [2, 3, 5, 10]),
    ("ch", "Schweiz", "CHF", "SNB, Kassazinssätze Eidgenossen, monatlich", [1, 2, 5, 10, 30]),
    ("cn", "China", "CNY", "ChinaBond (Kurve des Finanzministeriums), täglich", [1, 2, 5, 10, 30]),
]
EURO10 = [("de", "Deutschland"), ("fr", "Frankreich"), ("it", "Italien"), ("es", "Spanien"), ("nl", "Niederlande"),
          ("be", "Belgien"), ("at", "Österreich"), ("pt", "Portugal"), ("gr", "Griechenland"), ("ie", "Irland"),
          ("fi", "Finnland")]
FRED_US = {1 / 12: "DGS1MO", 0.25: "DGS3MO", 0.5: "DGS6MO", 1: "DGS1", 2: "DGS2", 3: "DGS3", 5: "DGS5", 7: "DGS7",
           10: "DGS10", 20: "DGS20", 30: "DGS30"}
ECB_LZ = {0.25: "3M", 0.5: "6M", 1: "1Y", 2: "2Y", 3: "3Y", 5: "5Y", 7: "7Y", 10: "10Y", 15: "15Y", 20: "20Y", 30: "30Y"}
BOC = {2: "BD.CDN.2YR.DQ.YLD", 3: "BD.CDN.3YR.DQ.YLD", 5: "BD.CDN.5YR.DQ.YLD", 7: "BD.CDN.7YR.DQ.YLD",
       10: "BD.CDN.10YR.DQ.YLD", 30: "BD.CDN.LONG.DQ.YLD"}
# Unternehmensanleihen-Indizes: (id, Name, Untergruppe, FRED-Rendite, FRED-Aufschlag (OAS) oder None)
KORP = [
    ("moody_aaa", "Moody's Aaa Unternehmensanleihen", "USA Investment Grade", "DAAA", None),
    ("moody_baa", "Moody's Baa Unternehmensanleihen", "USA Investment Grade", "DBAA", None),
    ("ice_ig", "ICE BofA US Unternehmensanleihen (alle IG)", "USA Investment Grade", "BAMLC0A0CMEY", "BAMLC0A0CM"),
    ("ice_aaa", "ICE BofA US AAA", "USA Investment Grade", "BAMLC0A1CAAAEY", "BAMLC0A1CAAA"),
    ("ice_aa", "ICE BofA US AA", "USA Investment Grade", "BAMLC0A2CAAEY", "BAMLC0A2CAA"),
    ("ice_a", "ICE BofA US A", "USA Investment Grade", "BAMLC0A3CAEY", "BAMLC0A3CA"),
    ("ice_bbb", "ICE BofA US BBB", "USA Investment Grade", "BAMLC0A4CBBBEY", "BAMLC0A4CBBB"),
    ("ice_hy", "ICE BofA US High Yield (alle)", "USA High Yield", "BAMLH0A0HYM2EY", "BAMLH0A0HYM2"),
    ("ice_bb", "ICE BofA US BB", "USA High Yield", "BAMLH0A1HYBBEY", "BAMLH0A1HYBB"),
    ("ice_b", "ICE BofA US B", "USA High Yield", "BAMLH0A2HYBEY", "BAMLH0A2HYB"),
    ("ice_ccc", "ICE BofA US CCC und schlechter", "USA High Yield", "BAMLH0A3HYCEY", "BAMLH0A3HYC"),
    ("ice_euhy", "ICE BofA Euro High Yield", "Europa", "BAMLHE00EHYIEY", "BAMLHE00EHYIOAS"),
    ("ice_em", "ICE BofA Schwellenländer Unternehmensanleihen", "Schwellenländer", "BAMLEMCBPIEY", "BAMLEMCBPIOAS"),
]
# ETFs: (Ticker, iShares-Portfolio-ID oder None, Untergruppe)
ETFS = [("SHV", "239466", "Staatsanleihen USA"), ("SHY", "239452", "Staatsanleihen USA"),
        ("IEI", "239455", "Staatsanleihen USA"), ("IEF", "239456", "Staatsanleihen USA"),
        ("TLT", "239454", "Staatsanleihen USA"), ("GOVT", "239468", "Staatsanleihen USA"),
        ("TIP", "239467", "Inflationsgeschützt"), ("FLOT", "239534", "Variabel verzinst"),
        ("AGG", "239458", "Gesamtmarkt USA"), ("LQD", "239566", "Unternehmen Investment Grade"),
        ("HYG", "239565", "Unternehmen High Yield"), ("USHY", "291299", "Unternehmen High Yield"),
        ("EMB", "239572", "Schwellenländer"), ("CEMB", "239525", "Schwellenländer"),
        ("MUB", "239766", "Kommunen USA"), ("IGOV", "239830", "Staatsanleihen international"),
        ("IAGG", "279626", "Gesamtmarkt international"), ("CBON", None, "Staatsanleihen China")]
CBON_NAME = "VanEck China Bond ETF"
# SEC-Serien der iShares-ETFs (Pflichtmeldung N-PORT: jede Anleihe mit Emittent, vierteljaehrlich oeffentlich, ca. 2 Monate spaeter)
NPORT = {"LQD": "S000004361", "HYG": "S000016772", "USHY": "S000059297", "EMB": "S000019798", "MUB": "S000018861"}


# ---------------------------------------------------------------- Laden
def _raw(name: str, url: str, refresh: bool, post: bool = False, kopf: dict | None = None) -> bytes:
    """Zwischenspeicher wie data_sources._cached (20 Std.; offline der letzte Stand), auch fuer JSON und POST."""
    path = ds.CACHE / name
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < 20 * 3600:
        return path.read_bytes()
    try:
        req = urllib.request.Request(url, headers=kopf or UA, data=b"" if post else None)
        raw = urllib.request.urlopen(req, timeout=120).read()
        if len(raw) < 20:
            raise ValueError(f"Leere Antwort von {url[:60]}")
        path.with_suffix(".tmp").write_bytes(raw)
        path.with_suffix(".tmp").replace(path)
        return raw
    except Exception as e:
        if path.exists():
            ds.note_fallback(path, e)
            return path.read_bytes()
        raise


def kurve_us(refresh: bool) -> dict[float, pd.Series]:
    return {lz: ds.fred(sid, refresh) for lz, sid in FRED_US.items()}


def kurve_jp(refresh: bool) -> dict[float, pd.Series]:
    base = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/"
    parts = []
    for name, url in (("mof_jgb_all.csv", base + "historical/jgbcme_all.csv"), ("mof_jgb_cur.csv", base + "jgbcme.csv")):
        txt = _raw(name, url, refresh).decode("utf-8-sig", "ignore")
        d = pd.read_csv(io.StringIO(txt), skiprows=1, na_values=["-"])
        d.index = pd.to_datetime(d["Date"], format="%Y/%m/%d", errors="coerce")
        parts.append(d[d.index.notna()])
    d = pd.concat(parts)
    d = d[~d.index.duplicated(keep="last")].sort_index()
    return {float(c[:-1]): pd.to_numeric(d[c], errors="coerce").dropna() for c in d.columns if c.endswith("Y")}


def kurve_ecb(refresh: bool, alle: bool) -> dict[float, pd.Series]:
    typ = "G_N_C" if alle else "G_N_A"
    return {lz: ds.ecb("YC", f"B.U2.EUR.4F.{typ}.SV_C_YM.SR_{k}", refresh) for lz, k in ECB_LZ.items()}


def kurve_ca(refresh: bool) -> dict[float, pd.Series]:
    raw = _raw("boc_benchmark_alle.csv", "https://www.bankofcanada.ca/valet/observations/" + ",".join(BOC.values())
               + "/csv?start_date=1990-01-01", refresh).decode("utf-8-sig")
    body = raw[raw.index('"OBSERVATIONS"') + len('"OBSERVATIONS"'):].strip()
    d = pd.read_csv(io.StringIO(body))
    d.index = pd.to_datetime(d["date"])
    return {float(lz): pd.to_numeric(d[sid], errors="coerce").dropna() for lz, sid in BOC.items() if sid in d}


def kurve_au(refresh: bool) -> dict[float, pd.Series]:
    raw = _raw("rba_f2.csv", "https://www.rba.gov.au/statistics/tables/csv/f2-data.csv", refresh).decode("utf-8-sig", "ignore")
    lines = raw.splitlines()
    titles = lines[1].split(",")
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Series ID")) + 1
    d = pd.read_csv(io.StringIO("\n".join(lines[start:])), header=None, names=range(len(titles)))
    d.index = pd.to_datetime(d[0], format="%d-%b-%Y", errors="coerce")
    d = d[d.index.notna()]
    out = {}
    for lz in (2, 3, 5, 10):
        col = next(i for i, ti in enumerate(titles) if ti.strip() == f"Australian Government {lz} year bond")
        out[float(lz)] = pd.to_numeric(d[col], errors="coerce").dropna()
    return out


def kurve_ch(refresh: bool) -> dict[float, pd.Series]:
    d = pd.read_csv(io.BytesIO(_raw("snb_rendeiduebm.csv", "https://data.snb.ch/api/cube/rendeiduebm/data/csv/en", refresh)),
                    sep=";", skiprows=3)
    d = d[d["D0"] == "CHF"]
    d["Date"] = pd.to_datetime(d["Date"], format="%Y-%m") + pd.offsets.MonthEnd(0)
    out = {}
    for lz in sorted({int(x[:-1]) for x in d["D1"].unique() if str(x).endswith("J") and str(x)[:-1].isdigit()}):
        out[float(lz)] = pd.to_numeric(d[d["D1"] == f"{lz}J"].set_index("Date")["Value"], errors="coerce").dropna()
    return out


def kurve_gb(refresh: bool) -> dict[float, pd.Series]:
    import makro_daten as md
    return {float(lz): s for lz, s in md.yields_gb(refresh).items()}


def kurve_cn(refresh: bool) -> tuple[dict[float, pd.Series], list]:
    """Historie je Schluesselaufzeit (taeglich) und die heutige volle Kurve."""
    out = {}
    for lz in (1, 2, 3, 5, 7, 10, 30):
        j = json.loads(_raw(f"chinabond_{lz}.json", CB + f"czbQueryYz?zblx=yz&gjqx={lz}&startTime=2010-01-01&endTime="
                            + time.strftime("%Y-%m-%d") + "&locale=en_US&qxmc=1", refresh, post=True))
        pts = j[0]["seriesData"]
        s = pd.Series([p[1] for p in pts], index=pd.to_datetime([p[0] for p in pts], unit="ms") + pd.Timedelta(hours=8))
        out[float(lz)] = s.dropna()
    j = json.loads(_raw("chinabond_kurve.json", CB + "czbChartSearch?locale=en_US", refresh, post=True))
    kurve = next(x for x in j if x["ycDefId"] == "2c9081e50a2f9606010a3068cae70001")
    return out, [[float(a), float(b)] for a, b in kurve["seriesData"]]


def euro10(cc: str, refresh: bool) -> pd.Series:
    s = ds.ecb("IRS", f"M.{cc.upper()}.L.L40.CI.0000.EUR.N.Z", refresh)
    s.index = s.index + pd.offsets.MonthEnd(0)
    return s


def ishares(refresh: bool) -> dict:
    raw = _raw("ishares_screener.json", "https://www.ishares.com/us/product-screener/product-screener-v3.1.jsn?dcrPath="
               "/templatedata/config/product-screener-v3/data/en/us-ishares/ishares-product-screener-backend-config"
               "&siteEntryPassthrough=true", refresh)
    return json.loads(raw)


def ishares_seite(pid: str, pfad: str, refresh: bool) -> dict:
    """Produktseite: gewichtete mittlere Restlaufzeit, Kupon, Zahl der Positionen (stehen nicht in der Uebersicht)."""
    import html
    import re
    s = html.unescape(_raw(f"ishares_{pid}.html", "https://www.ishares.com" + pfad.replace(" ", "%20"), refresh)
                      .decode("utf-8", "ignore"))
    out = {}
    for key, lab in (("wam", "Weighted Avg Maturity"), ("kupon", "Weighted Avg Coupon"), ("n_pos", "Number of Holdings")):
        m = re.search(r'"label":"%s","formattedValue":"([^"]*)"' % re.escape(lab), s)
        if m:
            v = re.sub(r"[^0-9.\-]", "", m.group(1))
            try:
                out[key] = float(v)
            except ValueError:
                pass
    return out


def _norm(n: str) -> str:
    """Firmenname vergleichbar machen (nur fuer exakte Gleichheit, keine unscharfe Suche)."""
    import re
    n = re.sub(r"[^a-z0-9 ]", " ", (n or "").lower().replace("&", " and "))
    weg = {"inc", "corp", "corporation", "co", "company", "ltd", "llc", "lp", "plc", "sa", "ag", "nv", "the", "holdings", "holding",
           "group", "class", "a", "b", "c", "and", "com", "cos"}
    return " ".join(w for w in n.split() if w not in weg)


def nport(sym: str, refresh: bool) -> dict | None:
    """Positionen des ETFs aus der juengsten N-PORT-Meldung bei der SEC: jede Anleihe mit Emittent, Kupon, Faelligkeit."""
    import re
    import xml.etree.ElementTree as ET
    import firmen
    sid = NPORT.get(sym)
    if not sid:
        return None
    kopf = {"User-Agent": firmen.SEC_UA}
    atom = _raw(f"nport_{sym}.atom", "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=" + sid
                + "&type=NPORT-P&dateb=&owner=include&count=10&output=atom", refresh, kopf=kopf).decode("utf-8", "ignore")
    m = re.search(r"<filing-href>(https://www\.sec\.gov/Archives/edgar/data/(\d+)/(\d+)/)", atom)
    if not m:
        raise ValueError(f"{sym}: keine N-PORT-Meldung gefunden")
    xml = _raw(f"nport_{sym}_{m.group(3)}.xml", m.group(1) + "primary_doc.xml", refresh, kopf=kopf)
    root = ET.fromstring(xml)
    ns = {"n": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}
    q = (lambda t: "n:" + t) if ns else (lambda t: t)

    def txt(e, pfad):
        x = e.find("/".join(q(t) for t in pfad.split("/")), ns)
        return x.text.strip() if x is not None and x.text else None
    stand = txt(root, "formData/genInfo/repPdDate")
    sid_doc = txt(root, "formData/genInfo/seriesId")
    if sid_doc and sid_doc != sid:
        raise ValueError(f"{sym}: Meldung gehoert zu {sid_doc}, nicht zu {sid}")
    pos, emi = [], {}
    for inv in root.iter(("{%s}" % ns["n"] if ns else "") + "invstOrSec"):
        pct = txt(inv, "pctVal")
        if pct is None or txt(inv, "assetCat") not in ("DBT", None) and txt(inv, "debtSec/maturityDt") is None:
            continue
        name = txt(inv, "title") or txt(inv, "name") or "?"
        p = round(float(pct), 4)
        kup = txt(inv, "debtSec/annualizedRt")
        pos.append([name, txt(inv, "cusip"), None if kup is None else round(float(kup), 3), txt(inv, "debtSec/maturityDt"), p,
                    txt(inv, "invCountry"), 1 if txt(inv, "debtSec/isDefault") == "Y" else 0])
        lei = txt(inv, "lei")
        k = lei if lei and lei != "N/A" else _norm(txt(inv, "name") or name)
        e = emi.setdefault(k, {"name": txt(inv, "name") or name, "titel": name, "lei": lei if lei and lei != "N/A" else None,
                               "anteil": 0.0, "n": 0})
        e["anteil"] += p
        e["n"] += 1
    if not pos:
        raise ValueError(f"{sym}: Meldung ohne Positionen")
    pos.sort(key=lambda x: -x[4])
    firmen_idx = {}
    fi = Path(__file__).resolve().parent / "output" / "firmen_index.json"
    if fi.exists():
        for f in json.loads(fi.read_text()).get("firms", []):
            firmen_idx.setdefault(_norm(f.get("n")), f.get("t"))
    top = sorted(emi.values(), key=lambda e: -e["anteil"])[:30]
    for e in top:
        e["anteil"] = round(e["anteil"], 3)
        t = firmen_idx.get(_norm(e["titel"])) or firmen_idx.get(_norm(e["name"]))
        if t:
            e["ticker"] = t
    gew = sum(x[4] for x in pos if x[2] is not None)
    return {"stand": stand, "quelle": m.group(1) + "primary_doc.xml", "n": len(pos), "n_emittenten": len(emi),
            "ausgefallen": sum(x[6] for x in pos), "anteil_ausgefallen": round(sum(x[4] for x in pos if x[6]), 3),
            "kupon_mittel": round(sum(x[2] * x[4] for x in pos if x[2] is not None) / gew, 3) if gew else None,
            "top": top, "pos": pos}


def etf_kurs(sym: str) -> pd.Series:
    import yfinance as yf
    px = yf.download(sym, start="2002-01-01", progress=False, auto_adjust=False)
    px.columns = [c[0] if isinstance(c, tuple) else c for c in px.columns]
    s = px["Adj Close"].dropna()
    if len(s) < 250:
        raise ValueError(f"{sym}: nur {len(s)} Kurstage")
    return s


# ---------------------------------------------------------------- Rechnen
def kennzahlen(y_pct: float, lz: float) -> dict:
    """Anleihe zum Nennwert 100, Kupon = Rendite, jaehrliche Zahlung, Restlaufzeit lz Jahre (unter 1 J.: Nullkupon).
    Rueckgabe: Macaulay-Duration, modifizierte Duration, Konvexitaet, DV01 (je 100 Nennwert), Kurs bei +/-1 Pp."""
    y = y_pct / 100
    if lz < 1:
        cf, t = np.array([100.0 if y <= -1 else 100 * (1 + y) ** lz]), np.array([lz])
    else:
        n = int(round(lz))
        t = np.arange(1, n + 1, dtype=float)
        cf = np.full(n, 100 * y)
        cf[-1] += 100

    def preis(r):
        return float(np.sum(cf / (1 + r) ** t))
    p = preis(y)
    mac = float(np.sum(t * cf / (1 + y) ** t) / p)
    mod = mac / (1 + y)
    konv = float(np.sum(t * (t + 1) * cf / (1 + y) ** (t + 2)) / p)
    return {"preis": round(p, 4), "mac": round(mac, 2), "mod": round(mod, 2), "konv": round(konv, 1),
            "dv01": round(p * mod / 1e4, 4), "auf1": round(preis(y + 0.01) - p, 2), "ab1": round(preis(y - 0.01) - p, 2)}


def _woche(s: pd.Series, ab: str = "1990-01-01") -> pd.Series:
    s = s[s.index >= ab].dropna()
    if len(s) and (s.index.to_series().diff().dt.days.median() or 30) < 20:   # taeglich -> letzter Wert je Woche
        s = s.resample("W-FRI").last().dropna()
    return s


def _aenderung(s: pd.Series, tage: int) -> float | None:
    if s.empty:
        return None
    alt = s[s.index <= s.index[-1] - pd.Timedelta(days=tage)]
    return None if alt.empty else round(float((s.iloc[-1] - alt.iloc[-1]) * 100), 0)   # Basispunkte


def _perz(s: pd.Series, jahre: int = 10) -> float | None:
    x = s[s.index >= s.index[-1] - pd.DateOffset(years=jahre)]
    return None if len(x) < 20 else round(float((x < x.iloc[-1]).mean() * 100), 0)


def _ser(s: pd.Series, nd: int = 3) -> tuple[list, list]:
    return [d.strftime("%Y-%m-%d") for d in s.index], [round(float(v), nd) for v in s.values]


def lz_name(lz: float) -> str:
    if lz < 1:
        return f"{round(lz * 12)} Monate"
    return f"{int(lz)} Jahr" + ("" if lz == 1 else "e")


def eintrag_rendite(eid, name, gruppe, sub, quelle, s: pd.Series, lz: float | None, extra: dict | None = None) -> dict:
    s = s.dropna().sort_index()
    w = _woche(s)
    t, y = _ser(w)
    d = {"id": eid, "name": name, "gruppe": gruppe, "sub": sub, "quelle": quelle, "lz": lz,
         "y": round(float(s.iloc[-1]), 3), "stand": str(s.index[-1].date()), "d1m": _aenderung(s, 30),
         "d1y": _aenderung(s, 365), "perz10": _perz(s), "max52": round(float(s[s.index > s.index[-1] - pd.Timedelta(days=365)].max()), 3),
         "min52": round(float(s[s.index > s.index[-1] - pd.Timedelta(days=365)].min()), 3), "t": t, "yv": y,
         "kz": kennzahlen(float(s.iloc[-1]), lz) if lz else None}
    d.update(extra or {})
    return d


def schreibe(d: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / f"{d['id']}.json.tmp"
    tmp.write_text(json.dumps(d, separators=(",", ":"), ensure_ascii=False))
    tmp.replace(OUT / f"{d['id']}.json")


def main(refresh: bool = True) -> int:
    t0 = time.time()
    items, kurven, fehler = [], {}, []
    loader = {"us": kurve_us, "jp": kurve_jp, "ea": lambda r: kurve_ecb(r, False), "eaall": lambda r: kurve_ecb(r, True),
              "gb": kurve_gb, "ca": kurve_ca, "au": kurve_au, "ch": kurve_ch}
    de10 = None
    for cid, land, cur, quelle, lzs in LAENDER:
        try:
            if cid == "cn":
                k, voll = kurve_cn(refresh)
            else:
                k, voll = loader[cid](refresh), None
            k = {lz: s.sort_index() for lz, s in k.items() if len(s.dropna())}
            stand = max(s.index[-1] for s in k.values())
            heute = [[lz, round(float(s.iloc[-1]), 3)] for lz, s in sorted(k.items()) if s.index[-1] >= stand - pd.Timedelta(days=45)]
            vj = []
            for lz, s in sorted(k.items()):
                a = s[s.index <= stand - pd.Timedelta(days=365)]
                if len(a) and a.index[-1] >= stand - pd.Timedelta(days=410):
                    vj.append([lz, round(float(a.iloc[-1]), 3)])
            kurven[cid] = {"land": land, "cur": cur, "quelle": quelle, "stand": str(stand.date()), "heute": heute,
                           "vorjahr": vj, "voll": voll}
            for lz in lzs:
                if lz not in k:
                    fehler.append(f"{land} {lz_name(lz)}: keine Reihe")
                    continue
                d = eintrag_rendite(f"{cid}_{str(lz).replace('.', '_')}", f"{land} {lz_name(lz)}", "staat", land, quelle,
                                    k[lz], lz, {"land": land, "cur": cur})
                schreibe(d)
                items.append(d)
        except Exception as e:
            fehler.append(f"{land}: {type(e).__name__} {str(e)[:100]}")
            print(f"{land}: FEHLER {type(e).__name__} {e}")
    for cc, land in EURO10:
        try:
            s = euro10(cc, refresh)
            if cc == "de":
                de10 = s
            ex = {"land": land, "cur": "EUR"}
            if de10 is not None and cc != "de":
                sp = (s - de10).dropna()
                if len(sp):
                    ex["spread_de"] = round(float(sp.iloc[-1]) * 100, 0)
                    ex["spread_de_stand"] = str(sp.index[-1].date())
            d = eintrag_rendite(f"{cc}_10", f"{land} 10 Jahre", "staat", "Euro-Länder 10 Jahre",
                                "EZB-Konvergenzrendite 10 J. (Monatsmittel)", s, 10.0, ex)
            schreibe(d)
            items.append(d)
        except Exception as e:
            fehler.append(f"{land}: {type(e).__name__} {str(e)[:100]}")
    us10 = None
    try:
        us10 = ds.fred("DGS10", refresh)
    except Exception:
        pass
    for kid, name, sub, sid, oas in KORP:
        try:
            s = ds.fred(sid, refresh)
            ex = {}
            if oas:
                o = ds.fred(oas, refresh)
                ex.update(oas=round(float(o.iloc[-1]) * 100, 0), oas_stand=str(o.index[-1].date()),
                          oas_d1y=_aenderung(o, 365), oas_perz=_perz(o))
            elif us10 is not None:
                sp = (s - us10).dropna()
                ex.update(spread_us10=round(float(sp.iloc[-1]) * 100, 0))
            ex["hist_hinweis"] = ("FRED stellt die ICE-BofA-Reihen nur für die letzten rund 3 Jahre bereit."
                                  if sid.startswith("BAML") else None)
            d = eintrag_rendite(kid, name, "unternehmen", sub, f"FRED ({sid}" + (f", Aufschlag {oas}" if oas else "") + "), täglich",
                                s, None, ex)
            schreibe(d)
            items.append(d)
        except Exception as e:
            fehler.append(f"{name}: {type(e).__name__} {str(e)[:100]}")
    try:
        scr = ishares(refresh)
    except Exception as e:
        scr = {}
        fehler.append(f"iShares-Übersicht: {type(e).__name__} {str(e)[:80]}")
    r = lambda v, k: (v.get(k) or {}).get("r") if isinstance(v.get(k), dict) else None   # noqa: E731
    for sym, pid, sub in ETFS:
        try:
            px = etf_kurs(sym)
            v = scr.get(pid, {}) if pid else {}
            info = {"fonds": v.get("fundName") or (CBON_NAME if sym == "CBON" else sym), "isin": v.get("isin"),
                    "duration": r(v, "modelOad_effectiveDuration"), "ytm": r(v, "weightedAvgYieldToMaturity"),
                    "ytw": r(v, "yieldToWorst"), "oas": r(v, "optionAdjustedSpread"), "sec30": r(v, "thirtyDaySecYield"),
                    "ausschuettung12": r(v, "twelveMonTrlYield"), "ter": r(v, "fees"), "volumen": r(v, "totalNetAssetsFund"),
                    "stand_kz": (v.get("yieldToWorstAsOf") or {}).get("d") if isinstance(v.get("yieldToWorstAsOf"), dict) else None,
                    "seite": ("https://www.ishares.com" + v["productPageUrl"].replace(" ", "%20")) if v.get("productPageUrl") else None}
            if pid and v.get("productPageUrl"):
                try:
                    info.update(ishares_seite(pid, v["productPageUrl"], refresh))
                except Exception:
                    pass
            if pid and not v:
                fehler.append(f"{sym}: nicht in der iShares-Übersicht (nur Kurs)")
            heute = pd.Timestamp.now("UTC").tz_localize(None).normalize()
            px = px[px.index < heute]
            t, c = _ser(px, 4)
            ret = px.pct_change().dropna()
            j1 = px[px.index >= px.index[-1] - pd.Timedelta(days=365)]
            d = {"id": "etf_" + sym.lower(), "name": f"{sym} – {info['fonds']}", "gruppe": "etf", "sub": sub, "yahoo": sym,
                 "quelle": "Kurs: Yahoo (bereinigt um Ausschüttungen = Gesamtertrag); Kennzahlen: "
                 + ("iShares" if pid else "keine Anbieterdaten"), "stand": str(px.index[-1].date()), "t": t, "close": c,
                 "px": round(float(px.iloc[-1]), 2), "r1y": round(float(j1.iloc[-1] / j1.iloc[0] - 1) * 100, 1),
                 "vol": round(float(ret[-756:].std() * np.sqrt(252)) * 100, 1),
                 "mdd": round(float((px / px.cummax() - 1).min()) * 100, 1), "info": info, "kind": "anleihe"}
            if sym in NPORT:
                try:
                    d["positionen"] = nport(sym, refresh)
                except Exception as e:
                    fehler.append(f"{sym} Positionen (SEC N-PORT): {type(e).__name__} {str(e)[:80]}")
            schreibe(d)
            items.append(d)
        except Exception as e:
            fehler.append(f"{sym}: {type(e).__name__} {str(e)[:100]}")
            print(f"{sym}: FEHLER {type(e).__name__} {e}")
    idx_keys = ("id", "name", "gruppe", "sub", "y", "stand", "d1m", "d1y", "lz", "land", "oas", "spread_de", "yahoo", "px",
                "r1y", "info")
    index = {"erzeugt": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "fehler": fehler, "kurven": kurven,
             "items": [{k: (d.get(k) if k != "info" else {kk: d["info"].get(kk) for kk in ("duration", "ytm", "ter")})
                        for k in idx_keys if k in d} for d in items]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "index.json.tmp").write_text(json.dumps(index, separators=(",", ":"), ensure_ascii=False))
    (OUT / "index.json.tmp").replace(OUT / "index.json")
    n = {g: sum(1 for d in items if d["gruppe"] == g) for g in ("staat", "unternehmen", "etf")}
    print(f"Anleihen: {n} · Fehler {len(fehler)} · {time.time() - t0:.0f} s")
    for f in fehler:
        print("  -", f)
    return 0 if items else 1


if __name__ == "__main__":
    sys.exit(main(refresh="--cache" not in sys.argv))
