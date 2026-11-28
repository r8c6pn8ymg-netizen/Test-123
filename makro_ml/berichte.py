"""Liest die Abschluss-Tabellen direkt aus den Jahresberichten (10-K) bei der SEC - so, wie die Firma sie
veroeffentlicht, inklusive firmeneigener Posten (z. B. wy_PaymentsForCapitalExpenditures...), die im
einheitlichen SEC-Datensatz (companyfacts) fehlen.

Quelle je Bericht: FilingSummary.xml (Verzeichnis der Tabellen) und die daraus erzeugten Tabellen R<n>.htm
(Kapitalflussrechnung, Gewinn- und Verlustrechnung, Bilanz). Jeder Bericht wird einmal geladen und dauerhaft
zwischengespeichert (ein veroeffentlichter Bericht aendert sich nicht).

Genutzt von firmen.py (Investitionen, wo der Standardposten fehlt) und pruefe_firmen.py (Gegenpruefung).
"""
from __future__ import annotations

import html
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime

import data_sources as ds
import firmen

DIR = ds.CACHE / "sec_berichte"
BASE = "https://www.sec.gov/Archives/edgar/data"
_MON = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _get(url: str) -> bytes:
    b = firmen._get(url, firmen.SEC_UA)
    time.sleep(0.12)  # SEC: hoechstens 10 Abfragen je Sekunde
    return b


def annual_reports(cik: int) -> list[dict]:
    """Alle Jahresberichte (10-K, ohne Aenderungen 10-K/A) einer Firma: Nummer, Stichtag, Einreichungsdatum.
    Zwischenspeicher 6 Tage (neue Berichte kommen hinzu)."""
    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / f"{cik}_liste.json"
    if path.exists() and time.time() - path.stat().st_mtime < firmen.SEC_MAX_AGE_DAYS * 86400:
        return json.loads(path.read_text())
    out = []
    for c in [cik] + ([firmen.PREDECESSOR[cik]] if cik in firmen.PREDECESSOR else []):   # neue Holding: alte Berichte mit
        s = json.loads(_get(f"https://data.sec.gov/submissions/CIK{c:010d}.json"))
        blocks = [s["filings"]["recent"]] + [json.loads(_get(f"https://data.sec.gov/submissions/{f['name']}")) for f in s["filings"].get("files", [])]
        for r in blocks:
            for i, form in enumerate(r["form"]):
                if form == "10-K" and r["reportDate"][i] and r["filingDate"][i] >= "2009-06-01":   # Tabellen (XBRL) ab 2009
                    out.append({"acc": r["accessionNumber"][i], "end": r["reportDate"][i], "filed": r["filingDate"][i], "cik": c})
    out.sort(key=lambda x: x["end"])
    path.write_text(json.dumps(out))
    return out


def _num(txt: str) -> float | None:
    t = html.unescape(re.sub(r"<[^>]+>", "", txt)).strip()
    t = re.sub(r"\[\d+\]", "", t).replace("$", "").replace(",", "").replace(" ", "").strip()
    if t in ("", "-", "—", "–"):
        return None
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").strip()
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def _date(txt: str) -> str | None:
    m = re.search(r"([A-Z][a-z]{2})\.? (\d{1,2}), (\d{4})", html.unescape(re.sub(r"<[^>]+>", "", txt)))
    if not m or m.group(1).lower() not in _MON:
        return None
    return f"{int(m.group(3)):04d}-{_MON[m.group(1).lower()]:02d}-{int(m.group(2)):02d}"


def parse_table(h: str) -> dict:
    """R<n>.htm -> {"scale": Faktor, "dates": [...], "rows": [{"el", "label", "vals": {datum: wert}}]}.
    Betraege werden mit der Einheit der Tabelle ($ in Millions/Thousands) multipliziert; je-Aktie-Zeilen nicht."""
    head = re.search(r"<th[^>]*class=\"tl\"[^>]*>(.*?)</th>", h, re.S)
    title = html.unescape(re.sub(r"<[^>]+>", " ", head.group(1))) if head else ""
    scale = 1e6 if re.search(r"in Millions", title, re.I) else 1e3 if re.search(r"in Thousands", title, re.I) else \
        1e9 if re.search(r"in Billions", title, re.I) else 1.0
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S)
    dates = []
    for tr in trs[:4]:   # Kopfzeilen: Spalten-Datum
        ds_ = [_date(th) for th in re.findall(r"<th[^>]*class=\"th\"[^>]*>(.*?)</th>", tr, re.S)]
        if any(ds_):
            dates = ds_
    rows = []
    for tr in trs:
        el = re.search(r"defref_([\w-]+)", tr)
        if not el:
            continue
        lab = re.search(r"<a[^>]*>(.*?)</a>", tr, re.S)
        cells = re.findall(r"<td class=\"(?:nump|num|text)\"[^>]*>(.*?)</td>", tr, re.S)
        name = el.group(1)
        per_share = bool(re.search(r"PerShare|PerUnit|NumberOfShares|SharesOutstanding|SharesIssued", name))
        vals = {}
        for d, c in zip(dates, cells):
            v = _num(c)
            if d and v is not None:
                vals[d] = v if per_share else v * scale
        rows.append({"el": name, "label": html.unescape(re.sub(r"<[^>]+>", "", lab.group(1))).strip() if lab else "",
                     "vals": vals})
    return {"title": title.strip(), "scale": scale, "dates": [d for d in dates if d], "rows": rows}


