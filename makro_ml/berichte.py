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


_EINHEIT = {"millions": 1e6, "thousands": 1e3, "billions": 1e9}
_PER_SHARE = re.compile(r"PerShare|Per(?:Basic|Diluted|BasicAndDiluted)Share|PerUnit|NumberOfShares|SharesOutstanding|SharesIssued")
# Seit 25.12.2026 auch ...PerBasicShare / ...PerDilutedShare (z. B. Airbnb: IncomeLossFromContinuingOperationsPerBasicShare)
# als je-Aktie-Zeile: frueher mit der Tabelleneinheit multipliziert (4,10 $ -> 4.100.000); _PS_STAND merkt die Korrektur.
_PS_NEU = re.compile(r"Per(?:Basic|Diluted|BasicAndDiluted)Share")
_PS_STAND = 1


def _einheit(title: str) -> float:
    """Einheit der Betraege laut Tabellenkopf: '$ in Millions'; nur 'shares in Millions' (DuPont 2024: Dollar in
    vollen Betraegen, Aktien in Mio.) gilt nicht fuer Dollar; sonst ein allgemeines 'In Millions'."""
    m = re.search(r"\$\s*in\s+(millions|thousands|billions)", title, re.I)
    if m:
        return _EINHEIT[m.group(1).lower()]
    m = re.search(r"(?<!shares )\bin\s+(millions|thousands|billions)", title, re.I)
    return _EINHEIT[m.group(1).lower()] if m else 1.0


def _einheit_korrigieren(out: dict) -> bool:
    """Zwischengespeicherte Tabellen, die frueher mit der Aktien-Einheit ('shares in Millions') multipliziert wurden,
    auf die Dollar-Einheit zuruecksetzen; je-Aktie-Zeilen ...PerBasicShare/...PerDilutedShare, die frueher mit der
    Tabelleneinheit multipliziert wurden, zurueckrechnen (_PS_STAND). True, wenn etwas geaendert wurde."""
    neu = False
    if out.get("_ps") != _PS_STAND:
        for t in out.values():
            if not isinstance(t, dict) or "rows" not in t:
                continue
            sc = t.get("scale", 1.0) or 1.0
            if sc != 1.0:
                for r in t["rows"]:
                    if _PS_NEU.search(r["el"]) and not re.search(r"PerShare|PerUnit", r["el"]):
                        r["vals"] = {d: v / sc for d, v in r["vals"].items()}
        out["_ps"] = _PS_STAND
        neu = True
    for t in out.values():
        if not isinstance(t, dict) or "title" not in t or "rows" not in t:
            continue
        soll = _einheit(t["title"])
        alt = t.get("scale", 1.0) or 1.0
        if soll != alt:
            f = soll / alt
            for r in t["rows"]:
                if not _PER_SHARE.search(r["el"]):
                    r["vals"] = {d: v * f for d, v in r["vals"].items()}
            t["scale"] = soll
            neu = True
    return neu


def parse_table(h: str) -> dict:
    """R<n>.htm -> {"scale": Faktor, "dates": [...], "rows": [{"el", "label", "vals": {datum: wert}}]}.
    Betraege werden mit der Einheit der Tabelle ($ in Millions/Thousands) multipliziert; je-Aktie-Zeilen nicht."""
    head = re.search(r"<th[^>]*class=\"tl\"[^>]*>(.*?)</th>", h, re.S)
    title = html.unescape(re.sub(r"<[^>]+>", " ", head.group(1))) if head else ""
    scale = _einheit(title)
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
        per_share = bool(_PER_SHARE.search(name))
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
# GuV in einer gemeinsamen Aufstellung mit dem sonstigen Ergebnis (ASC 220 erlaubt eine einzige Aufstellung), z. B.
# Camden 'Statements Of Income And Comprehensive Income', AEP 'Statements of Comprehensive Income'. Nur wenn der
# Bericht keine eigene GuV hat (dann ist die Aufstellung des Gesamtergebnisses die GuV).
_IS_GESAMT = lambda n: re.search(r"(statements? of|income statements?).*comprehensive|comprehensive (income|earnings|loss)", n, re.I)
_KV = 3   # 2 = GuV auch '(Loss) Earnings', Sonderzeichen im Titel, gemeinsame Aufstellung mit dem sonstigen Ergebnis;
#            3 = GuV auch ohne Rubrik 'Statements' (aeltere Berichte: keine oder 'Uncategorized', nur die ersten 10 Tabellen)


