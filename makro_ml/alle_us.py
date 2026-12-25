"""Alle US-Aktien (NYSE und Nasdaq) ausserhalb der bisherigen Indizes, mit denselben Kennzahlen wie im Reiter
Unternehmensbewertung, dazu die Indizes Russell 2000, S&P MidCap 400 und S&P SmallCap 600.

Quellen (nur amtliche bzw. bereits genutzte):
  * Firmenliste: SEC company_tickers_exchange.json (Boerse je Ticker), je Firma die Angaben der SEC (Formular des
    juengsten Jahresberichts, Branchenschluessel SIC). Ohne Jahresbericht 10-K/20-F/40-F (z. B. Fonds) oder als
    Mantelgesellschaft (SIC 6770, SPAC) nicht aufgenommen. Ausserboerslich (OTC) bewusst nicht.
  * Indexmitglieder: juengste Monatsmeldung N-PORT der iShares-ETFs IWM (Russell 2000), IJH (S&P MidCap 400) und
    IJR (S&P SmallCap 600) bei der SEC (Stand = Meldestichtag, ca. 2 Monate alt). Die Positionslisten auf
    ishares.com werden an automatische Abrufe nicht ausgeliefert.
  * Zahlen, Kurse, Schaetzungen, Leerverkaeufe: genau die Rechnung von firmen.py (firmen.firma_rechnen).

Getrennt vom bisherigen Bestand: eigene Dateien output/firmen_us_index.json und output/firmen_us/<Gruppe>.json.
firmen_index.json, die Kauf-/Verkaufs-Einordnung (aktien_signal.py), Insider und Plausibilitaetspruefung bleiben
unveraendert auf den bisherigen 901 Firmen.

Aufruf:  python alle_us.py            Tageslauf (SEC-Zwischenspeicher bis 14 Tage, Rest aus dem Speicher)
         python alle_us.py --fuellen  nur Zwischenspeicher fuellen (erster Lauf, mehrere Stunden)
"""
from __future__ import annotations

import json
import re
import sys
import time
import zlib

import pandas as pd

import data_sources as ds
import firmen

OUT = firmen.OUT
CACHE = ds.CACHE / "alle_us"
CTE_URL = "https://www.sec.gov/files/company_tickers_exchange.json"
BOERSEN = ("NYSE", "Nasdaq", "CBOE", "TXSE")   # regulierte US-Boersen (laut SEC); ausserboerslich (OTC) nicht
SEC_ALTER_TAGE = 14            # SEC-Zahlen je Firma hoechstens so alt (bisheriger Bestand: 6 Tage)
SUB_ALTER_TAGE = 30            # Firmenangaben der SEC (Formular, SIC)
FWD_ALTER_TAGE = 7             # Analystenschaetzung (Yahoo) je Firma
GRUPPEN = 64                   # Datei-Gruppen output/firmen_us/u000.json ... (Firma -> Gruppe fest ueber crc32; Artifact hoechstens 512 Dateien)
WORKERS = 3                    # gleichzeitige Firmen (SEC: hoechstens 3 parallel)
MIN_FIRMEN = 3000              # weniger Firmen mit Daten: alten Stand nicht ueberschreiben

# Indizes aus der N-PORT-Meldung je ETF (Serien-Nummer laut SEC company_tickers_mf.json)
ETF_INDEX = {"R2K": ("IWM", "S000004344", "Russell 2000"), "MID": ("IJH", "S000004307", "S&P MidCap 400"),
             "SML": ("IJR", "S000004313", "S&P SmallCap 600")}
US_ALLE = ("USA", "US-Gesamtmarkt (NYSE, Nasdaq, Cboe, Texas)")

# Kein Stammaktien-Ticker: Vorzugsaktien (-P..), Optionsscheine, Einheiten, Bezugsrechte
_KEINE_AKTIE = re.compile(r"(-P[A-Z]*|-WT[A-Z]?|-WS[A-Z]?|-U|-UN|-R|-RT|\.U|\.WS)$")
_NASDAQ5 = set("WURPONMGHI")   # 5. Buchstabe bei Nasdaq: Optionsschein, Einheit, Recht, Vorzugsaktie, Wandelanleihe (L = Sonderfall wie GOOGL bleibt)