_KIND = {
    "cf": lambda n: re.search(r"cash\s*flow", n, re.I),
    "is": lambda n: re.search(r"(statements? of (consolidated )?(operations|income|earnings)|income statements?|"
                              r"statements? of (consolidated )?(comprehensive )?income|results of operations)", n, re.I)
    and not re.search(r"comprehensive", n, re.I),
    "bs": lambda n: re.search(r"(balance sheets?|financial (condition|position))", n, re.I),
}


def statements(cik: int, acc: str) -> dict:
    """Kapitalflussrechnung (cf), GuV (is) und Bilanz (bs) eines Jahresberichts; dauerhaft zwischengespeichert."""
    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / f"{cik}_{acc}.json"
    if path.exists():
        return json.loads(path.read_text())
    a = acc.replace("-", "")
    try:
        fs = ET.fromstring(_get(f"{BASE}/{cik}/{a}/FilingSummary.xml"))
    except Exception:
        out = {}
        path.write_text(json.dumps(out))
        return out
    reps = [(r.findtext("ShortName") or "", r.findtext("HtmlFileName") or "", r.findtext("MenuCategory") or "") for r in fs.iter("Report")]
    out = {}
    for kind, test in _KIND.items():
        cand = [x for x in reps if x[2] == "Statements" and test(x[0]) and not re.search(r"parenthetical", x[0], re.I)]
        if not cand or not cand[0][1]:
            continue
        try:
            out[kind] = parse_table(_get(f"{BASE}/{cik}/{a}/{cand[0][1]}").decode("utf-8", "ignore"))
            out[kind]["name"] = cand[0][0]
        except Exception:
            continue
    path.write_text(json.dumps(out))
    return out


# ------------------------------------------------------------------ Investitionen aus der Kapitalflussrechnung
_CAPEX_EL = re.compile(r"(PaymentsToAcquirePropertyPlantAndEquipment|PaymentsToAcquireProductiveAssets|"
                       r"PaymentsForConstructionInProcess|PaymentsToAcquireOtherPropertyPlantAndEquipment|"
                       r"PaymentsToAcquireOtherProductiveAssets|PaymentsForCapitalImprovements|"
                       r"PaymentsToAcquireOilAndGasPropertyAndEquipment|PaymentsToExploreAndDevelopOilAndGasProperties|"
                       r"PaymentsToDevelopRealEstateAssets|PaymentsToAcquireMachineryAndEquipment|PaymentsToAcquireBuildings|"
                       r"CapitalExpenditure|PropertyPlantAndEquipmentAdditions|UtilityPlant)", re.I)
_CAPEX_LAB = re.compile(r"(capital expenditure|capital investment|capital spending|purchases? of (property|premises|plant|"
                        r"equipment|fixed assets)|additions? to (property|plant|utility|oil|equipment|premises|fixed assets|"
                        r"properties)|acquisitions? of (property|plant|premises)|payments? for (property|plant|equipment)|"
                        r"investments? in (property|plant|premises)|construction expenditure|expenditures for (property|plant|"
                        r"long-lived)|property, plant and equipment|utility plant|plant additions|capitalized software|"
                        r"development of real estate|real estate development|capital improvements|purchases? of rental equipment|"
                        r"rental equipment purchases|property additions|plant construction)", re.I)
_NOT_CAPEX = re.compile(r"(proceeds|sales? of|disposal|business(es)?|compan(y|ies)|net of cash acquired|securities|"
                        r"timberlands \(|acquisitions? of timberlands|acquisitions? of real estate|real estate acquisitions?|"
                        r"joint venture|affiliates?|equity method|loans|intangible assets acquired|insurance)", re.I)


