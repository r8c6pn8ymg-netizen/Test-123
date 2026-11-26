"""US-Fundamentaldaten aus SEC EDGAR (companyfacts + submissions), ohne API-Key."""
from __future__ import annotations

import logging
from datetime import date, timedelta

import requests

from .. import progress
from ..db import Database
from ..util import RateLimiter, retry

log = logging.getLogger("atlas.edgar")
ORIGIN = "SEC EDGAR"

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{acc}/{doc}"

REVENUE_TAGS = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet"]
COST_TAGS = ["CostOfRevenue", "CostOfGoodsAndServicesSold"]
QUARTER_DAYS = (80, 100)   # "etwa 90 Tage"
ANNUAL_DAYS = (350, 380)
VALID_FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A", "10-KT", "20-F", "40-F"}

_limiter = RateLimiter(5)   # höchstens 5 Requests pro Sekunde


# --------------------------------------------------------------------------- Parser
def _d(s: str) -> date:
    return date.fromisoformat(s)


def _days(start: str, end: str) -> int:
    return (_d(end) - _d(start)).days + 1


def duration_facts(entries: list[dict]) -> dict[tuple[str, str], float]:
    """{(start, end): wert}; bei mehrfach gemeldeten Perioden gewinnt die zuletzt eingereichte."""
    best: dict[tuple[str, str], tuple[str, float]] = {}
    for e in entries:
        if "start" not in e or "end" not in e or e.get("val") is None:
            continue
        if e.get("form") and e["form"] not in VALID_FORMS:
            continue
        key = (e["start"], e["end"])
        filed = e.get("filed", "")
        if key not in best or filed >= best[key][0]:
            best[key] = (filed, float(e["val"]))
    return {k: v for k, (_, v) in best.items()}


def quarterly_values(entries: list[dict]) -> dict[str, dict]:
    """Quartalswerte je Periodenende.

    Nur Perioden mit ~90 Tagen Laufzeit gelten als Quartal. Für Geschäftsjahre (~365 Tage),
    zu denen kein direkt gemeldetes 4. Quartal existiert, wird Q4 = GJ − (Q1+Q2+Q3) berechnet
    (computed=True), sofern genau drei Quartale innerhalb des Geschäftsjahres vorliegen.
    Rückgabe: {end: {"start", "end", "value", "computed"}}
    """
    facts = duration_facts(entries)
    quarters: dict[str, dict] = {}
    annuals = []
    for (start, end), val in facts.items():
        n = _days(start, end)
        if QUARTER_DAYS[0] <= n <= QUARTER_DAYS[1]:
            quarters[end] = {"start": start, "end": end, "value": val, "computed": False}
        elif ANNUAL_DAYS[0] <= n <= ANNUAL_DAYS[1]:
            annuals.append((start, end, val))
    for start, end, val in annuals:
        if end in quarters:
            continue  # Q4 wurde direkt gemeldet
        inside = [q for q in quarters.values()
                  if q["start"] >= start and q["end"] < end and not q["computed"]]
        if len(inside) != 3:
            continue
        inside.sort(key=lambda q: q["end"])
        q4_start = (_d(inside[-1]["end"]) + timedelta(days=1)).isoformat()
        if not (QUARTER_DAYS[0] <= _days(q4_start, end) <= QUARTER_DAYS[1]):
            continue
        quarters[end] = {"start": q4_start, "end": end,
                         "value": val - sum(q["value"] for q in inside), "computed": True}
    return quarters


def annual_periods(entries: list[dict]) -> list[tuple[str, str]]:
    facts = duration_facts(entries)
    return sorted((s, e) for (s, e) in facts if ANNUAL_DAYS[0] <= _days(s, e) <= ANNUAL_DAYS[1])


def _tag_entries(facts: dict, tag: str, unit: str) -> list[dict]:
    try:
        return facts["facts"]["us-gaap"][tag]["units"][unit]
    except (KeyError, TypeError):
        return []


