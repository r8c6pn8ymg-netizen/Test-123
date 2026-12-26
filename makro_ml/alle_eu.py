"""Alle Aktien an europaeischen Heimatboersen (Yahoo Finance) als eigene Auswahl der Unternehmensbewertung.

Getrennt vom bisherigen Bestand (firmen.py, 901 Firmen) und von alle_us.py; schreibt output/firmen_eu/e00..e15.json,
output/kurse_eu/e00..e15.json, output/firmen_eu_index.json und output/kurse_eu_index.json.

Quellen (europaeische Firmen reichen keine Berichte bei der SEC ein; filings.xbrl.org war nicht erreichbar):
  * Firmenliste: Yahoo-Aktiensuche (Screener) je Boerse, nur Aktien (quoteType EQUITY) mit Boersenwert.
  * Zahlen: Jahres- und Quartalstabellen von Yahoo (wie fuer DAX, Euro Stoxx 50 im bisherigen Bestand, firmen.yahoo_facts):
    rund 4-5 Geschaeftsjahre; als Veroeffentlichungstag gilt die gesetzliche Frist (kein Blick in die Zukunft).
  * Kurse: Yahoo (Heimatwaehrung; fuer die Kennzahlen in Dollar umgerechnet wie im bisherigen Bestand).

Auswahl (je Firma eine Notierung):
  * Berichtswaehrung (financialCurrency) europaeisch -> europaeische Firma; Zweitnotierungen fremder Firmen (z. B.
    Apple an der Xetra, Berichte in Dollar) entfallen. Europaeische Firmen mit Berichten in Dollar (z. B. Shell)
    nur, wenn die SEC sie als Firma mit Sitz in Europa fuehrt (alle_us-Universum, Sitzland laut SEC).
  * Mehrfachnotierungen und mehrere Gattungen derselben Firma (gleicher Name): die Notierung mit dem hoechsten
    Boersenumsatz (3-Monats-Durchschnitt, grob in Euro).
  * ohne Firmen des bisherigen Bestands (DAX, Euro Stoxx 50 usw.), ohne Fonds, Investmentgesellschaften, ETF/ETC.
Zahlen von Yahoo: je Lauf hoechstens FUELL_JE_LAUF Firmen neu (Drosselung); Firmen ohne Zahlen bis dahin nur mit Kurs.
"""
from __future__ import annotations

import json
import re
import sys
import time
import zlib

import pandas as pd

import alle_us
import data_sources as ds
import firmen

OUT = firmen.OUT
CACHE = ds.CACHE / "alle_eu"
GRUPPEN = 16                  # Dateigruppen output/firmen_eu/e00.json ... (Artifact hoechstens 512 Dateien)
WORKERS = 3
FUELL_JE_LAUF = 1000          # neue Yahoo-Tabellen je Lauf
ALTER_TAGE = 14               # Yahoo-Tabellen je Firma hoechstens so alt
SCREEN_ALTER_TAGE = 7
MIN_FIRMEN = 2000             # weniger: alten Stand nicht ueberschreiben
# Yahoo-Boersenkuerzel -> (Index-ID, Land, Boerse, Endung des Tickers)
BOERSEN = {"GER": ("EU_DE", "Deutschland", "Xetra", "DE"), "PAR": ("EU_FR", "Frankreich", "Euronext Paris", "PA"),
           "LSE": ("EU_GB", "Großbritannien", "London Stock Exchange", "L"), "MIL": ("EU_IT", "Italien", "Borsa Italiana", "MI"),
           "MCE": ("EU_ES", "Spanien", "Bolsa de Madrid", "MC"), "AMS": ("EU_NL", "Niederlande", "Euronext Amsterdam", "AS"),
           "EBS": ("EU_CH", "Schweiz", "SIX Swiss Exchange", "SW"), "STO": ("EU_SE", "Schweden", "Nasdaq Stockholm", "ST"),
           "CPH": ("EU_DK", "Dänemark", "Nasdaq Kopenhagen", "CO"), "OSL": ("EU_NO", "Norwegen", "Oslo Børs", "OL"),
           "HEL": ("EU_FI", "Finnland", "Nasdaq Helsinki", "HE"), "BRU": ("EU_BE", "Belgien", "Euronext Brüssel", "BR"),
           "VIE": ("EU_AT", "Österreich", "Wiener Börse", "VI"), "LIS": ("EU_PT", "Portugal", "Euronext Lissabon", "LS"),
           "ISE": ("EU_IE", "Irland", "Euronext Dublin", "IR"), "WSE": ("EU_PL", "Polen", "Warschauer Börse", "WA"),
           "ATH": ("EU_GR", "Griechenland", "Athener Börse", "AT")}