# SIC-Schluessel -> Sektor (GICS-Bezeichnungen wie im bisherigen Reiter; Naeherung ueber die SEC-Branche)
_SIC = [((100, 999), "Consumer Staples"), ((1000, 1099), "Materials"), ((1200, 1399), "Energy"),
        ((1400, 1499), "Materials"), ((1500, 1799), "Industrials"), ((2000, 2199), "Consumer Staples"),
        ((2200, 2399), "Consumer Discretionary"), ((2400, 2499), "Materials"), ((2500, 2599), "Consumer Discretionary"),
        ((2600, 2699), "Materials"), ((2700, 2799), "Communication Services"), ((2800, 2829), "Materials"),
        ((2830, 2836), "Health Care"), ((2837, 2899), "Materials"), ((2900, 2999), "Energy"),
        ((3000, 3399), "Materials"), ((3400, 3569), "Industrials"), ((3570, 3579), "Information Technology"),
        ((3580, 3599), "Industrials"), ((3600, 3629), "Industrials"), ((3630, 3659), "Consumer Discretionary"),
        ((3660, 3699), "Information Technology"), ((3700, 3719), "Consumer Discretionary"), ((3720, 3799), "Industrials"),
        ((3800, 3829), "Information Technology"), ((3830, 3859), "Health Care"), ((3860, 3899), "Consumer Discretionary"),
        ((3900, 3999), "Consumer Discretionary"), ((4000, 4799), "Industrials"), ((4800, 4899), "Communication Services"),
        ((4900, 4949), "Utilities"), ((4950, 4959), "Industrials"), ((4960, 4999), "Utilities"),
        ((5000, 5199), "Industrials"), ((5200, 5399), "Consumer Discretionary"), ((5400, 5499), "Consumer Staples"),
        ((5500, 5799), "Consumer Discretionary"), ((5800, 5899), "Consumer Discretionary"), ((5900, 5911), "Consumer Staples"),
        ((5912, 5912), "Consumer Staples"), ((5913, 5999), "Consumer Discretionary"), ((6000, 6499), "Financials"),
        ((6500, 6553), "Real Estate"), ((6700, 6799), "Financials"), ((6798, 6798), "Real Estate"),
        ((7000, 7099), "Consumer Discretionary"), ((7200, 7299), "Consumer Discretionary"),
        ((7300, 7369), "Industrials"), ((7370, 7379), "Information Technology"), ((7380, 7399), "Industrials"),
        ((7500, 7599), "Consumer Discretionary"), ((7800, 7899), "Communication Services"),
        ((7900, 7999), "Consumer Discretionary"), ((8000, 8099), "Health Care"), ((8100, 8299), "Consumer Discretionary"),
        ((8700, 8710), "Industrials"), ((8711, 8713), "Industrials"), ((8730, 8734), "Health Care"),
        ((8740, 8799), "Industrials")]


# SIC 6221 (Rohstoffkontrakte): fast nur boersengehandelte Produkte (Gold-, Oel-, Bitcoin-, Waehrungs-Trusts), die
# einen 10-K einreichen, aber keine Firmen sind; echte Firmen derselben SIC-Nummer (z. B. Antalpha) bleiben
FONDS_NAME = re.compile(r"TRUST|FUND|\bETF\b|\bLP\b|SHARES|BITCOIN|ETHER|SOLANA|XRP|CRYPTO|INDEX", re.I)


def sektor(sic) -> str:
    """Sektor aus dem SIC-Schluessel der SEC (REITs 6798 = Immobilien, Vorrang vor 6700-6799)."""
    try:
        s = int(sic)
    except (TypeError, ValueError):
        return "–"
    if s == 6798:
        return "Real Estate"
    for (a, b), name in _SIC:
        if a <= s <= b:
            return name
    return "–"


def gruppe(t: str) -> str:
    return f"u{zlib.crc32(t.encode()) % GRUPPEN:03d}"


def _json_cache(name: str, url: str, max_tage: float, kopf: dict | None = None) -> dict:
    p = CACHE / name
    if p.exists() and time.time() - p.stat().st_mtime < max_tage * 86400:
        return json.loads(p.read_text())
    try:
        raw = firmen._get(url, (kopf or {}).get("User-Agent", firmen.SEC_UA))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        return json.loads(raw)
    except Exception:
        if p.exists():
            return json.loads(p.read_text())
        raise


def stamm_ticker(tickers: list[tuple[str, str]]) -> str | None:
    """Erster Ticker einer Firma (Reihenfolge der SEC-Datei), der eine Stammaktie ist; sonst None."""
    for t, b in tickers:
        if _KEINE_AKTIE.search(t):
            continue
        if b == "Nasdaq" and len(t) == 5 and t[-1] in _NASDAQ5:
            continue
        return t
    return None


def submission(cik: int) -> dict:
    """Formular des juengsten Jahresberichts, SIC, Name (SEC submissions; Zwischenspeicher SUB_ALTER_TAGE)."""
    p = CACHE / "sub" / f"{cik}.json"
    if p.exists() and time.time() - p.stat().st_mtime < SUB_ALTER_TAGE * 86400:
        return json.loads(p.read_text())
    try:
        s = json.loads(firmen._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", firmen.SEC_UA))
        time.sleep(0.12)
    except Exception:
        if p.exists():
            return json.loads(p.read_text())
        raise
    rec = s.get("filings", {}).get("recent", {})
    forms, dates = rec.get("form", []), rec.get("filingDate", [])
    form = next((f for f in forms if f in ("10-K", "20-F", "40-F")), None)
    last = next((d for f, d in zip(forms, dates) if f in ("10-K", "20-F", "40-F", "10-Q", "6-K")), None)
    out = {"form": form, "sic": s.get("sic"), "sic_txt": s.get("sicDescription"), "name": s.get("name"),
           "fye": s.get("fiscalYearEnd"), "letzte": last, "land": (s.get("addresses", {}).get("business") or {}).get("stateOrCountry")}
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out))
    return out


def _norm(n: str) -> str:
    """Firmenname vergleichbar: ohne Staatskuerzel der SEC (/DE/, \\MD\\), Apostroph, Rechtsform und Fuellwoerter."""
    n = re.sub(r"\s*[/\\][a-z]{2,3}[/\\]?\s*$", " ", (n or "").lower())
    n = re.sub(r"[\'’`]", "", n).replace("&", " and ")
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    weg = {"inc", "corp", "corporation", "co", "company", "ltd", "llc", "lp", "plc", "sa", "ag", "nv", "the", "holdings",
           "holding", "group", "class", "a", "b", "c", "com", "cos", "incorporated", "limited", "new", "common", "stock", "cl", "shs"}
    return " ".join(w for w in n.split() if w not in weg)