# Abfluesse im Investitionsteil, die eindeutig KEINE Sachanlagen-Investitionen sind (fuer die Eindeutigkeitspruefung)
_OTHER_OUT = re.compile(r"(securities|investments? in (affiliates?|unconsolidated|nonconsolidated|joint|equity|associated)|"
                        r"business|compan(y|ies)|acqui|loans?|notes? receivable|decommissioning|special use|trust|restricted|"
                        r"derivative|marketable|short-term|available-for-sale|held-to-maturity|time deposits?|deposits|"
                        r"^other\b|other investing|nuclear fuel|insurance|intangible|contributions?|purchases? of investments|timberlands|"
                        r"real estate|franchise|venture|policy|mortgage|receivables?|leases? (receivable|financing)|finance receivables)", re.I)


def capex_rows(cf: dict) -> list[dict] | None:
    """Zeilen der Investitionen im ERSTEN Investitionsblock der Kapitalflussrechnung (danach folgen bei gemeinsamen
    Berichten Tochterfirmen/Zweckgesellschaften - nicht doppelt zaehlen). None = nicht eindeutig: ein weiterer groesserer
    Abfluss (> 10 % der erkannten Investitionen), der weder als Investition noch als etwas anderes erkennbar ist (z. B.
    NextEra "Independent power and other investments"). Dann lieber keine Angabe als ein Teilwert."""
    rows, rest, inv, done = [], [], False, False
    for r in cf.get("rows", []):
        el, lab = r["el"], r["label"]
        if done:
            break
        if "InvestingActivities" in el and el.endswith("Abstract"):
            inv = True
            continue
        if re.search(r"NetCashProvidedByUsedInInvestingActivities", el) and not el.endswith("Abstract"):
            done = inv
            inv = False
            continue
        if not inv or not r["vals"]:
            continue
        if (_CAPEX_EL.search(el) or _CAPEX_LAB.search(lab)) and not _NOT_CAPEX.search(lab) \
                and not re.search(r"Proceeds|Sale|Disposal|Business", el):
            rows.append(r)
        elif not re.search(r"Proceeds|Sale|Disposal|Maturit|Repayment|Collection", el) and not _OTHER_OUT.search(lab) \
                and not re.search(r"proceeds|sales?\b|disposal|maturit|repayment|collection|return", lab, re.I):
            rest.append(r)
    if not rows:
        return []
    for d in cf.get("dates", []):
        cap = sum(abs(r["vals"].get(d, 0) or 0) for r in rows)
        unclear = sum(abs(v) for r in rest if (v := r["vals"].get(d)) is not None and v < 0)
        if cap and unclear > 0.1 * cap:
            return None
    return rows


def capex_by_year(cik: int, need: set[str] | None = None) -> dict[str, dict]:
    """Investitionen je Geschaeftsjahresende aus den Jahresberichten: {ende: {"val", "filed", "val0", "filed0", "rows"}}.
    val0/filed0 = erster Bericht, der das Jahr zeigt (Erstveroeffentlichung), val/filed = juengster.
    need: nur diese Geschaeftsjahresenden (spart Abrufe); None = alle."""
    out: dict[str, dict] = {}
    reps = annual_reports(cik)
    for rep in reps:
        # Ein Bericht zeigt das eigene und die zwei Vorjahre; nur laden, wenn eines davon gebraucht wird
        if need is not None and not any(abs((datetime.fromisoformat(e) - datetime.fromisoformat(rep["end"])).days) < 1150 and
                                         e <= rep["end"] for e in need):
            continue
        st = statements(rep.get("cik", cik), rep["acc"])
        rows = capex_rows(st.get("cf", {}))
        if not rows:   # keine Investitionszeile oder nicht eindeutig -> diese Jahre ohne Angabe
            continue
        for d in st["cf"].get("dates", []):
            vals = [r["vals"].get(d) for r in rows if r["vals"].get(d) is not None]
            if not vals:
                continue
            # Jahresende des Berichts kann um Tage vom companyfacts-Ende abweichen -> spaeter tolerant zugeordnet
            v = float(sum(abs(x) for x in vals))
            cur = out.get(d)
            if cur is None:
                out[d] = {"val": v, "filed": rep["filed"], "val0": v, "filed0": rep["filed"],
                          "rows": [r["label"] for r in rows if r["vals"].get(d) is not None]}
            elif rep["filed"] >= cur["filed"]:
                cur.update(val=v, filed=rep["filed"])
    return out