EU_ALLE = ("EU", "Europa gesamt (17 Börsen)")
WAEHRUNG_EU = {"EUR", "GBP", "GBp", "CHF", "SEK", "NOK", "DKK", "PLN", "CZK", "HUF", "ISK", "RON", "BGN"}
EUR_JE = {"EUR": 1.0, "GBP": 1.17, "GBp": 0.0117, "CHF": 1.06, "SEK": 0.088, "NOK": 0.086, "DKK": 0.134, "PLN": 0.235,
          "USD": 0.9}   # nur grob fuer die Wahl der umsatzstaerksten Notierung
# SEC-Sitzlaender in Europa (EDGAR-Laendercodes), fuer Firmen mit Berichten in Dollar (z. B. Shell, ArcelorMittal)
SEC_EUROPA = {"X0", "2M", "I0", "L6", "U3", "P7", "V8", "V7", "G7", "Q8", "H9", "C9", "C4", "S1", "L2", "R9", "J3",
              "N4", "Y9", "Y7", "Y8", "G4", "O1", "K6", "2N", "K5", "B2"}
FONDS_EU = re.compile(r"\bETF\b|\bETC\b|\bETN\b|\bUCITS\b|\bFund\b|\bFonds\b|Investment Trust|Investment Company|"
                      r"Income Trust|Growth Trust|Capital Trust|Smaller Companies|\bVCT\b|Venture Capital|Investors? Ltd|"
                      r"Acquisition Corp|\bSPAC\b|Tracker|Certificate|Zertifikat|Warrant|Optionsschein", re.I)
SEKTOR_YAHOO = {"Technology": "Information Technology", "Financial Services": "Financials", "Healthcare": "Health Care",
                "Consumer Cyclical": "Consumer Discretionary", "Consumer Defensive": "Consumer Staples",
                "Basic Materials": "Materials", "Communication Services": "Communication Services", "Energy": "Energy",
                "Industrials": "Industrials", "Real Estate": "Real Estate", "Utilities": "Utilities"}
HINWEIS_OHNE = ("Für diese Firma liegen noch keine Jahreszahlen von Yahoo vor (je Lauf werden höchstens "
                f"{FUELL_JE_LAUF:,} Firmen neu geladen, um die Abfragegrenzen von Yahoo einzuhalten) – bis dahin nur der Kurschart").replace(",", ".")
NOTE_EU = ("Europäische Firma ohne SEC-Bericht: Zahlen von Yahoo Finance (übernommen aus den Geschäftsberichten), nur "
           "rund 4–5 Geschäftsjahre und 5 Quartale. Als Veröffentlichungstag gilt die gesetzliche Frist (Jahresbericht "
           "4 Monate, Zwischenbericht 3 Monate nach Stichtag). Beträge und Kurs in Dollar umgerechnet (Zahlen: Kurse der "
           "US-Notenbank bzw. EZB; Aktienkurs: Wechselkurs von Yahoo am selben Tag), Kurschart in Heimatwährung. Keine "
           "Leerverkaufs- und Insiderdaten")


def gruppe(t: str) -> str:
    return f"e{zlib.crc32(t.encode()) % GRUPPEN:02d}"


# Yahoo-Land (Firmenprofil) je Boerse; Firmen aus Laendern ohne eigene Boerse hier (Luxemburg, Jersey ...) ueberall
LAND_YAHOO = {"GER": "Germany", "PAR": "France", "LSE": "United Kingdom", "MIL": "Italy", "MCE": "Spain",
              "AMS": "Netherlands", "EBS": "Switzerland", "STO": "Sweden", "CPH": "Denmark", "OSL": "Norway",
              "HEL": "Finland", "BRU": "Belgium", "VIE": "Austria", "LIS": "Portugal", "ISE": "Ireland", "WSE": "Poland",
              "ATH": "Greece"}


def _norm(n: str) -> str:
    n = re.sub(r"\b(?:INH|NAM|NAMENS|AKT|EO|SF|DK|ON|BEARER|REG|REGISTERED|VZ|ST|[A-Z]*\d[\w,.]*)\b\.?", " ", n or "", flags=re.I)
    n = alle_us._norm(n)
    weg = {"se", "spa", "s", "p", "ab", "publ", "asa", "as", "oyj", "abp", "nv", "bv", "ag", "kgaa", "plc", "sa", "co",
           "kg", "gmbh", "and", "de", "the", "aktiengesellschaft", "societe", "anonyme", "group", "holding"}
    return " ".join(w for w in n.split() if w not in weg)