def _merged(facts: dict, tags: list[str], unit: str) -> tuple[dict[str, dict], dict[str, str]]:
    """Tags der Reihe nach: je Periode gewinnt der erste Tag, der einen Wert hat."""
    out: dict[str, dict] = {}
    used: dict[str, str] = {}
    for tag in tags:
        for end, q in quarterly_values(_tag_entries(facts, tag, unit)).items():
            if end not in out:
                out[end] = q
                used[end] = tag
    return out, used


def fiscal_label(end: str, annual_ends: list[str]) -> str:
    """'Qn GJyyyy' aus der Lage des Quartals relativ zu den Geschäftsjahresenden."""
    e = _d(end)
    later = [a for a in annual_ends if _d(a) >= e - timedelta(days=5)]
    if later:
        fy_end = _d(min(later, key=lambda a: _d(a)))
    elif annual_ends:
        last = _d(max(annual_ends))
        fy_end = last
        while fy_end < e - timedelta(days=5):
            fy_end = date(fy_end.year + 1, fy_end.month, min(fy_end.day, 28))
    else:
        return ""
    months_before = round((fy_end - e).days / 30.44)
    qn = 4 - round(months_before / 3)
    if not 1 <= qn <= 4:
        return f"GJ{fy_end.year}"
    return f"Q{qn} GJ{fy_end.year}"


def parse_company_facts(facts: dict, n_quarters: int = 8) -> list[dict]:
    revenue, rev_tags = _merged(facts, REVENUE_TAGS, "USD")
    net, _ = _merged(facts, ["NetIncomeLoss"], "USD")
    eps, _ = _merged(facts, ["EarningsPerShareDiluted"], "USD/shares")
    gross, _ = _merged(facts, ["GrossProfit"], "USD")
    cost, _ = _merged(facts, COST_TAGS, "USD")
    annual_ends = sorted({e for tag in REVENUE_TAGS + ["NetIncomeLoss"]
                          for (_, e) in annual_periods(_tag_entries(facts, tag, "USD"))})
    ends = sorted(set(revenue) | set(net), reverse=True)[:n_quarters]
    rows = []
    for end in ends:
        rv = revenue.get(end)
        ni = net.get(end)
        ep = eps.get(end)
        computed = []
        start = (rv or ni)["start"]
        rev_val = rv["value"] if rv else None
        if rv and rv["computed"]:
            computed.append("Umsatz")
        if ni and ni["computed"]:
            computed.append("Nettogewinn")
        if ep and ep["computed"]:
            computed.append("EPS")
        gm = None
        if rev_val:
            if end in gross:
                gm = gross[end]["value"] / rev_val
                if gross[end]["computed"]:
                    computed.append("Bruttomarge")
            elif end in cost:
                gm = (rev_val - cost[end]["value"]) / rev_val
                computed.append("Bruttomarge (Umsatz − CostOfRevenue)")
        nm = (ni["value"] / rev_val) if (ni and rev_val) else None
        rows.append({
            "period_start": start, "period_end": end, "label": fiscal_label(end, annual_ends),
            "revenue": rev_val, "net_income": ni["value"] if ni else None,
            "eps_diluted": round(ep["value"], 4) if ep else None, "gross_margin": gm, "net_margin": nm,
            "computed": computed, "revenue_tag": rev_tags.get(end),
        })
    return rows


def parse_filings(sub: dict, cik: int, forms=("10-K", "10-Q", "8-K"), limit: int = 12) -> list[dict]:
    rec = (sub.get("filings") or {}).get("recent") or {}
    keys = ["form", "accessionNumber", "filingDate", "reportDate", "primaryDocument", "primaryDocDescription"]
    cols = [rec.get(k) or [] for k in keys]
    rows = []
    for vals in zip(*cols):
        r = dict(zip(keys, vals))
        if r["form"] not in forms or not r["primaryDocument"]:
            continue
        rows.append({
            "form": r["form"], "accession": r["accessionNumber"], "filing_date": r["filingDate"],
            "report_date": r["reportDate"], "description": r["primaryDocDescription"] or r["form"],
            "url": ARCHIVE_URL.format(cik=int(cik), acc=r["accessionNumber"].replace("-", ""),
                                      doc=r["primaryDocument"]),
        })
    rows.sort(key=lambda x: x["filing_date"], reverse=True)
    picked = rows[:limit]
    # Sicherstellen, dass die neueste Meldung je Formular dabei ist
    for f in forms:
        if not any(p["form"] == f for p in picked):
            first = next((r for r in rows if r["form"] == f), None)
            if first:
                picked.append(first)
    picked.sort(key=lambda x: x["filing_date"], reverse=True)
    return picked


