"""Insider-Transaktionen (SEC Form 4) fuer die US-Firmen der Unternehmensbewertung - wie OpenInsider, aber direkt
aus den Meldungen der SEC (dieselbe Quelle, die OpenInsider auswertet).

Quellen (nur offizielle SEC-Daten, Absender firmen.SEC_UA, hoechstens 3 gleichzeitige Abrufe):
  * Vierteljaehrliche Gesamtdateien "Insider Transactions Data Sets" (Form 3/4/5 ab 2006, je Quartal 8-17 MB),
    Seite https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets. Aus jedem Quartal werden
    nur Kaeufe (Code P) und Verkaeufe (Code S) am Markt aus Form 4 behalten und als cache/insider/q_<JJJJqN>.csv.gz
    gespeichert (alle Emittenten, unabhaengig vom Index; einmal geladen, nie wieder).
  * Fuer die Tage nach dem letzten Quartal: taegliches EDGAR-Verzeichnis (daily-index/form.<Datum>.idx), daraus jede
    Form-4-Meldung einer Firma der Unternehmensbewertung (XML der Meldung), je Tag gespeichert in cache/insider/tag_<Datum>.json.

Regeln:
  * nur Form 4 (Aenderungsmeldungen 4/A nicht, sonst doppelt gezaehlt), nur Code P (Kauf am Markt) und S (Verkauf am
    Markt), nur Preis > 0; Optionsausuebungen (M), Steuereinbehalt (F), Schenkungen (G), Zuteilungen (A) zaehlen nicht.
  * gemeinsame Meldungen mehrerer Personen (z. B. Fonds und Fondsmanager) zaehlen einmal, unter der ersten Person.
  * Zeitpunkt fuer Auswertungen ist der Einreichungstag (erst dann oeffentlich), nicht der Handelstag.
  * Plan nach Regel 10b5-1 (vorab festgelegter Verkaufsplan): Angabe erst seit April 2023 in den Meldungen.
"""
from __future__ import annotations

import io
import json
import re
import sys
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

import data_sources as ds
import firmen

DIR = ds.CACHE / "insider"
OUT = Path(__file__).resolve().parent / "output"
SEITE = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"
ARCHIV = "https://www.sec.gov/Archives/"
WORKER = 3
SPALTEN = ["acc", "filed", "icik", "sym", "iname", "ocik", "owner", "n_owner", "rel", "title", "tdate", "code",
           "shares", "price", "after", "di", "plan"]
TAGE_LISTE = 92          # Liste "neueste Transaktionen": letzte 92 Tage
JAHRE_FIRMA = 5          # je Firma: Transaktionen der letzten 5 Jahre
CLUSTER_MIN = 3          # Cluster-Kauf: mindestens 3 verschiedene Insider kaufen dieselbe Aktie im selben Monat


def _heute() -> date:
    return datetime.now(timezone.utc).date()


def _get(url: str) -> bytes:
    return firmen._get(url, firmen.SEC_UA, timeout=120)