def _titel(n: str) -> str:
    """Titel fuer die Erkennung: '(Loss)'/'(Income)'-Einschuebe und Sonderzeichen weg ('Statements of (Loss) Earnings',
    'STATEMENTS??OF??CONSOLIDATED??INCOME')."""
    n = re.sub(r"\((loss|income|deficit|earnings)\)", " ", n, flags=re.I)
    return re.sub(r"[^A-Za-z]+", " ", n).strip()


def statements(cik: int, acc: str) -> dict:
    """Kapitalflussrechnung (cf), GuV (is) und Bilanz (bs) eines Jahresberichts; dauerhaft zwischengespeichert."""
    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / f"{cik}_{acc}.json"
    if path.exists():
        old = json.loads(path.read_text())
        if "is" in old or old.get("_kv") == _KV:   # aeltere Eintraege ohne GuV einmal neu lesen (Titelerkennung 2/3)
            if _einheit_korrigieren(old):
                path.write_text(json.dumps(old))
            return old
    a = acc.replace("-", "")
    try:
        fs = ET.fromstring(_get(f"{BASE}/{cik}/{a}/FilingSummary.xml"))
    except Exception:
        out = {"_kv": _KV}
        path.write_text(json.dumps(out))
        return out
    reps = [(r.findtext("ShortName") or "", r.findtext("HtmlFileName") or "", r.findtext("MenuCategory") or "") for r in fs.iter("Report")]
    out = {"_kv": _KV, "_ps": _PS_STAND}
    for kind, test in _KIND.items():
        cand = [x for x in reps if x[2] == "Statements" and test(_titel(x[0])) and not re.search(r"parenthetical", x[0], re.I)]
        if kind == "is" and not cand:
            cand = [x for x in reps if x[2] == "Statements" and _IS_GESAMT(_titel(x[0]))
                    and not re.search(r"parenthetical", x[0], re.I)]
        if kind == "is" and not cand:   # aeltere Berichte ohne Rubrik (eBay 2013) oder 'Uncategorized' (Constellation 2021)
            frei = [x for x in reps[:10] if x[2] in ("", "Uncategorized") and not re.search(r"parenthetical", x[0], re.I)]
            cand = [x for x in frei if test(_titel(x[0]))] or [x for x in frei if _IS_GESAMT(_titel(x[0]))]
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


# ------------------------------------------------------------------ Quartals-/Jahresberichte: Bilanz und Deckblatt
def all_reports(cik: int) -> list[dict]:
    """Alle Quartals- (10-Q) und Jahresberichte (10-K) ab 2009: Nummer, Stichtag, Einreichungsdatum, CIK.
    Zwischenspeicher 6 Tage."""
    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / f"{cik}_liste_q.json"
    if path.exists() and time.time() - path.stat().st_mtime < firmen.SEC_MAX_AGE_DAYS * 86400:
        return json.loads(path.read_text())
    out = []
    for c in [cik] + ([firmen.PREDECESSOR[cik]] if cik in firmen.PREDECESSOR else []):
        s = json.loads(_get(f"https://data.sec.gov/submissions/CIK{c:010d}.json"))
        blocks = [s["filings"]["recent"]] + [json.loads(_get(f"https://data.sec.gov/submissions/{f['name']}")) for f in s["filings"].get("files", [])]
        for r in blocks:
            for i, form in enumerate(r["form"]):
                if form in ("10-K", "10-Q") and r["reportDate"][i] and r["filingDate"][i] >= "2009-06-01":
                    out.append({"acc": r["accessionNumber"][i], "end": r["reportDate"][i], "filed": r["filingDate"][i],
                                "form": form, "cik": c})
    out.sort(key=lambda x: (x["end"], x["filed"]))
    path.write_text(json.dumps(out))
    return out