def screener(ex: str) -> list[dict]:
    """Alle Aktien einer Boerse laut Yahoo-Aktiensuche (Zwischenspeicher SCREEN_ALTER_TAGE)."""
    p = CACHE / f"screen_{ex}.json"
    if p.exists() and time.time() - p.stat().st_mtime < SCREEN_ALTER_TAGE * 86400:
        return json.loads(p.read_text())
    import yfinance as yf
    from yfinance import EquityQuery as Q
    q = Q("and", [Q("eq", ["exchange", ex]), Q("gt", ["intradaymarketcap", 0])])
    felder = ("symbol", "longName", "shortName", "quoteType", "currency", "financialCurrency", "marketCap",
              "averageDailyVolume3Month", "regularMarketPrice", "exchange")
    out, off, total = [], 0, None
    try:
        while total is None or off < total:
            r = yf.screen(q, size=250, offset=off, sortField="intradaymarketcap", sortAsc=False)
            total = r.get("total") or 0
            qs = r.get("quotes") or []
            if not qs:
                break
            out += [{k: x.get(k) for k in felder} for x in qs]
            off += len(qs)
            time.sleep(0.5)
    except Exception:
        if p.exists():
            return json.loads(p.read_text())
        raise
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out))
    return out


def universum() -> tuple[pd.DataFrame, dict, list[str]]:
    """Eine Notierung je europaeischer Firma (siehe Kopf). Rueckgabe: Tabelle, Angaben je Ausschlussgrund, Hinweise."""
    hinweise = []
    alt_uni, _ = firmen.universe(False)
    alt_t = set(alt_uni["ticker"])
    alt_n = {_norm(n) for n in alt_uni["name"]}
    # Firmen mit SEC-Sitz in Europa (fuer Berichte in Dollar, z. B. Shell, ArcelorMittal)
    eu_sec = set()
    pu = alle_us.CACHE / "universum.json"
    if pu.exists():
        u = pd.read_json(pu)
        for c, n in zip(u["cik"], u["name"]):
            sp = alle_us.CACHE / "sub" / f"{int(c)}.json"
            if sp.exists() and json.loads(sp.read_text()).get("land") in SEC_EUROPA:
                eu_sec.add(_norm(n))
    alle_q = []
    for ex, (iid, _l, boerse, endung) in BOERSEN.items():
        try:
            alle_q += [(ex, iid, endung, x) for x in screener(ex)]
        except Exception as e:
            hinweise.append(f"Firmenliste {boerse}: {type(e).__name__} – Börse fehlt heute")
    # Bestand auch ueber Zweitnotierungen erkennen: Yahoo-Name der bisherigen Ticker (z. B. MC.PA -> auch MOH.DE)
    alt_n |= {_norm(x.get("longName") or x.get("shortName") or "") for _e, _i, _d, x in alle_q if x.get("symbol") in alt_t}
    alt_n.discard("")
    rows, aus = [], {"fonds": 0, "fremd": 0, "doppelt": 0, "bestand": 0, "ohne_angaben": 0}
    for ex, iid, endung, x in alle_q:
        t, name = x.get("symbol") or "", x.get("longName") or x.get("shortName") or ""
        if (x.get("quoteType") != "EQUITY" or not t.endswith("." + endung) or not name or not x.get("marketCap")
                or re.match(r"^0[A-Z0-9]{3}\.L$", t)):   # Londoner Kuerzel 0xxx = Auslandsnotierung (International Order Book)
            aus["ohne_angaben"] += 1
            continue
        if FONDS_EU.search(name):
            aus["fonds"] += 1
            continue
        nn = _norm(name)
        fc = x.get("financialCurrency")
        if t in alt_t or nn in alt_n:
            aus["bestand"] += 1
            continue
        if fc not in WAEHRUNG_EU and nn not in eu_sec:
            aus["fremd"] += 1
            continue
        land = _land(t)   # Sitzland laut Yahoo-Profil (sobald die Tabellen geladen sind): Zweitnotierung an fremder Boerse?
        if land and land != LAND_YAHOO[ex] and land in LAND_YAHOO.values():
            aus["fremd"] += 1
            continue
        ccy = x.get("currency") or ""
        umsatz = (x.get("averageDailyVolume3Month") or 0) * (x.get("regularMarketPrice") or 0) * EUR_JE.get(ccy, 0.5)
        rows.append({"ticker": t, "name": name, "nn": nn, "boerse": ex, "idx_land": iid, "ccy": ccy, "fccy": fc,
                     "mcap_eur": (x.get("marketCap") or 0) * EUR_JE.get("GBP" if ccy == "GBp" else ccy, 0.5), "umsatz": umsatz})
    df = pd.DataFrame(rows)
    if df.empty:
        return df, aus, hinweise
    df = df.sort_values("umsatz", ascending=False)
    n0 = len(df)
    df = df.drop_duplicates("nn", keep="first").drop_duplicates("ticker")
    aus["doppelt"] = n0 - len(df)
    df["cik"] = [firmen.YAHOO_BASE + zlib.crc32(t.encode()) % 100_000_000 for t in df["ticker"]]
    df["idx"] = [[i, EU_ALLE[0]] for i in df["idx_land"]]
    df["form"] = "YAHOO"
    df["sector"], df["industry"] = "–", ""
    return df.sort_values("ticker").reset_index(drop=True), aus, hinweise