def _datum(x) -> str | None:
    if x is None or (isinstance(x, float) and pd.isna(x)) or not str(x).strip():
        return None
    s = str(x).strip()
    for fmt in ("%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:11] if fmt == "%d-%b-%Y" else s[:10], fmt).replace(tzinfo=timezone.utc).date().isoformat()
        except ValueError:
            continue
    return None


def _plan(x) -> int | None:
    s = str(x).strip().lower() if x is not None and not (isinstance(x, float) and pd.isna(x)) else ""
    return 1 if s in ("1", "true") else 0 if s in ("0", "false") else None


# ------------------------------------------------------------------ Quartals-Gesamtdateien
def quartals_links(refresh: bool = True) -> dict[str, str]:
    """{'2026q3': URL, ...} laut Uebersichtsseite der SEC (Pfade wechseln zwischen structureddata und
    datastandardsinnovation, deshalb immer von der Seite)."""
    DIR.mkdir(parents=True, exist_ok=True)
    p = DIR / "uebersicht.html"
    if refresh or not p.exists() or time.time() - p.stat().st_mtime > 86400:
        p.write_bytes(_get(SEITE))
    h = p.read_text("utf-8", "ignore")
    return {m.group(2): "https://www.sec.gov" + m.group(1)
            for m in re.finditer(r'href="(/files/[^"]*?/(\d{4}q[1-4])_form345\.zip)"', h)}


def quartal_lesen(zbytes: bytes) -> pd.DataFrame:
    """Kaeufe/Verkaeufe am Markt (Form 4, Code P/S, Preis > 0) aus einer Quartals-Gesamtdatei."""
    z = zipfile.ZipFile(io.BytesIO(zbytes))

    def tab(name, cols):
        n = next(x for x in z.namelist() if x.upper().endswith(name))
        df = pd.read_csv(z.open(n), sep="\t", dtype=str, usecols=lambda c: c in cols, quoting=3, on_bad_lines="skip")
        return df.reindex(columns=cols)   # aeltere Quartale ohne AFF10B5ONE (Angabe erst seit 2023): Spalte leer
    sub = tab("SUBMISSION.TSV", ["ACCESSION_NUMBER", "FILING_DATE", "DOCUMENT_TYPE", "ISSUERCIK", "ISSUERNAME",
                                 "ISSUERTRADINGSYMBOL", "AFF10B5ONE"])
    sub = sub[sub.DOCUMENT_TYPE == "4"]
    own = tab("REPORTINGOWNER.TSV", ["ACCESSION_NUMBER", "RPTOWNERCIK", "RPTOWNERNAME", "RPTOWNER_RELATIONSHIP",
                                     "RPTOWNER_TITLE"])
    n_own = own.groupby("ACCESSION_NUMBER").size().rename("n_owner")
    own = own.drop_duplicates("ACCESSION_NUMBER").join(n_own, on="ACCESSION_NUMBER")
    tr = tab("NONDERIV_TRANS.TSV", ["ACCESSION_NUMBER", "TRANS_DATE", "TRANS_CODE", "TRANS_SHARES",
                                    "TRANS_PRICEPERSHARE", "SHRS_OWND_FOLWNG_TRANS", "DIRECT_INDIRECT_OWNERSHIP"])
    tr = tr[tr.TRANS_CODE.isin(["P", "S"])]
    d = tr.merge(sub, on="ACCESSION_NUMBER").merge(own, on="ACCESSION_NUMBER", how="left")
    out = pd.DataFrame({
        "acc": d.ACCESSION_NUMBER, "filed": d.FILING_DATE.map(_datum), "icik": pd.to_numeric(d.ISSUERCIK, errors="coerce"),
        "sym": d.ISSUERTRADINGSYMBOL.fillna("").str.upper().str.strip(), "iname": d.ISSUERNAME.fillna(""),
        "ocik": pd.to_numeric(d.RPTOWNERCIK, errors="coerce"), "owner": d.RPTOWNERNAME.fillna(""),
        "n_owner": d.n_owner.fillna(1).astype(int), "rel": d.RPTOWNER_RELATIONSHIP.fillna(""),
        "title": d.RPTOWNER_TITLE.fillna(""), "tdate": d.TRANS_DATE.map(_datum), "code": d.TRANS_CODE,
        "shares": pd.to_numeric(d.TRANS_SHARES, errors="coerce"), "price": pd.to_numeric(d.TRANS_PRICEPERSHARE, errors="coerce"),
        "after": pd.to_numeric(d.SHRS_OWND_FOLWNG_TRANS, errors="coerce"), "di": d.DIRECT_INDIRECT_OWNERSHIP.fillna(""),
        "plan": d.AFF10B5ONE.map(_plan)})
    return out[(out.price > 0) & (out.shares > 0) & out.filed.notna() & out.icik.notna()].reset_index(drop=True)


def quartale_laden(refresh: bool = True) -> list[str]:
    """Fehlende Quartale laden (je Quartal einmal). Rueckgabe: alle vorhandenen Quartale, sortiert."""
    links = quartals_links(refresh)
    fehlt = [q for q in sorted(links) if not (DIR / f"q_{q}.csv.gz").exists()]
    for q in fehlt:
        t0 = time.time()
        df = quartal_lesen(_get(links[q]))
        tmp = DIR / f"q_{q}.csv.gz.tmp"
        df.to_csv(tmp, index=False, compression="gzip")
        tmp.replace(DIR / f"q_{q}.csv.gz")
        print(f"  Insider-Quartal {q}: {len(df)} Käufe/Verkäufe · {time.time() - t0:.0f} s", flush=True)
    return sorted(p.name[2:-7] for p in DIR.glob("q_*.csv.gz"))


def _q_ende(q: str) -> date:
    j, n = int(q[:4]), int(q[5])
    return (pd.Timestamp(j, 3 * n, 1) + pd.offsets.MonthEnd(0)).date()


# ------------------------------------------------------------------ Einzelmeldungen nach dem letzten Quartal
def _xml_text(e, pfad: str) -> str | None:
    x = e.find(pfad)
    if x is None:
        return None
    v = x.find("value")
    t = (v.text if v is not None else x.text) or ""
    return t.strip() or None


def meldung_lesen(txt: str, acc: str, filed: str) -> list[dict]:
    """Form-4-Meldung (vollstaendige Einreichung .txt mit XML-Teil) -> Kaeufe/Verkaeufe am Markt."""
    import xml.etree.ElementTree as ET
    m = re.search(r"<XML>\s*(.*?)\s*</XML>", txt, re.S)
    if not m:
        return []
    root = ET.fromstring(m.group(1).strip())
    if (root.findtext("documentType") or "").strip() != "4":
        return []
    owners = root.findall("reportingOwner")
    o = owners[0] if owners else None
    rel = []
    if o is not None:
        r = o.find("reportingOwnerRelationship")
        for tag, lab in (("isDirector", "Director"), ("isOfficer", "Officer"), ("isTenPercentOwner", "TenPercentOwner"),
                         ("isOther", "Other")):
            if r is not None and (r.findtext(tag) or "").strip().lower() in ("1", "true"):
                rel.append(lab)
    plan = _plan(root.findtext("aff10b5One"))
    rows = []
    for t in root.iter("nonDerivativeTransaction"):
        code = (t.findtext("transactionCoding/transactionCode") or "").strip()
        if code not in ("P", "S"):
            continue
        rows.append({
            "acc": acc, "filed": filed, "icik": int(root.findtext("issuer/issuerCik") or 0),
            "sym": (root.findtext("issuer/issuerTradingSymbol") or "").upper().strip(),
            "iname": (root.findtext("issuer/issuerName") or "").strip(),
            "ocik": int((o.findtext("reportingOwnerId/rptOwnerCik") or 0)) if o is not None else None,
            "owner": (o.findtext("reportingOwnerId/rptOwnerName") or "").strip() if o is not None else "",
            "n_owner": max(1, len(owners)), "rel": ",".join(rel),
            "title": ((o.findtext("reportingOwnerRelationship/officerTitle") or "") if o is not None else "").strip(),
            "tdate": _datum(_xml_text(t, "transactionDate")), "code": code,
            "shares": _f(_xml_text(t, "transactionAmounts/transactionShares")),
            "price": _f(_xml_text(t, "transactionAmounts/transactionPricePerShare")),
            "after": _f(_xml_text(t, "postTransactionAmounts/sharesOwnedFollowingTransaction")),
            "di": _xml_text(t, "ownershipNature/directOrIndirectOwnership") or "", "plan": plan})
    return [r for r in rows if r["price"] and r["price"] > 0 and r["shares"] and r["shares"] > 0]


def _f(x) -> float | None:
    try:
        return float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None


def tag_laden(d: date, ciks: set[int], praefix: str = "tag") -> list[dict] | None:
    """Alle Form-4-Kaeufe/-Verkaeufe eines Einreichungstags fuer die Firmen ciks. None = Verzeichnis (noch) nicht da.
    praefix: eigener Zwischenspeicher je Firmenkreis (tag = Unternehmensbewertung, tagu = alle weiteren US-Aktien)."""
    p = DIR / f"{praefix}_{d.isoformat()}.json"
    if p.exists():
        return json.loads(p.read_text())
    q = (d.month - 1) // 3 + 1
    try:
        idx = _get(f"{ARCHIV}edgar/daily-index/{d.year}/QTR{q}/form.{d:%Y%m%d}.idx").decode("latin-1")
    except Exception as e:
        if "404" in str(e) or "403" in str(e):
            return None
        raise
    dateien = []
    for z in idx.splitlines():
        if not z.startswith("4 "):
            continue
        m = re.search(r"\s(\d+)\s+(\d{8})\s+(edgar/\S+\.txt)\s*$", z)
        if m and int(m.group(1)) in ciks:
            dateien.append(m.group(3))
    dateien = sorted(set(dateien))

    def eine(pfad):
        acc = pfad.rsplit("/", 1)[1][:-4]
        try:
            roh = _get(ARCHIV + pfad)
        except Exception as e:
            if "404" in str(e):   # Meldung im Verzeichnis, Datei bei der SEC nicht (mehr) vorhanden: ueberspringen
                return []
            raise
        return meldung_lesen(roh.decode("utf-8", "ignore"), acc, d.isoformat())
    with ThreadPoolExecutor(WORKER) as ex:
        rows = [r for rs in ex.map(eine, dateien) for r in rs]
    rows = [r for r in rows if r["icik"] in ciks]
    p.write_text(json.dumps(rows))
    return rows


def tage_laden(ab: date, ciks: set[int], bis: date | None = None, praefix: str = "tag") -> pd.DataFrame:
    """Einreichungstage ab 'ab' bis gestern (heute ist das Verzeichnis noch nicht fertig)."""
    bis = bis or (_heute() - timedelta(days=1))
    rows, d = [], ab
    while d <= bis:
        if d.weekday() < 5:
            r = tag_laden(d, ciks, praefix)
            if r is None and (_heute() - d).days > 4:   # Feiertag: kein Verzeichnis
                (DIR / f"{praefix}_{d.isoformat()}.json").write_text("[]")
                r = []
            rows += r or []
        d += timedelta(days=1)
    return pd.DataFrame(rows, columns=SPALTEN)


# ------------------------------------------------------------------ Gesamtbestand
def universum() -> pd.DataFrame:
    """US-Firmen der Unternehmensbewertung mit SEC-Nummer (CIK): Spalten ticker, cik, name."""
    sp, _ = firmen.universe(False)
    sp = sp[sp.form.isin(["10-K"])] if "form" in sp.columns else sp
    return sp[["ticker", "cik"]].dropna().astype({"cik": int}).drop_duplicates("ticker")


def alle(uni: pd.DataFrame, refresh: bool = True, praefix: str = "tag") -> tuple[pd.DataFrame, str]:
    """Alle Kaeufe/Verkaeufe am Markt der Firmen im Universum, Spalte t = Ticker der Unternehmensbewertung.
    Rueckgabe (Tabelle, Stand = juengster Einreichungstag)."""
    qs = quartale_laden(refresh)
    ciks = set(int(c) for c in uni.cik)
    teile = []
    for q in qs:
        df = pd.read_csv(DIR / f"q_{q}.csv.gz", dtype={"sym": str, "title": str, "rel": str, "di": str})
        teile.append(df[df.icik.isin(ciks)])
    ab = _q_ende(qs[-1]) + timedelta(days=1) if qs else date(2006, 1, 1)
    neu = tage_laden(ab, ciks, praefix=praefix)
    if len(neu):
        teile.append(neu)
    d = pd.concat(teile, ignore_index=True)
    d = d.drop_duplicates(["acc", "tdate", "code", "shares", "price", "after"])
    # Gemeinsam gehaltene Aktien (z. B. Fondsgesellschaft, ihr Komplementaer und die Holding) meldet jede beteiligte
    # Stelle in einer eigenen Meldung - dieselbe Transaktion stuende sonst mehrfach in den Summen. Gleiche Firma, Tag,
    # Art, Stueckzahl, Preis und Bestand danach = ein Geschaeft; die frueheste Meldung bleibt.
    d = d.sort_values(["filed", "acc"]).drop_duplicates(["icik", "tdate", "code", "shares", "price", "after"])
    c2t = dict(zip(uni.cik.astype(int), uni.ticker))
    d["t"] = d.icik.astype(int).map(c2t)
    d["wert"] = d.shares * d.price
    d = d.sort_values(["filed", "acc"]).reset_index(drop=True)
    return d, str(d.filed.max())


def rolle(rel: str, title: str) -> str:
    t = title.strip() if isinstance(title, str) else ""
    if t and t.lower() not in ("see remarks", "see remarks.", "see remarks below"):
        return t
    r = rel if isinstance(rel, str) else ""
    return "Direktor" if "Director" in r else "10%-Eigner" if "TenPercent" in r else "Führungskraft" if "Officer" in r else \
        "Sonstige" if r else ""


def _zeile(r) -> list:
    """Kompakte Zeile fuer die Seite: Einreichung, Handel, Ticker, Person, Rolle, Code, Aktien, Preis, Wert, Bestand
    danach, Bestandsaenderung in %, Plan 10b5-1, Zahl der Melder, Meldungsnummer."""
    vorher = r.after - r.shares if r.code == "P" else r.after + r.shares
    aend = (r.shares / vorher * 100 if vorher > 0 else None) if pd.notna(r.after) else None
    return [r.filed, r.tdate if isinstance(r.tdate, str) else None, r.t, r.owner if isinstance(r.owner, str) else "", rolle(r.rel, r.title), r.code, round(float(r.shares)), round(float(r.price), 2),
            round(float(r.wert)), None if pd.isna(r.after) else round(float(r.after)),
            None if aend is None else round(float(aend if r.code == "P" else -aend), 1),
            None if pd.isna(r.plan) else int(r.plan), int(r.n_owner), r.acc]


def monats_top(d: pd.DataFrame, monat: str, n: int = 15) -> dict:
    """Groesste Kaeufe/Verkaeufe eines Einreichungsmonats je Aktie (Summe aller Insider), Cluster-Kaeufe."""
    m = d[d.filed.str[:7] == monat]
    out = {"monat": monat}
    for code, key in (("P", "kauf"), ("S", "verkauf")):
        g = m[m.code == code].groupby("t").agg(wert=("wert", "sum"), n=("owner", "nunique"), aktien=("shares", "sum"),
                                                bis=("filed", "max")).sort_values("wert", ascending=False).head(n)
        out[key] = [[t, round(float(x.wert)), int(x.n), round(float(x.aktien)), x.bis] for t, x in g.iterrows()]
    g = m[m.code == "P"].groupby("t").agg(n=("owner", "nunique"), wert=("wert", "sum"))
    g = g[g.n >= CLUSTER_MIN].sort_values(["n", "wert"], ascending=False)
    out["cluster"] = [[t, int(x.n), round(float(x.wert))] for t, x in g.iterrows()]
    return out


def monatsreihen(d: pd.DataFrame) -> pd.DataFrame:
    """Je Firma und Monat (Monatsende, Einreichungstag zaehlt): Kaufwert, Verkaufswert, Zahl der Kaeufer/Verkaeufer
    - fuer den Rueckblick in aktien_signal.py (zeitpunktgenau, erst bekannt ab Einreichung)."""
    x = d[d.t.notna()].copy()
    x["monat"] = pd.to_datetime(x.filed).dt.to_period("M").dt.to_timestamp("M")
    g = x.groupby(["t", "monat", "code"]).agg(wert=("wert", "sum"), n=("owner", "nunique")).unstack("code")
    g.columns = [f"{a}_{b}" for a, b in g.columns]
    return g.reset_index()


def monatsdatei(d: pd.DataFrame, name: str) -> None:
    """Monatssummen je Firma (monatsreihen) fuer aktien_signal.py: cache/insider/monat_<name>.csv.gz, dazu die Liste
    aller Ticker des Universums (auch ohne Geschaeft), damit dort 'kein Insidergeschaeft' als 0 zaehlt."""
    m = monatsreihen(d)
    m["monat"] = m["monat"].dt.strftime("%Y-%m")
    m.to_csv(DIR / f"monat_{name}.csv.gz", index=False)
    (DIR / f"monat_{name}_ticker.json").write_text(json.dumps(sorted(d.t.dropna().unique().tolist())), encoding="utf-8")


def universum_us() -> pd.DataFrame:
    """Alle weiteren US-Aktien (alle_us.py, cache/alle_us/universum.json) ohne die Firmen der Unternehmensbewertung."""
    p = ds.CACHE / "alle_us" / "universum.json"
    if not p.exists():
        return pd.DataFrame(columns=["ticker", "cik"])
    u = pd.read_json(p)
    alt = set(int(c) for c in universum().cik)
    u = u[["ticker", "cik"]].dropna().astype({"cik": int})
    return u[~u.cik.isin(alt)].drop_duplicates("cik").drop_duplicates("ticker")


def main(out: Path = OUT, refresh: bool = True) -> int:
    t0 = time.time()
    uni = universum()
    d, stand = alle(uni, refresh)
    return schreiben(d[d.t.notna()], stand, out, "insider", t0, 300)


def main_us(out: Path = OUT, refresh: bool = True) -> int:
    """Insider-Geschaefte aller weiteren US-Aktien: output/insider_us.json und output/insider_us/<Buchstabe>.json."""
    t0 = time.time()
    uni = universum_us()
    if len(uni) < 1000:
        print(f"Insider alle US-Aktien: nur {len(uni)} Firmen im Universum (alle_us.py noch nicht gelaufen) - nicht gerechnet")
        return 1
    d, stand = alle(uni, refresh, praefix="tagu")
    return schreiben(d[d.t.notna()], stand, out, "insider_us", t0, 1000)


def schreiben(d: pd.DataFrame, stand: str, out: Path, name: str, t0: float, min_firmen: int) -> int:
    heute = pd.Timestamp(_heute())
    neueste = d[pd.to_datetime(d.filed) >= heute - pd.Timedelta(days=TAGE_LISTE)].sort_values(["filed", "acc"], ascending=False)
    monate = sorted(d.filed.str[:7].unique())[-4:]
    firmen_teil: dict[str, dict] = {}
    ab = (heute - pd.DateOffset(years=JAHRE_FIRMA)).strftime("%Y-%m-%d")
    j1 = (heute - pd.DateOffset(years=1)).strftime("%Y-%m-%d")
    for t, g in d[d.filed >= ab].groupby("t"):
        g1 = g[g.filed >= j1]
        firmen_teil[t] = {"z": [_zeile(r) for r in g.sort_values(["filed", "acc"], ascending=False).itertuples()],
                          "j": {"kauf": round(float(g1[g1.code == "P"].wert.sum())), "n_kauf": int(g1[g1.code == "P"].owner.nunique()),
                                "verkauf": round(float(g1[g1.code == "S"].wert.sum())),
                                "n_verkauf": int(g1[g1.code == "S"].owner.nunique())}}
    monatsdatei(d, name)
    (out / name).mkdir(parents=True, exist_ok=True)
    teile: dict[str, dict] = {}
    for t, v in firmen_teil.items():
        teile.setdefault(t[0].upper() if t[0].isalpha() else "0", {})[t] = v
    for k, v in teile.items():
        if name == "insider":   # Bestand: wie bisher nur JSON
            (out / name / f"{k}.json").write_text(ds.to_json({"firmen": v}), encoding="utf-8")
        else:                   # alle US-Aktien: zusaetzlich gepackt (veroeffentlicht wird die .gz-Fassung)
            firmen.schreibe_mit_gz(out / name / f"{k}.json", ds.to_json({"firmen": v}))
    (out / f"{name}.json").write_text(ds.to_json({
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "stand": stand, "n_firmen": int(d.t.nunique()),
        "erste": str(d.filed.min()), "n": int(len(d)),
        "quelle": "SEC Form 4 (Insider Transactions Data Sets und tägliche EDGAR-Meldungen)",
        "spalten": ["Einreichung", "Handel", "Ticker", "Insider", "Rolle", "Art", "Aktien", "Preis", "Wert", "Bestand danach",
                    "Änderung %", "Plan 10b5-1", "Melder", "Meldung"],
        "neueste": [_zeile(r) for r in neueste.itertuples()],
        "monate": [monats_top(d, m) for m in reversed(monate)],
        "tage": TAGE_LISTE, "dateien": sorted(teile)}), encoding="utf-8")
    print(f"{'Insider' if name == 'insider' else 'Insider alle US-Aktien'}: {len(d)} Käufe/Verkäufe am Markt seit {d.filed.min()} für {d.t.nunique()} Firmen, Stand {stand}, "
          f"letzte {TAGE_LISTE} Tage {len(neueste)} · {time.time() - t0:.0f} s", flush=True)
    return 1 if d.t.nunique() < min_firmen else 0   # zu wenige Firmen: Pipeline behaelt den alten Stand (veraltet markiert)


if __name__ == "__main__":
    if "--us" in sys.argv:
        sys.exit(main_us())
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT))