def parse_cover(h: str) -> dict:
    """Deckblatt (Cover) -> {"date": Stichtag der Aktienangaben, "classes": [{"symbol", "title", "shares"}]}.
    Gattungen werden ueber die Gruppenzeilen (z. B. StatementClassOfStockAxis "Common Class A [Member]") getrennt;
    ohne Gruppenzeilen ueber die Reihenfolge Titel -> Symbol -> Aktien. Der Stichtag ist das Datum der Spalte, in der
    die Aktienzahl steht (bei Jahresberichten gibt es zusaetzlich eine Spalte fuer den Streubesitz-Stichtag).
    Einheit laut Tabellenkopf (shares in Billions/Millions/Thousands)."""
    head = re.search(r"<th[^>]*class=\"tl\"[^>]*>(.*?)</th>", h, re.S)
    title = html.unescape(re.sub(r"<[^>]+>", " ", head.group(1))) if head else ""
    scale = (1e9 if re.search(r"shares in Billions", title, re.I) else 1e6 if re.search(r"shares in Millions", title, re.I)
             else 1e3 if re.search(r"shares in Thousands", title, re.I) else 1.0)
    dates = [_date(th) for th in re.findall(r"<th[^>]*class=\"th\"[^>]*>(.*?)</th>", h, re.S)]
    dates = [d for d in dates if d]
    groups, cur, sdates = [], None, []
    axis_mode = "Axis" in h and re.search(r"ClassOfStockAxis", h) is not None

    def new():
        g = {"symbol": None, "title": None, "shares": None, "member": None}
        groups.append(g)
        return g
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
        el = re.search(r"defref_([\w-]+)", tr)
        if not el:
            continue
        name = el.group(1)
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        vals = cells[1:]
        if axis_mode and name.endswith("Axis"):
            cur = new()
            cur["member"] = cells[0] if cells else None
            continue
        if name == "dei_Security12bTitle":
            if not axis_mode and (cur is None or cur["title"] or cur["shares"] is not None):
                cur = new()
            cur = cur or new()
            cur["title"] = next((v for v in vals if v), None)
        elif name == "dei_TradingSymbol":
            cur = cur or new()
            cur["symbol"] = next((v for v in vals if v), None)
        elif name == "dei_EntityCommonStockSharesOutstanding":
            idx = next((i for i, v in enumerate(vals) if _num(v) is not None), None)
            if idx is None:
                continue
            if cur is None or cur["shares"] is not None:
                cur = new()
            cur["shares"] = _num(vals[idx]) * scale
            if idx < len(dates):
                sdates.append(dates[idx])
    # Symbol und Aktienzahl in getrennten Gruppen (Gruppenzeile zwischen Symbol und Aktien): der Reihe nach zuordnen.
    # Anleihen, Vorzugs- und Depotaktien haben keine Stamm-Aktienzahl und bleiben aussen vor.
    common = lambda g: not re.search(r"note|debenture|bond|preferred|depositary|warrant|right", g["title"] or "", re.I)  # noqa: E731
    sym_only = [g for g in groups if g["symbol"] and g["shares"] is None and common(g)]
    sh_only = [g for g in groups if g["shares"] is not None and not g["symbol"]]
    if sym_only and len(sym_only) <= len(sh_only):
        for g_sym, g_sh in zip(sym_only, sh_only):
            g_sh["symbol"], g_sh["title"] = g_sym["symbol"], g_sh["title"] or g_sym["title"]
            g_sh["member"] = g_sh["member"] or g_sym["member"]
    classes = [g for g in groups if g["shares"] is not None]
    return fix_symbol_class({"date": max(sdates) if sdates else (dates[-1] if dates else None), "classes": classes})


def _class_name(s: str | None) -> str:
    s = re.sub(r"\(.*?\)|\[member\]", "", s or "", flags=re.I)
    return re.sub(r"\s+", " ", s).strip().lower()


def fix_symbol_class(cover: dict) -> dict:
    """Boersenkuerzel der richtigen Gattung zuordnen: Stehen Titel und Kuerzel vor der ersten Gruppenzeile (z. B. AOS:
    Titel 'Common Stock', danach Gruppen 'Class A Common Stock' und 'Common Stock'), landet das Kuerzel beim
    Zuordnen der Reihe nach bei der ersten Gattung. Passt der Titel nicht zur eigenen Gruppe, aber genau zu einer
    anderen Gattung ohne Kuerzel, wandern Kuerzel und Titel dorthin. Gilt auch fuer zwischengespeicherte Deckblaetter."""
    cls = (cover or {}).get("classes") or []
    for g in cls:
        if not (g.get("symbol") and g.get("title") and g.get("member")):
            continue
        t = _class_name(g["title"])
        if t == _class_name(g["member"]):
            continue
        oth = [o for o in cls if o is not g and not o.get("symbol") and _class_name(o.get("member")) == t]
        if len(oth) == 1:
            oth[0]["symbol"], oth[0]["title"] = g["symbol"], oth[0].get("title") or g["title"]
            g["symbol"], g["title"] = None, None
    return cover