def nport_mitglieder(sym: str, sid: str) -> tuple[list[dict], str, str]:
    """Aktienpositionen der juengsten N-PORT-Meldung eines ETFs: Name, CUSIP, Ticker (falls gemeldet)."""
    import xml.etree.ElementTree as ET
    atom = firmen._get("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=" + sid +
                       "&type=NPORT-P&dateb=&owner=include&count=10&output=atom", firmen.SEC_UA).decode("utf-8", "ignore")
    m = re.search(r"<filing-href>(https://www\.sec\.gov/Archives/edgar/data/\d+/(\d+)/)", atom)
    if not m:
        raise ValueError(f"{sym}: keine N-PORT-Meldung")
    p = CACHE / f"nport_{sym}_{m.group(2)}.xml"
    if p.exists():
        xml = p.read_bytes()
    else:
        xml = firmen._get(m.group(1) + "primary_doc.xml", firmen.SEC_UA)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(xml)
    root = ET.fromstring(xml)
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""

    def txt(e, tag):
        x = e.find(ns + tag)
        return x.text.strip() if x is not None and x.text else None
    gi = root.find(f"{ns}formData/{ns}genInfo")
    if gi is not None and txt(gi, "seriesId") not in (None, sid):
        raise ValueError(f"{sym}: Meldung gehoert zu {txt(gi, 'seriesId')}")
    stand = txt(gi, "repPdDate") if gi is not None else None
    pos = []
    for inv in root.iter(ns + "invstOrSec"):
        if txt(inv, "assetCat") != "EC" or (txt(inv, "units") or "NS") != "NS":
            continue
        idf = inv.find(ns + "identifiers")
        tk = None
        if idf is not None:
            x = idf.find(ns + "ticker")
            tk = x.get("value") if x is not None else None
        pos.append({"name": txt(inv, "name"), "titel": txt(inv, "title"), "cusip": txt(inv, "cusip"), "ticker": tk,
                    "land": txt(inv, "invCountry")})
    if len(pos) < 300:
        raise ValueError(f"{sym}: nur {len(pos)} Aktienpositionen")
    return pos, stand, m.group(1) + "primary_doc.xml"