def _land(t: str) -> str | None:
    p = _tab_pfad(t)
    try:
        return json.loads(p.read_text()).get("country") if p.exists() else None
    except Exception:
        return None


def _tab_pfad(t: str):
    return firmen.YAHOO_DIR / f"{t}.json"


def _fuell_eine(t: str) -> tuple[str, str | None]:
    try:
        firmen._yahoo_tables(t, refresh=True)
        return t, None
    except Exception as e:
        return t, f"{type(e).__name__}"


def fuellen(df: pd.DataFrame, hoechstens: int = FUELL_JE_LAUF) -> list[str]:
    """Yahoo-Tabellen: fehlende zuerst, dann die aeltesten ueber ALTER_TAGE; je Lauf hoechstens `hoechstens`."""
    from concurrent.futures import ThreadPoolExecutor
    jetzt = time.time()
    fehlt = [t for t in df["ticker"] if not _tab_pfad(t).exists()]
    alt = sorted((t for t in df["ticker"] if _tab_pfad(t).exists() and jetzt - _tab_pfad(t).stat().st_mtime > ALTER_TAGE * 86400),
                 key=lambda t: _tab_pfad(t).stat().st_mtime)
    plan = (fehlt + alt)[:hoechstens]
    fehler = []
    with ThreadPoolExecutor(WORKERS) as ex:
        for k, (t, f) in enumerate(ex.map(_fuell_eine, plan), 1):
            if f:
                fehler.append(t)
            if k % 200 == 0:
                print(f"  Yahoo-Tabellen {k}/{len(plan)} …", flush=True)
    print(f"  Yahoo-Tabellen: {len(fehlt)} fehlten, {len(alt)} älter als {ALTER_TAGE} Tage, {len(plan)} geladen, "
          f"{len(fehler)} ohne Ergebnis", flush=True)
    return fehler


_G: dict = {}


def _eine(r) -> tuple:
    if not _tab_pfad(r.ticker).exists():   # noch keine Yahoo-Tabellen: nur Kurs
        rec, ent, _ = firmen.firma_rechnen(alle_us._Zeile(r, form="YAHOO ausstehend"), _G)
        rec["hint"] = HINWEIS_OHNE
        return rec, ent, ("pending", r.ticker)
    rec, ent, fehler = firmen.firma_rechnen(r, _G)
    if rec.get("note"):
        rec["note"] = NOTE_EU
    return rec, ent, fehler


def _rechne(bereich: tuple[int, int]) -> list:
    firmen.YAHOO_CIK.update(_G["yahoo_cik"])
    firmen.TICKER_CUR.update(_G["ticker_cur"])
    return [_eine(r) for r in _G["rows"][bereich[0]:bereich[1]]]