def filing_tables(cik: int, acc: str) -> dict:
    """Bilanz (bs) und Deckblatt (cover) eines Quartals- oder Jahresberichts; dauerhaft zwischengespeichert."""
    DIR.mkdir(parents=True, exist_ok=True)
    path = DIR / f"{cik}_{acc}_bc2.json"
    if path.exists():
        out = json.loads(path.read_text())
        if _einheit_korrigieren(out):
            path.write_text(json.dumps(out))
        if out.get("cover"):
            fix_symbol_class(out["cover"])
        return out
    a = acc.replace("-", "")
    out = {}
    try:
        fs = ET.fromstring(_get(f"{BASE}/{cik}/{a}/FilingSummary.xml"))
    except Exception:
        path.write_text(json.dumps(out))
        return out
    reps = [(r.findtext("ShortName") or "", r.findtext("HtmlFileName") or "", r.findtext("MenuCategory") or "") for r in fs.iter("Report")]
    cov = [x for x in reps if re.search(r"cover|document and entity", x[0], re.I) and x[1]]
    bs = [x for x in reps if x[2] == "Statements" and _KIND["bs"](x[0]) and not re.search(r"parenthetical", x[0], re.I) and x[1]]
    try:
        if cov:
            out["cover"] = parse_cover(_get(f"{BASE}/{cik}/{a}/{cov[0][1]}").decode("utf-8", "ignore"))
        if bs:
            out["bs"] = parse_table(_get(f"{BASE}/{cik}/{a}/{bs[0][1]}").decode("utf-8", "ignore"))
            out["bs"]["name"] = bs[0][0]
    except Exception:
        pass
    path.write_text(json.dumps(out))
    return out


# Schuldenzeilen der Bilanz: Zeilenname zeigt Finanzschulden; Summenzeilen, operatives Leasing, Zinsen, Steuern usw. nicht
_DEBT_LAB = re.compile(r"(\bdebt\b|borrowings?|notes? payable|loans? payable|loans and notes|commercial paper|finance lease|"
                       r"capital lease|senior notes|convertible|credit facilit|term loan|debentures|bonds payable)", re.I)
_NOT_DEBT = re.compile(r"(^total\b|operating lease|interest|accrued|deferred|income tax|held for sale|securities sold|"
                       r"repurchase agreement|deposits?\b|policyholder|unamortized|issuance costs|guarantee)", re.I)