def universum() -> tuple[pd.DataFrame, dict, list[str]]:
    """Neue Firmen (ausserhalb des bisherigen Bestands) und Indexmitglieder je neuem Index (Ticker, auch bisherige)."""
    hinweise: list[str] = []
    alt, _ = firmen.universe(False)
    alt_cik = {int(c) for c in alt["cik"] if int(c) < firmen.YAHOO_BASE}
    alt_t = set(alt["ticker"])
    cte = _json_cache("company_tickers_exchange.json", CTE_URL, 6)
    je_cik: dict[int, list] = {}
    namen: dict[int, str] = {}
    for cik, name, t, b in cte["data"]:
        if b in BOERSEN and t:
            je_cik.setdefault(int(cik), []).append((t.upper(), b))
            namen.setdefault(int(cik), name)
    rows, raus = [], {"bisheriger Bestand": 0, "kein Stammaktien-Ticker": 0, "kein Jahres- oder Quartalsbericht (z. B. Fonds)": 0,
                      "Mantelgesellschaft (SPAC)": 0,
                      "Rohstoff-, Krypto- oder Währungs-ETP bzw. strukturierter Trust (keine Aktie)": 0, "SEC-Angaben nicht abrufbar": 0}
    raus_info = {"neu an der Börse, noch ohne Jahresbericht (nur Kurs)": 0}
    t0 = time.time()
    for i, (cik, tl) in enumerate(je_cik.items()):
        if cik in alt_cik:
            raus["bisheriger Bestand"] += 1
            continue
        t = stamm_ticker(tl)
        if t is None:
            raus["kein Stammaktien-Ticker"] += 1
            continue
        t = t.replace("-", ".")   # wie im bisherigen Bestand (BRK.B)
        if t in alt_t:
            raus["bisheriger Bestand"] += 1
            continue
        try:
            s = submission(cik)
        except Exception:
            raus["SEC-Angaben nicht abrufbar"] += 1
            continue
        sic = str(s.get("sic") or "")
        if sic == "6189" or (sic == "6221" and FONDS_NAME.search(s.get("name") or "")):
            raus["Rohstoff-, Krypto- oder Währungs-ETP bzw. strukturierter Trust (keine Aktie)"] += 1
            continue
        if sic == "6770":
            raus["Mantelgesellschaft (SPAC)"] += 1
            continue
        if s.get("letzte") is None:   # weder Jahres- noch Quartalsbericht (Fonds, Trusts u. a.)
            raus["kein Jahres- oder Quartalsbericht (z. B. Fonds)"] += 1
            continue
        if s.get("form") not in ("10-K", "20-F", "40-F"):
            raus_info["neu an der Börse, noch ohne Jahresbericht (nur Kurs)"] += 1
        rows.append({"ticker": t, "name": namen[cik], "sector": sektor(s.get("sic")), "industry": s.get("sic_txt") or "",
                     "cik": cik, "idx": ["USA"], "form": s.get("form") or "kein 10-K", "boerse": dict(tl).get(t.replace(".", "-"), tl[0][1])})
        if i % 500 == 0:
            print(f"  Firmenliste {i}/{len(je_cik)} … {time.time() - t0:.0f} s", flush=True)
    neu = pd.DataFrame(rows)
    # Indexmitglieder: Ticker aus der Meldung, sonst ueber den Namen (SEC-Name bzw. bisheriger Bestand), sonst CUSIP
    name2t: dict[str, str] = {}
    for cik, tl in je_cik.items():
        t = stamm_ticker(tl)
        if t:
            name2t.setdefault(_norm(namen[cik]), t.replace("-", "."))
    for r in alt.itertuples():
        name2t.setdefault(_norm(r.name), r.ticker)
    cusip2t: dict[str, str] = {}
    mitglieder, stand, quelle = {}, {}, {}
    alle_t = set(neu["ticker"]) | alt_t if len(neu) else alt_t
    for key, (sym, sid, _n) in ETF_INDEX.items():
        try:
            pos, stand[key], quelle[key] = nport_mitglieder(sym, sid)
        except Exception as e:
            hinweise.append(f"{ETF_INDEX[key][2]}: Mitgliederliste nicht verfügbar ({type(e).__name__}: {str(e)[:60]})")
            continue
        for p in pos:   # Ticker aus IJH/IJR lernen (IWM meldet keine Ticker)
            if p["ticker"] and p["cusip"]:
                cusip2t.setdefault(p["cusip"][:6], p["ticker"].replace("-", ".").replace("/", "."))
        mitglieder[key] = pos
    zuordnung = {}
    for key, pos in mitglieder.items():
        ts, offen = [], 0
        for p in pos:
            t = (p["ticker"] or "").replace("/", ".").replace("-", ".") or None
            if not t or t not in alle_t:
                t = name2t.get(_norm(p["name"])) or name2t.get(_norm(p["titel"]))
            if (not t or t not in alle_t) and p["cusip"]:
                t = cusip2t.get(p["cusip"][:6])
            if t and t in alle_t:
                ts.append(t)
            else:
                offen += 1
        zuordnung[key] = {"t": sorted(set(ts)), "n_meldung": len(pos), "offen": offen, "stand": stand.get(key),
                          "quelle": quelle.get(key)}
        if offen:
            hinweise.append(f"{ETF_INDEX[key][2]}: {offen} von {len(pos)} Positionen keiner Firma zugeordnet "
                            "(seit dem Meldestichtag von der Börse genommen oder übernommen, ausserbörslich gehandelt, Bank ohne SEC-Berichte oder Name abweichend)")
    for key, z in zuordnung.items():
        ts = set(z["t"])
        if len(neu):
            neu["idx"] = [x + [key] if t in ts else x for t, x in zip(neu["ticker"], neu["idx"])]
    print("  Ausgeschlossen: " + ", ".join(f"{k} {v}" for k, v in raus.items()) + "; aufgenommen, aber "
          + ", ".join(f"{k} {v}" for k, v in raus_info.items()), flush=True)
    hinweise.append("Indexlisten: Stand der N-PORT-Meldung; seither von der Börse genommene oder übernommene Firmen fehlen "
                    "in der Zuordnung, Neuaufnahmen kommen mit der nächsten Meldung")
    return neu, {"zuordnung": zuordnung, "ausgeschlossen": raus, "ohne_jahresbericht": raus_info}, hinweise


def fuellen(neu: pd.DataFrame) -> None:
    """Nur den SEC-Zwischenspeicher fuellen (Zahlen, Berichte, Deckblatt), parallel mit WORKERS Prozessen (die
    Auswertung der SEC-Daten braucht Rechenzeit; Threads teilen sich einen Prozessorkern)."""
    import berichte
    firmen.SEC_MAX_AGE_DAYS = SEC_ALTER_TAGE
    firmen.FOREIGN_CIKS.update(int(c) for c, fm in zip(neu["cik"], neu["form"]) if fm in ("20-F", "40-F"))
    t0 = time.time()

    def eine(r):
        try:
            firmen.fundamentals(int(r.cik), refresh=False)
            reps = berichte.all_reports(int(r.cik))
            if reps:
                berichte.filing_tables(reps[-1].get("cik", int(r.cik)), reps[-1]["acc"])
        except Exception as e:
            print(f"  ! {r.ticker}: {type(e).__name__}: {str(e)[:80]}", flush=True)
    neu = neu[neu["form"].isin(["10-K", "40-F"])]   # 20-F und Firmen ohne Jahresbericht: nur Kurs, keine SEC-Zahlen
    _G["fuell_rows"], _G["fuell_eine"] = list(neu.itertuples()), eine
    import multiprocessing as mp
    with mp.get_context("fork").Pool(WORKERS) as pool:
        for k, _ in enumerate(pool.imap_unordered(_fuell_eine, range(len(neu))), 1):
            if k % 100 == 0:
                print(f"  gefüllt {k}/{len(neu)} … {time.time() - t0:.0f} s", flush=True)


def _fuell_eine(i: int) -> None:
    _G["fuell_eine"](_G["fuell_rows"][i])