# --------------------------------------------------------------------------- Abruf
class EdgarClient:
    def __init__(self, email: str):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": f"AtlasTerminal/1.0 ({email})",
                                     "Accept-Encoding": "gzip, deflate"})
        self._cik_map: dict[str, int] | None = None

    def get_json(self, url: str) -> dict:
        def _do():
            _limiter.wait()
            r = self.session.get(url, timeout=60)
            r.raise_for_status()
            return r.json()
        return retry(_do, attempts=3, base_delay=2.0, what=f"SEC {url}")

    def cik_for(self, symbol: str) -> int | None:
        if self._cik_map is None:
            data = self.get_json(TICKERS_URL)
            self._cik_map = {str(v["ticker"]).upper(): int(v["cik_str"]) for v in data.values()}
        s = symbol.upper()
        return self._cik_map.get(s) or self._cik_map.get(s.replace(".", "-"))


def store_fundamentals(db: Database, symbol: str, rows: list[dict], source: str) -> None:
    with db.connect() as c:
        c.execute("DELETE FROM fundamentals WHERE symbol=?", (symbol,))
        c.executemany(
            "INSERT INTO fundamentals(symbol,period_end,period_start,label,revenue,net_income,eps_diluted,"
            "gross_margin,net_margin,computed,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            [(symbol, r["period_end"], r.get("period_start"), r.get("label"), r.get("revenue"),
              r.get("net_income"), r.get("eps_diluted"), r.get("gross_margin"), r.get("net_margin"),
              ", ".join(r.get("computed") or []), source) for r in rows])


def update_us(db: Database, tickers: list, email: str, show_progress: bool = False,
              total: int | None = None, offset: int = 0) -> dict:
    client = EdgarClient(email)
    result = {}
    for i, t in enumerate(tickers, 1):
        try:
            cik = client.cik_for(t.symbol)
            if cik is None:
                raise LookupError(f"Kein CIK für {t.symbol} in company_tickers.json")
            facts = client.get_json(FACTS_URL.format(cik=cik))
            rows = parse_company_facts(facts)
            if not rows:
                raise ValueError("Keine Quartalswerte in companyfacts gefunden")
            store_fundamentals(db, t.symbol, rows, ORIGIN)
            sub = client.get_json(SUBMISSIONS_URL.format(cik=cik))
            filings = parse_filings(sub, cik)
            with db.connect() as c:
                c.execute("DELETE FROM filings WHERE symbol=?", (t.symbol,))
                c.executemany("INSERT OR REPLACE INTO filings(symbol,accession,form,filing_date,report_date,"
                              "description,url) VALUES(?,?,?,?,?,?,?)",
                              [(t.symbol, f["accession"], f["form"], f["filing_date"], f["report_date"],
                                f["description"], f["url"]) for f in filings])
            db.kv_set(f"cik:{t.symbol}", cik)
            db.set_status("fundamentals", t.symbol, True,
                          f"{len(rows)} Quartale, {len(filings)} Meldungen (CIK {cik})", ORIGIN)
            result[t.symbol] = None
        except Exception as exc:  # noqa: BLE001
            msg = f"{type(exc).__name__}: {exc}"
            log.error("EDGAR %s: %s", t.symbol, msg)
            db.set_status("fundamentals", t.symbol, False, msg, ORIGIN)
            result[t.symbol] = msg
        if show_progress:
            progress.step(offset + i)
    return result