def bs_items(bs: dict) -> dict:
    """Aus der Bilanz (Spalte des Stichtags): Schuldenzeilen mit Abschnitt (kurz-/langfristig) und Gruppe, deren Summe,
    Minderheitsanteile, Vorzugsaktien und ob dieselbe Schuldenposition in getrennten Gruppen vorkommt (z. B.
    Industrie- und Finanzierungsgeschaeft). Die Zeilen einer Bilanz schliessen sich gegenseitig aus; Segmentzeilen
    (Gruppen nach einer ...Axis-Zeile) werden nur gezaehlt, wenn es fuer denselben Posten keine Konzernzeile gibt."""
    if not bs or not bs.get("dates"):
        return {}
    d0 = bs["dates"][0]
    lines, sec, group = [], None, ""
    for r in bs.get("rows", []):
        el = r["el"]
        if el.endswith("Axis") or (not r["vals"] and re.search(r"Member$", el)):
            group, sec = r["label"], None
            continue
        if re.search(r"LiabilitiesAndStockholdersEquityAbstract$|LiabilitiesAndEquityAbstract$", el):
            sec = "offen"     # Passivseite beginnt, Abschnitt (kurz-/langfristig) noch offen - z. B. ohne eigene Kopfzeile
            continue
        if re.search(r"LiabilitiesCurrentAbstract$", el):
            sec = "kurz"
            continue
        # Kopfzeilen einzelner Schuldenposten (auch in Segmentbloecken unterhalb der Bilanz, z. B. CAT)
        if re.search(r"(ShortTermBorrowings|LongTermDebtCurrent|DebtCurrent|CommercialPaper)Abstract$", el):
            sec = "kurz"
            continue
        if re.search(r"LongTermDebtNoncurrentAbstract$", el):
            sec = "lang"
            continue
        if re.search(r"(LiabilitiesNoncurrentAbstract|LiabilitiesAbstract)$", el):
            sec = "lang" if sec != "kurz" or "Noncurrent" in el else sec
            continue
        if el.endswith("_LiabilitiesCurrent"):
            sec = "lang"
            continue
        if re.search(r"(Assets\w*Abstract|EquityAbstract)$", el) or el.endswith("_Liabilities"):
            sec = None
            continue
        if sec is None or d0 not in r["vals"]:
            continue
        if _DEBT_LAB.search(r["label"]) and not _NOT_DEBT.search(r["label"]):
            lines.append({"el": el, "label": r["label"], "v": r["vals"][d0], "sec": sec, "group": group})
    main = [x for x in lines if not x["group"]]
    seg = [x for x in lines if x["group"] and not any(m["el"] == x["el"] for m in main)]
    use = main + seg
    els_by_group = {}
    for x in seg:
        els_by_group.setdefault(x["el"], set()).add(x["group"])
    dup = sorted(e for e, g in els_by_group.items() if len(g) > 1)
    rows = bs.get("rows", [])
    # Minderheitsanteile: zuerst der Posten MinorityInterest, sonst eine Zeile mit passender Bezeichnung - nie eine
    # Summenzeile (z. B. "Liabilities, noncontrolling interests, and equity")
    nci = [r["vals"][d0] for r in rows if d0 in r["vals"] and r["el"].endswith("_MinorityInterest")
           and not re.search(r"^total|redeemable", r["label"], re.I)]
    if not nci:
        nci = [r["vals"][d0] for r in rows if d0 in r["vals"] and re.search(r"noncontrolling interest", r["label"], re.I)
               and not re.search(r"^total|redeemable|liabilities|equity|stockholders|shareholders", r["label"], re.I)
               and not re.search(r"(Liabilities\w*|Equity\w*|_Liabilities)$", r["el"])]
    # Hinweis auf Schulden: irgendein Schulden-Posten (auch Kopfzeile oder Segmentzeile) in der Bilanz
    hint = any(re.search(r"(ShortTermBorrowings|LongTermDebt|DebtCurrent|CommercialPaper|NotesPayable|LinesOfCredit|"
                         r"SecuredDebt|UnsecuredDebt|ConvertibleNotes|SeniorNotes|FinanceLeaseLiabilit|DebtInstrumentCarrying)",
                         r["el"]) for r in rows)
    pref = [r["vals"][d0] for r in rows if d0 in r["vals"] and re.search(r"PreferredStockValue", r["el"])]
    return {"date": d0, "lines": use, "sum": float(sum(x["v"] for x in use)) if use else None, "dup": dup,
            "groups": sorted({g for e in dup for g in els_by_group[e]}), "nci": nci[0] if nci else 0.0,
            "nci_line": bool(nci), "pref": pref[0] if pref else 0.0, "pref_line": bool(pref), "debt_hint": hint}


def class_eps(tab: dict, d: str) -> dict:
    """Gewinn je Aktie (verwaessert, sonst unverwaessert) je Aktiengattung aus der Gewinn- und Verlustrechnung eines
    Jahresberichts zum Stichtag d (+-10 Tage): {"blocks": {Gattungs-Bezeichnung: EPS}, "plain": EPS ohne Gattungsblock}.
    Gattungsbloecke = Gruppenzeilen der StatementClassOfStockAxis (z. B. "Class B-1 common stock")."""
    out = {"blocks": {}, "plain": None}
    if not tab:
        return out
    dd = next((x for x in tab.get("dates", []) if abs((datetime.fromisoformat(x) - datetime.fromisoformat(str(d)[:10])).days) <= 10), None)
    if dd is None:
        return out
    member, got = None, {}
    for r in tab.get("rows", []):
        el = r["el"]
        if el.endswith("Axis"):
            member = r["label"] if el.endswith("ClassOfStockAxis") else None
            continue
        # Rangfolge: EPS verwaessert > unverwaessert > EPS aus fortgefuehrtem Geschaeft (nur wenn die GuV kein
        # Gesamt-EPS zeigt, z. B. Airbnb: "IncomeLossFromContinuingOperationsPerDilutedShare")
        kind = 4 if el.endswith("EarningsPerShareDiluted") or el.endswith("EarningsPerShareBasicAndDiluted") else \
            3 if el.endswith("EarningsPerShareBasic") else \
            2 if el.endswith("IncomeLossFromContinuingOperationsPerDilutedShare") or \
            el.endswith("IncomeLossFromContinuingOperationsPerBasicAndDilutedShare") else \
            1 if el.endswith("IncomeLossFromContinuingOperationsPerBasicShare") else 0
        if not kind or dd not in r["vals"] or r["vals"][dd] is None:
            continue
        key = member or ""
        if got.get(key, (0,))[0] < kind:
            got[key] = (kind, float(r["vals"][dd]))
    out["plain"] = got.pop("", (0, None))[1]
    out["blocks"] = {k: v[1] for k, v in got.items()}
    return out