def preise(tickers: list[str], paket: int = 400):
    """Kurse wie firmen.prices, in Paketen (Yahoo); fehlgeschlagene Pakete aus dem gespeicherten Vortag."""
    import pickle
    p = CACHE / "preise.pkl"
    alt = pickle.loads(p.read_bytes()) if p.exists() else None
    teile, fehl = [], []
    for i in range(0, len(tickers), paket):
        ts = tickers[i:i + paket]
        for versuch in range(2):
            try:
                teile.append(firmen.prices(ts))
                break
            except Exception as e:
                if versuch:
                    fehl.append(f"Kurse Paket {i // paket + 1}: {type(e).__name__}")
                time.sleep(5)
    close = pd.concat([t[0] for t in teile], axis=1) if teile else pd.DataFrame()
    splits = pd.concat([t[1] for t in teile], axis=1) if teile else pd.DataFrame()
    last = pd.concat([t[2] for t in teile]) if teile else pd.Series(dtype=float)
    last_d = pd.concat([t[3] for t in teile]) if teile else pd.Series(dtype=object)
    close = close.loc[:, ~close.columns.duplicated()]
    splits = splits.loc[:, ~splits.columns.duplicated()]
    last, last_d = last[~last.index.duplicated()], last_d[~last_d.index.duplicated()]
    if alt is not None:   # Ticker ohne heutigen Kurs: letzter gespeicherter Stand (Datum bleibt das alte)
        c0, s0, l0, d0 = alt
        weg = [t for t in tickers if t in c0.columns and (t not in close.columns or close[t].dropna().empty)]
        if weg:
            close = pd.concat([close.drop(columns=[t for t in weg if t in close.columns]), c0[weg]], axis=1)
            splits = pd.concat([splits.drop(columns=[t for t in weg if t in splits.columns]),
                                s0[[t for t in weg if t in s0.columns]]], axis=1)
            last = pd.concat([last.drop([t for t in weg if t in last.index]), l0.reindex(weg)])
            last_d = pd.concat([last_d.drop([t for t in weg if t in last_d.index]), d0.reindex(weg)])
            fehl.append(f"{len(weg)} Ticker ohne heutigen Kurs: Stand vom Vortag")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(pickle.dumps((close, splits, last, last_d)))
    return close, splits, last, last_d, fehl


def schaetzungen(tickers: list[str], heute: str, hoechstens: int = 1500) -> dict[str, float]:
    """Analystenschaetzung (Yahoo, wie firmen.forward_eps) je Firma hoechstens alle FWD_ALTER_TAGE neu, je Lauf
    hoechstens `hoechstens` Firmen (Drosselung durch Yahoo); Rest aus dem Zwischenspeicher."""
    p = CACHE / "schaetzungen.json"
    st = json.loads(p.read_text()) if p.exists() else {}
    grenze = (pd.Timestamp(heute) - pd.Timedelta(days=FWD_ALTER_TAGE)).strftime("%Y-%m-%d")
    faellig = sorted((t for t in tickers if st.get(t, {}).get("d", "") <= grenze), key=lambda t: st.get(t, {}).get("d", ""))
    faellig = faellig[:hoechstens]
    if faellig:
        werte = firmen.forward_eps(faellig)
        for t in faellig:
            st[t] = {"d": heute, "v": werte.get(t), "src": firmen.FWD_SRC.get(t), "ccy": firmen.FWD_CCY.get(t),
                     "sh": firmen.SHARES_YAHOO.get(t)}
        p.write_text(json.dumps(st))
    out = {}
    for t in tickers:
        x = st.get(t)
        if not x:
            continue
        firmen.FWD_CCY[t] = x.get("ccy")
        if x.get("src"):
            firmen.FWD_SRC[t] = x["src"]
        firmen.SHARES_YAHOO[t] = x.get("sh")
        if x.get("v") is not None:
            out[t] = x["v"]
    return out