def main(probe: int = 0) -> int:
    import functools
    import multiprocessing as mp
    t0 = time.time()
    CACHE.mkdir(parents=True, exist_ok=True)
    firmen.SEC_MAX_AGE_DAYS = ALTER_TAGE   # Alter der Yahoo-Tabellen (nur in diesem Prozess)
    df, aus, hinweise = universum()
    mindest = MIN_FIRMEN
    if probe:
        df, mindest = df.sort_values("mcap_eur", ascending=False).head(probe).sort_values("ticker").reset_index(drop=True), 1
    if len(df) < mindest:
        print(f"FEHLER: nur {len(df)} europäische Firmen in der Liste – Dateien nicht geschrieben")
        return 1
    print(f"  Firmenliste: {len(df)} Firmen ({aus}) · {time.time() - t0:.0f} s", flush=True)
    ycik = dict(zip(df["cik"].astype(int), df["ticker"]))
    firmen.YAHOO_CIK.update(ycik)
    tcur = {t: c for t, c, ex in zip(df["ticker"], df["ccy"], df["boerse"])
            if c and c != firmen.EXCH_CUR.get(BOERSEN[ex][3])}
    firmen.TICKER_CUR.update(tcur)
    fehl = fuellen(df, FUELL_JE_LAUF if not probe else probe)
    if fehl:
        hinweise.append(f"Yahoo-Tabellen nicht geladen: {len(fehl)} Firmen")
    if not probe:   # neu bekannte Sitzlaender (Profil): Zweitnotierungen fallen weg, Heimatnotierungen kommen dazu
        df2, aus, h2 = universum()
        if len(df2) >= mindest:
            df = df2
        neu = [t for t in df["ticker"] if not _tab_pfad(t).exists()]
        if neu and len(fehl) < 50:
            fehl2 = fuellen(df[df["ticker"].isin(neu)], max(0, min(len(neu), FUELL_JE_LAUF // 4)))
            if fehl2:
                hinweise.append(f"Yahoo-Tabellen (Nachtrag) nicht geladen: {len(fehl2)} Firmen")
    tickers = df["ticker"].tolist()
    close, splits, last, last_d, fp = alle_us.preise(tickers, cache=CACHE)
    hinweise += fp
    close_heim = close.copy()
    hinweise += firmen.prices_usd(close, last, last_d)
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
    fwd = alle_us.schaetzungen([t for t in tickers if _tab_pfad(t).exists()], heute, 800, cache=CACHE)
    print(f"  Analystenschätzungen: {len(fwd)} Firmen · {time.time() - t0:.0f} s", flush=True)
    hp = CACHE / "forward_pe.json"
    hist = json.loads(hp.read_text()) if hp.exists() else {}
    KINDS = {k: kind for k, _t, _u, kind, _e in firmen.METRICS}
    firmen.finra_short = functools.partial(firmen.finra_short, max_age_days=ALTER_TAGE)
    _G.update(close=close, splits=splits, last=last, last_d=last_d, cpi=cpi, aaa=aaa, fwd=fwd, hist=hist, today=heute,
              KINDS=KINDS, gruppe=gruppe, yahoo_cik=ycik, ticker_cur=tcur)
    rows = list(df.itertuples())
    _G["rows"] = rows
    pakete = [(i, i + 50) for i in range(0, len(rows), 50)]
    erg = []
    with mp.get_context("fork").Pool(WORKERS) as pool:
        for j, teil in enumerate(pool.imap(_rechne, pakete)):
            erg += teil
            if j % 10 == 0:
                print(f"  {len(erg)}/{len(rows)} … {time.time() - t0:.0f} s", flush=True)
    import pruefe_firmen
    p_err, _w = pruefe_firmen.plausibel([rec for rec, _e, _f in erg if rec.get("m")])
    auff: dict = {}
    for x in p_err:
        auff.setdefault(x["t"], []).append(f"GJ {x['gj'][:4]} {x['regel']} ({x['text']})")
    for rec, _e, _f in erg:
        if rec["t"] in auff:
            w = ("Automatische Plausibilitätsprüfung: " + "; ".join(auff[rec["t"]][:3])
                 + " – Wert vermutlich falsch abgegriffen, Kennzahlen mit Vorsicht lesen")
            rec["hint"] = (rec["hint"] + " · " + w) if rec.get("hint") else w
    sek = {t: s for t, s in (_sektor(t) for t in tickers)}
    chunks, index, failed, pending = {}, [], [], []
    for rec, ent, fehler in erg:
        s = sek.get(rec["t"])
        if s:
            rec["s"] = ent["s"] = s
        fpe = (rec.get("now") or {}).get("fpe")
        if fpe is not None:
            hist.setdefault(rec["t"], {})[heute] = round(fpe, 3)
            h = sorted(hist[rec["t"]].items())
            rec["m"]["fpe"] = {"d": [d for d, _ in h], "v": [firmen._sig(x) for _, x in h]}
        chunks.setdefault(ent["c"], []).append(rec)
        index.append(ent)
        if fehler:
            (pending if fehler[0] == "pending" else failed).append(fehler[1])
    ok = len(index) - len(failed) - len(pending)
    if ok < (mindest // 4 if not probe else 1):
        print(f"FEHLER: nur {ok} europäische Firmen mit Kennzahlen – Dateien nicht geschrieben")
        return 1
    hp.write_text(json.dumps(hist))
    d = OUT / "firmen_eu"
    d.mkdir(parents=True, exist_ok=True)
    for ch, recs in chunks.items():
        (d / f"{ch}.json").write_text(ds.to_json({"firms": recs}), encoding="utf-8")
    for alt in d.glob("e*.json"):
        if alt.stem not in chunks:
            alt.unlink()
    mitglieder: dict[str, list[str]] = {}
    for t, iid in zip(df["ticker"], df["idx_land"]):
        mitglieder.setdefault(iid, []).append(t)
    mitglieder[EU_ALLE[0]] = sorted(tickers)
    indices = [{"id": iid, "n": f"{land} (alle Aktien, {boerse})", "count": len(mitglieder[iid])}
               for ex, (iid, land, boerse, _e) in BOERSEN.items() if iid in mitglieder]
    indices.append({"id": EU_ALLE[0], "n": EU_ALLE[1], "count": len(tickers)})
    meta = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"), "firms": index, "failed": failed,
            "ausstehend": pending, "auffaellig": sorted(auff), "indices": indices, "mitglieder": mitglieder,
            "ausgeschlossen": aus, "hinweise": hinweise, "waehrung": tcur,
            "quelle": "Firmenliste, Zahlen, Kurse und Analystenschätzungen Yahoo Finance; Wechselkurse US-Notenbank (FRED) und EZB"}
    (OUT / "firmen_eu_index.json").write_text(ds.to_json(meta), encoding="utf-8")
    try:
        per_t, gr, kh = alle_us.kurse_us(tickers, close_heim, t0, cache=CACHE, achse="EUX", tz="Europe/Berlin")
        hinweise += kh
        kd = OUT / "kurse_eu"
        kd.mkdir(parents=True, exist_ok=True)
        ks: dict[str, dict] = {}
        for t, x in per_t.items():
            if x:
                ks.setdefault(gruppe(t), {})[t] = x
        for ch, recs in ks.items():
            (kd / f"{ch}.json").write_text(json.dumps(recs, separators=(",", ":")), encoding="utf-8")
        ohne = [t for t, x in per_t.items() if not x]
        (OUT / "kurse_eu_index.json").write_text(ds.to_json({
            "generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"), "groups": gr, "missing": ohne,
            "source": "Yahoo Finance (Tages- und Monatsschlusskurse in Heimatwährung, split-bereinigt, nicht dividendenbereinigt)"}),
            encoding="utf-8")
        print(f"  Kurscharts: {len(per_t) - len(ohne)} Firmen, ohne Kurse {len(ohne)} · {time.time() - t0:.0f} s", flush=True)
    except Exception as e:
        hinweise.append(f"Kurscharts nicht neu geschrieben: {type(e).__name__}: {str(e)[:80]}")
    print(f"Alle Aktien Europa: {len(index)} Firmen, {ok} mit Kennzahlen, {len(pending)} noch ohne Yahoo-Zahlen, "
          f"{len(failed)} ohne Daten, {len(auff)} mit unplausiblen Werten gekennzeichnet; "
          + "; ".join(f"{x['n'].split(' (')[0]} {x['count']}" for x in indices) + f" · {time.time() - t0:.0f} s", flush=True)
    for h in hinweise:
        print("  " + h)
    return 0


def _sektor(t: str) -> tuple[str, str | None]:
    """Sektor (GICS-Name) aus dem Yahoo-Firmenprofil, das firmen._yahoo_tables mit den Tabellen speichert."""
    try:
        return t, SEKTOR_YAHOO.get(json.loads(_tab_pfad(t).read_text()).get("sector") or "")
    except Exception:
        return t, None


if __name__ == "__main__":
    fu = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--fuellen=")), 0)
    if fu:   # nur Yahoo-Tabellen laden (Erstbefuellung), danach die Liste mit den Sitzlaendern neu bilden
        CACHE.mkdir(parents=True, exist_ok=True)
        for _ in range(3):
            d0, _a, _h = universum()
            offen = d0[[not _tab_pfad(t).exists() for t in d0["ticker"]]]
            if offen.empty:
                break
            fuellen(offen, fu)
        sys.exit(0)
    pr = next((int(a.split("=")[1]) for a in sys.argv if a.startswith("--probe=")), 0)
    sys.exit(main(probe=pr))