def kurse_us(tickers: list[str], close_m: pd.DataFrame, t0: float) -> tuple[dict, dict, list[str]]:
    """Kurscharts der neuen Firmen ohne Minutenkurse: 1 Tag und 1 Woche aus Tageskursen (Zwischenspeicher, je Lauf nur
    der letzte Monat neu), 1 bis 12 Monate aus den Monatsschlusskursen (Yahoo, schon fuer die Kennzahlen geladen).
    Eigene Zeitachse "USX" (Seite: kurse_us_index.json). Format wie kurse.py (encode)."""
    import pickle

    import kurse
    p = CACHE / "tageskurse.pkl"
    tag = pickle.loads(p.read_bytes()) if p.exists() else pd.DataFrame()
    hinweise = []
    neu_t = [t for t in tickers if t not in tag.columns]
    teile = []
    for ts, per in ((neu_t, "10y"), ([t for t in tickers if t in tag.columns], "1mo")):
        if not ts:
            continue
        try:
            d = kurse.download(ts, "1d", per, chunk=200)
            d.index = pd.DatetimeIndex(d.index).tz_localize(None) if d.index.tz is not None else pd.DatetimeIndex(d.index)
            teile.append(d)
        except Exception as e:
            hinweise.append(f"Tageskurse ({per}): {type(e).__name__} – Stand vom Vortag")
    for d in teile:   # neue Werte haben Vorrang, Vereinigung von Tagen und Tickern
        d = d.dropna(how="all")
        tag = d if tag.empty else d.combine_first(tag)
    tag = tag.sort_index()
    tag = tag[tag.index >= tag.index.max() - pd.Timedelta(days=3700)] if not tag.empty else tag
    p.write_bytes(pickle.dumps(tag))
    print(f"  Tageskurse: {tag.shape[1]} Ticker, {tag.shape[0]} Tage · {time.time() - t0:.0f} s", flush=True)
    per_t: dict = {t: {} for t in tickers}
    achsen = []
    mon = close_m.copy()
    mon.index = pd.DatetimeIndex(mon.index)
    mon = mon[~mon.index.duplicated(keep="last")].dropna(how="all")
    quellen = [("1D", "1 Tag", tag, None, 760), ("1W", "1 Woche", tag, "W", 520), ("1M", "1 Monat", mon, None, 600),
               ("3M", "3 Monate", mon, "Q", 400), ("6M", "6 Monate", mon, "6M", 200), ("12M", "12 Monate", mon, "Y", 100)]
    for iv, lab, c, regel, n in quellen:
        if c.empty:
            continue
        c = c[[t for t in tickers if t in c.columns]]
        if regel:
            c = kurse.bundle_calendar(c, regel)
        c = c.iloc[-n:]
        achsen.append({"id": iv, "label": lab, "t": [int(x) for x in (c.index - pd.Timestamp("1970-01-01")) // pd.Timedelta("1s")],
                       "daily": True})
        for t in c.columns:
            e = kurse.encode(c[t], len(c))
            if e:
                per_t[t][iv] = e
    for t in per_t:
        if per_t[t]:
            per_t[t]["g"] = "USX"
    return per_t, {"USX": {"tz": "America/New_York", "intervals": achsen}}, hinweise


_G: dict = {}


ADS_HINWEIS = ("Ausländische Firma (SEC-Formular 20-F), in den USA meist als ADS gehandelt: Wie viele Aktien ein ADS "
               "verbrieft, steht bei der SEC nicht einheitlich maschinenlesbar (z. B. TSMC 1 ADS = 5 Aktien, Toyota 1 ADS = "
               "10 Aktien). Ohne geprüftes Verhältnis wären KGV, Börsenwert und alle Werte je Aktie falsch – deshalb hier vorerst "
               "nur der Kurschart")
FREMD_HINWEIS = "Bericht in {w} – Beträge mit den Kursen der US-Notenbank in Dollar umgerechnet"


class _Zeile:
    def __init__(self, r, **neu):
        self.__dict__.update(r._asdict())
        self.__dict__.update(neu)


def _eine(r) -> tuple:
    if r.form == "20-F":   # ADS-Verhaeltnis ungeprueft: nur Kurs (firma_rechnen ohne Jahreszahlen), eigener Hinweis
        rec, ent, _ = firmen.firma_rechnen(_Zeile(r, form="20-F ohne ADS-Verhältnis"), _G)
        rec["hint"] = ADS_HINWEIS
        return rec, ent, ("ads", f"{r.ticker} (20-F)")
    rec, ent, fehler = firmen.firma_rechnen(r, _G)
    vers = _G.get("versucht", {})
    if (fehler and r.form == "10-K" and int(r.cik) not in firmen.FOREIGN_CIKS
            and (pd.Timestamp(_G["today"]) - pd.Timestamp(vers.get(str(int(r.cik)), "2000-01-01"))).days > SEC_ALTER_TAGE):
        # 10-K mit Betraegen in anderer Waehrung (z. B. Enbridge in kanadischen Dollar): umrechnen wie Auslandsfirmen
        firmen.FOREIGN_CIKS.add(int(r.cik))
        try:
            f = firmen.fundamentals(int(r.cik), refresh=True)
        except Exception:
            f = None
        if f and not firmen._s(f, "rev").empty:
            rec2, ent2, fehler2 = firmen.firma_rechnen(r, _G)
            if not fehler2:
                rec2["note"] = FREMD_HINWEIS.format(w="anderer Währung als US-Dollar")
                rec2["fremd"] = 1
                return rec2, ent2, None
        firmen.FOREIGN_CIKS.discard(int(r.cik))
        try:   # Zwischenspeicher wieder in der US-Form (ohne Umrechnung)
            firmen.fundamentals(int(r.cik), refresh=True)
        except Exception:
            pass
        rec["fremd"] = 0   # versucht, ohne Erfolg: fruehestens nach SEC_ALTER_TAGE erneut
    if r.form == "10-K" and int(r.cik) in _G.get("fremd_bekannt", ()):   # aus frueheren Laeufen bekannt
        if not fehler:
            rec["note"] = FREMD_HINWEIS.format(w="anderer Währung als US-Dollar")
        rec["fremd"] = 1
    if r.form == "10-K" and fehler and fehler[0] == "failed" and "_NoUSReport" not in fehler[1]:
        rec["hint"] = ("Die Firma reicht Jahresberichte (10-K) ein, die SEC-Datenbank enthält daraus aber keine "
                       "auswertbaren Jahreszahlen (z. B. Mantelgesellschaft, gemeinsamer Bericht mit einer Tochter oder "
                       "nur Quartalsangaben) – deshalb vorerst nur der Kurschart")
    if r.form == "40-F" and fehler:
        rec["hint"] = ("Kanadische Firma (SEC-Formular 40-F): Jahreszahlen liegen bei der SEC nicht maschinenlesbar vor "
                       "(Abschluss nur als Anlage) – deshalb nur der Kurschart")
    if r.form == "40-F" and not fehler:
        rec["note"] = ("Kanadische Firma (SEC-Formular 40-F): Aktien werden direkt gehandelt (1 Aktie = 1 Aktie), nur "
                       "Jahreszahlen, Beträge mit den Kursen der US-Notenbank in Dollar umgerechnet")
    return rec, ent, fehler


def _rechne(bereich: tuple[int, int]) -> list:
    out = []
    for r in _G["rows"][bereich[0]:bereich[1]]:   # Zeilen aus dem geerbten Speicher (namedtuple nicht uebertragbar)
        try:
            out.append(_eine(r))
        except Exception as e:   # firma_rechnen faengt selbst ab; nur zur Sicherheit
            out.append(({"t": r.ticker, "n": r.name, "s": r.sector, "x": r.idx, "now": {}, "m": {}},
                        {"t": r.ticker, "n": r.name, "s": r.sector, "c": gruppe(r.ticker), "x": r.idx, "fy": None, "mcap": None},
                        ("failed", f"{r.ticker} ({type(e).__name__})")))
    return out


def main(fuellen_nur: bool = False, probe: int = 0) -> int:
    """probe > 0: nur die ersten `probe` Firmen (Probelauf im Test-Arbeitsverzeichnis, ohne Mindestzahl)."""
    import functools
    import multiprocessing as mp
    t0 = time.time()
    CACHE.mkdir(parents=True, exist_ok=True)
    firmen.SEC_MAX_AGE_DAYS = SEC_ALTER_TAGE   # nur in diesem Prozess (eigener Aufruf, nicht im bisherigen Bestand)
    neu, info, hinweise = universum()
    mindest = MIN_FIRMEN
    if probe:
        neu, mindest = neu.head(probe), 1
    if len(neu) < mindest:
        print(f"FEHLER: nur {len(neu)} Firmen in der Liste – Dateien nicht geschrieben")
        return 1
    firmen.FOREIGN_CIKS.update(int(c) for c, fm in zip(neu["cik"], neu["form"]) if fm in ("20-F", "40-F"))
    fp = CACHE / "fremdwaehrung.json"   # 10-K-Firmen mit Betraegen in anderer Waehrung (aus frueheren Laeufen)
    fw = json.loads(fp.read_text()) if fp.exists() else {}
    fw = {"fremd": fw, "versucht": {}} if isinstance(fw, list) else fw
    firmen.FOREIGN_CIKS.update(fw.get("fremd", []))
    vers = fw.get("versucht", {})
    if fuellen_nur:
        fuellen(neu)
        return 0
    tickers = neu["ticker"].tolist()
    close, splits, last, last_d, fehl = preise(tickers)
    hinweise += fehl
    print(f"  Kurse: {close.shape[1]} Ticker · {time.time() - t0:.0f} s", flush=True)
    try:
        cpi = ds.fred("CPIAUCSL", False).dropna()
        cpi.index = pd.DatetimeIndex(cpi.index).to_period("M").to_timestamp()
    except Exception as e:
        hinweise.append(f"CPI nicht verfügbar, ohne Shiller-KGV: {type(e).__name__}")
        cpi = None
    try:
        aaa = ds.fred("AAA", False).dropna()
        aaa.index = pd.DatetimeIndex(aaa.index).to_period("M").to_timestamp()
    except Exception as e:
        hinweise.append(f"AAA-Rendite nicht verfügbar, ohne Graham-Formel: {type(e).__name__}")
        aaa = None
    heute = pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%d")
    fwd = schaetzungen(tickers, heute)
    print(f"  Analystenschätzungen: {len(fwd)} Firmen · {time.time() - t0:.0f} s", flush=True)
    hp = CACHE / "forward_pe.json"
    hist = json.loads(hp.read_text()) if hp.exists() else {}
    KINDS = {k: kind for k, _t, _u, kind, _e in firmen.METRICS}
    firmen.finra_short = functools.partial(firmen.finra_short, max_age_days=SEC_ALTER_TAGE)
    # Aktienzahl je Deckblatt (mehrere Gattungen/veraltete dei-Werte) fuer die Leerverkaufsquote: nur 3 Jahre zurueck
    firmen.COVER_AB = (pd.Timestamp(heute) - pd.DateOffset(years=3)).strftime("%Y-%m-%d")
    _G.update(close=close, splits=splits, last=last, last_d=last_d, cpi=cpi, aaa=aaa, fwd=fwd, hist=hist, today=heute,
              KINDS=KINDS, gruppe=gruppe, versucht=vers, fremd_bekannt=set(fw.get("fremd", [])))
    rows = list(neu.itertuples())
    _G["rows"] = rows
    pakete = [(i, i + 50) for i in range(0, len(rows), 50)]
    erg = []
    with mp.get_context("fork").Pool(WORKERS) as pool:
        for j, teil in enumerate(pool.imap(_rechne, pakete)):
            erg += teil
            if j % 10 == 0:
                print(f"  {len(erg)}/{len(rows)} … {time.time() - t0:.0f} s", flush=True)
    import pruefe_firmen   # Plausibilitaet (dieselben Regeln wie fuer den bisherigen Bestand), nur Kennzeichnung
    p_err, _w = pruefe_firmen.plausibel([rec for rec, _e, _f in erg if rec.get("m")])
    auff: dict = {}
    for x in p_err:
        auff.setdefault(x["t"], []).append(f"GJ {x['gj'][:4]} {x['regel']} ({x['text']})")
    for rec, _e, _f in erg:
        if rec["t"] in auff:
            w = ("Automatische Plausibilitätsprüfung: " + "; ".join(auff[rec["t"]][:3])
                 + " – Wert vermutlich falsch abgegriffen, Kennzahlen mit Vorsicht lesen")
            rec["hint"] = (rec["hint"] + " · " + w) if rec.get("hint") else w
    chunks, index, failed, pending, ads = {}, [], [], [], []
    fremd = sorted({int(c) for (rec, _e, _f), c in zip(erg, neu["cik"]) if rec.get("fremd")})
    vers.update({str(int(c)): heute for (rec, _e, _f), c in zip(erg, neu["cik"]) if rec.get("fremd") == 0})
    (CACHE / "fremdwaehrung.json").write_text(json.dumps({"fremd": fremd, "versucht": vers}))
    for rec, ent, fehler in erg:
        rec.pop("fremd", None)
        fpe = (rec.get("now") or {}).get("fpe")
        if fpe is not None:   # Verlauf erwartetes KGV (im Hauptprozess, wie in firmen.main)
            hist.setdefault(rec["t"], {})[heute] = round(fpe, 3)
            h = sorted(hist[rec["t"]].items())
            rec["m"]["fpe"] = {"d": [d for d, _ in h], "v": [firmen._sig(x) for _, x in h]}
        chunks.setdefault(ent["c"], []).append(rec)
        index.append(ent)
        if fehler:
            {"pending": pending, "ads": ads}.get(fehler[0], failed).append(fehler[1])
    ok = len(index) - len(failed) - len(pending) - len(ads)
    if ok < mindest:
        print(f"FEHLER: nur {ok} Firmen mit Daten – Dateien nicht geschrieben")
        return 1
    hp.write_text(json.dumps(hist))
    d = OUT / "firmen_us"
    d.mkdir(parents=True, exist_ok=True)
    for ch, recs in chunks.items():
        (d / f"{ch}.json").write_text(ds.to_json({"firms": recs}), encoding="utf-8")
    for alt in d.glob("u*.json"):
        if alt.stem not in chunks:
            alt.unlink()
    alt_uni, _ = firmen.universe(False)
    us_alt = [t for t, fm in zip(alt_uni["ticker"], alt_uni["form"]) if firmen.exch(t) is None and fm in ("10-K", "20-F", "40-F")]
    z = info["zuordnung"]
    mitglieder = {k: v["t"] for k, v in z.items()}
    mitglieder["USA"] = sorted(set(us_alt) | set(tickers))
    indices = [{"id": k, "n": ETF_INDEX[k][2], "count": len(mitglieder[k]), "stand": z[k]["stand"], "quelle": z[k]["quelle"],
                "n_meldung": z[k]["n_meldung"], "offen": z[k]["offen"], "etf": ETF_INDEX[k][0]} for k in ETF_INDEX if k in z]
    indices.append({"id": US_ALLE[0], "n": US_ALLE[1], "count": len(mitglieder["USA"])})
    meta = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"), "firms": index, "failed": failed,
            "ifrs": pending, "ads": ads, "auffaellig": sorted(auff), "indices": indices, "mitglieder": mitglieder, "ausgeschlossen": info["ausgeschlossen"],
            "ohne_jahresbericht": info["ohne_jahresbericht"],
            "hinweise": hinweise,
            "quelle": "Firmenliste SEC (company_tickers_exchange.json, NYSE und Nasdaq), Zahlen SEC (XBRL), Kurse und "
                      "Analystenschätzungen Yahoo Finance, Indexmitglieder N-PORT-Meldungen der iShares-ETFs IWM, IJH, IJR (SEC)"}
    (OUT / "firmen_us_index.json").write_text(ds.to_json(meta), encoding="utf-8")
    try:   # Kurscharts (eigener Teil: faellt er aus, bleiben Kennzahlen und der alte Kursstand)
        per_t, gruppen, kh = kurse_us(tickers, close, t0)
        hinweise += kh
        kd = OUT / "kurse_us"
        kd.mkdir(parents=True, exist_ok=True)
        ks: dict[str, dict] = {}
        for t, x in per_t.items():
            if x:
                ks.setdefault(gruppe(t), {})[t] = x
        for ch, recs in ks.items():
            (kd / f"{ch}.json").write_text(json.dumps(recs, separators=(",", ":")), encoding="utf-8")
        ohne = [t for t, x in per_t.items() if not x]
        (OUT / "kurse_us_index.json").write_text(ds.to_json({
            "generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"), "groups": gruppen, "missing": ohne,
            "source": "Yahoo Finance (Tages- und Monatsschlusskurse, split-bereinigt, nicht dividendenbereinigt)"}), encoding="utf-8")
        print(f"  Kurscharts: {len(per_t) - len(ohne)} Firmen, ohne Kurse {len(ohne)} · {time.time() - t0:.0f} s", flush=True)
    except Exception as e:
        hinweise.append(f"Kurscharts nicht neu geschrieben: {type(e).__name__}: {str(e)[:80]}")
    print(f"Alle US-Aktien: {len(index)} Firmen, {ok} mit Kennzahlen, {len(failed)} ohne Daten, {len(ads)} Auslandsfirmen "
          f"(20-F) nur mit Kurs, {len(auff)} mit unplausiblen Werten gekennzeichnet; "
          + "; ".join(f"{x['n']} {x['count']}" for x in indices) + f" · {time.time() - t0:.0f} s", flush=True)
    for h in hinweise:
        print("  " + h)
    return 0


if __name__ == "__main__":
    pr = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--probe=")), 0)
    sys.exit(main(fuellen_nur="--fuellen" in sys.argv, probe=pr))
