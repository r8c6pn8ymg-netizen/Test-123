"""Termine wichtiger Konjunkturdaten aller Cockpit-Länder, direkt von den offiziellen Veröffentlichungskalendern.

Nur Termine (Datum, Uhrzeit), keine Werte und keine Prognosen. Jede Quelle für sich: Fällt eine aus, fehlen nur deren
Termine (Warnung), der letzte gespeicherte Stand der Seite gilt bis 40 Tage (termine._fetch).

  Euroraum        Eurostat-Veröffentlichungskalender (iCal, „Euro indicators“, 11:00 Luxemburg)
  Großbritannien  ONS-Veröffentlichungskalender (Suche je Statistik)
  Kanada          Statistics Canada „Upcoming releases“ (nur die nächsten zwei Wochen, 8:30 Ottawa)
  Australien      ABS „Future releases“ (6 Monate, Themen Wirtschaft, Industrie, Arbeit)
  Japan           Finanzministerium/Zoll: Kalender der Außenhandelsstatistik (Monatswert vorläufig, 8:50 Tokio)
  China           NBS „Regular Press Release Calendar“ des Jahres (Wirtschaftsdaten des Monats, 10:00 Peking)
  alle            S&P-Global-PMI-Kalender (Einkaufsmanagerindizes; die Werte sind lizenziert, nur Termine)
  USA             termine.py (Census, BEA, Fed, FRED-Kalender, ISM-Regel)
  Neuseeland      Stats NZ Kalenderdatei (iCal „release-calendar/calendar-export“)
  Deutschland     Destatis „Wochenvorschau“ (feste Termine der laufenden Woche, freitags 10:00 für die Folgewoche;
                  gesehene Termine werden gemerkt, damit sie bis zum Tag stehen bleiben), ZEW-Terminliste (PDF),
                  sentix „Termine“ (die nächsten zwölf Veröffentlichungen, Konjunkturindex für den Euroraum)
                  ifo-Geschäftsklima (englische ifo-Seite, „Upcoming Release Dates“ des Jahres, 10:30)
  Schweiz         Bundesamt für Statistik, Agenda (Konsumentenpreise, Detailhandel, Industrie und
                  Beschäftigungsbarometer je Quartal); SECO-Publikationskalender (BIP, Konsumentenstimmung,
                  Arbeitslosenquote – letztere ohne Uhrzeit)
  Japan METI      Industrieproduktion (Terminplan-PDF, vorläufige Werte 8:50 Tokio) und Handelsstatistik
                  (nächster vorläufiger Bericht laut Seite)
  USA Z.1         Fed-Finanzierungsrechnung (Börsenwert der Aktien, für den Buffett-Indikator), nächster Termin
  China Leitzins  Volksbank: Loan Prime Rate am 20. jedes Monats um 9:00 Peking, an Feiertagen am nächsten Arbeitstag
                  (Regel der Volksbank, berechnet: Wochenenden berücksichtigt, chinesische Feiertage nicht)

  Schweiz KOF     KOF-Konjunkturbarometer aus der KOF-Medienagenda (JSON, communications.kof.ethz.ch)

Nicht enthalten: procure.ch-PMI (die Seiten nennen keinen nächsten Termin, nur Dritt-Kalender),
OECD, BIS. Für Deutschland gelten die Eurostat-Termine des Euroraums nicht – die Felder nennen das.
"""
from __future__ import annotations

import html
import io
import json
import re
import urllib.request
from datetime import date, datetime, time, timedelta, timezone

from data_sources import CACHE, note_fallback
from termine import MONTHS, _fetch, _text, _to_berlin

# Schluessel -> deutsche Bezeichnung
LABEL = {
    "retail": "Einzelhandelsumsätze", "prod": "Industrieproduktion", "ord": "Auftragseingänge", "trade": "Außenhandel",
    "cpi": "Inflation (Verbraucherpreise)", "gdp": "Wirtschaftswachstum (BIP)", "unr": "Arbeitsmarkt",
    "cons": "Verbrauchervertrauen", "pmi_m": "Einkaufsmanagerindex Industrie (PMI)",
    "pmi_s": "Einkaufsmanagerindex Dienstleistung (PMI)", "pmi_c": "Einkaufsmanagerindex gesamt (PMI)",
    "pmi_f": "Einkaufsmanagerindizes vorab (Flash-PMI)", "nbs": "Wirtschaftsdaten des Monats (Einzelhandel, Produktion u. a.)",
    "hsi": "Haushaltsausgaben (Nachfolger der Einzelhandelsstatistik)", "lpr": "Leitzins (Loan Prime Rate)",
    "zew": "ZEW-Konjunkturerwartungen", "sentix": "sentix-Konjunkturindex (Anlegerstimmung)",
    "z1": "Fed-Finanzierungsrechnung Z.1 (Börsenwert der Aktien)", "ifo": "ifo-Geschäftsklima",
    "kof": "KOF-Konjunkturbarometer",
}
# Wichtigkeit im Reiter Termine (1–3)
IMP = {"cpi": 3, "gdp": 3, "unr": 2, "retail": 2, "hsi": 2, "prod": 2, "ord": 1, "trade": 2, "cons": 1, "pmi_m": 2,
       "pmi_s": 2, "pmi_c": 1, "pmi_f": 2, "nbs": 2, "lpr": 3, "zew": 2, "sentix": 1, "z1": 1, "ifo": 2, "kof": 2}
MON = {m[:3]: i + 1 for i, m in enumerate(MONTHS.split("|"))}


def ev(cc, key, d: date, t: time | None, tz: str, src: str, label: str | None = None) -> dict:
    bd, bt = _to_berlin(d, t, tz)
    lab = label or LABEL[key]
    return dict(cc=cc, key=key, date=bd, time=bt, label=lab, src=src, imp=IMP.get(key, 1),
                title=("Deutschland: " if cc == "DEU" else "") + ("Volksbank China: Leitzins (Loan Prime Rate)" if key == "lpr" else lab),
                note=LPR_NOTE if key == "lpr" else None)


# ---------------------------------------------------------------- Euroraum: Eurostat (iCal)
EUROSTAT = {"Retail trade": "retail", "Industrial production": "prod", "International trade in goods": "trade",
            "Flash estimate inflation euro area": "cpi", "Unemployment": "unr",
            "Preliminary flash estimate GDP - EU and euro area": "gdp"}


def parse_eurostat(ics: str) -> list[dict]:
    out = []
    for block in ics.replace("\r\n ", "").replace("\r\n", "\n").split("BEGIN:VEVENT")[1:]:
        f = dict(re.findall(r"^([A-Z\-]+)(?:;[^:\n]*)?:(.*)$", block, re.M))
        key = EUROSTAT.get(f.get("SUMMARY", "").replace("\\,", ","))
        if key and "Euro indicators" in f.get("X-CATEGORY", "") and re.fullmatch(r"\d{8}", f.get("DTSTART", "")[:8]):
            d = datetime.strptime(f["DTSTART"][:8], "%Y%m%d").replace(tzinfo=timezone.utc).date()
            out.append(ev("EUR", key, d, time(11, 0), "Europe/Luxembourg", "Eurostat"))
    return out


def eurostat() -> list[dict]:
    return parse_eurostat(_fetch("welt_eurostat", "https://ec.europa.eu/eurostat/o/calendars/eventsIcal?theme=0&category=0",
                                 "BEGIN:VCALENDAR"))


# ---------------------------------------------------------------- Grossbritannien: ONS
ONS = [("retail", "retail sales", r"^Retail sales[ ,;]+Great Britain"), ("prod", "index of production", r"^Index of Production"),
       ("trade", "trade", r"^UK trade: \w+ \d{4}$"), ("cpi", "consumer price inflation", r"^Consumer price inflation, UK"),
       ("gdp", "GDP monthly estimate", r"^GDP monthly estimate"), ("unr", "labour market", r"^UK Labour Market: \w+ \d{4}$")]


def parse_ons(page: str, pat: str, key: str) -> list[dict]:
    x = _text(page)
    out = []
    for m in re.finditer(r"(?:Add to calendar|Confirmed|Provisional|Cancelled) ([^|]{5,140}?) Release date: "
                         r"(\d{1,2} \w+ \d{4}) (\d{1,2}):(\d\d)([ap]m) \| (?=Confirmed|Provisional)", x):
        title = re.sub(r"\s+([,;:])", r"\1", m.group(1)).strip()
        if not re.search(pat, title, re.I) or "time series" in title.lower():
            continue
        h = int(m.group(3)) % 12 + (12 if m.group(5) == "pm" else 0)
        d = datetime.strptime(m.group(2), "%d %B %Y").replace(tzinfo=timezone.utc).date()
        out.append(ev("GBP", key, d, time(h, int(m.group(4))), "Europe/London", "ons.gov.uk"))
    return out


def ons() -> list[dict]:
    out = []
    for key, q, pat in ONS:
        url = ("https://www.ons.gov.uk/releasecalendar?keywords=" + q.replace(" ", "%20")
               + "&release-type=type-upcoming&limit=50")
        out += parse_ons(_fetch(f"welt_ons_{key}", url, "Release calendar"), pat, key)
    return out


# ---------------------------------------------------------------- Kanada: Statistics Canada (zwei Wochen)
STATCAN = [("retail", r"^Retail trade,"), ("ord", r"^Monthly Survey of Manufacturing, "), ("cpi", r"^Consumer Price Index,"),
           ("trade", r"^Canadian international merchandise trade,"), ("unr", r"^Labour Force Survey,"),
           ("gdp", r"^Gross domestic product by industry,")]


def parse_statcan(page: str, today: date) -> list[dict]:
    x = _text(page)
    i = x.find("Upcoming releases ")
    x = x[i:] if i >= 0 else x
    out = []
    parts = re.split(rf"\b({MONTHS}) (\d{{1,2}})(?: \(lockup\))? ", x)
    for j in range(1, len(parts) - 2, 3):
        mon, day, body = MON[parts[j][:3]], int(parts[j + 1]), parts[j + 2]
        y = today.year + (1 if mon < today.month - 6 else 0)
        for title in re.findall(r"([A-Z][^()]{3,120}?) \([^)]*\d{3}-\d{3}-\d{4} ?\)", body):
            for key, pat in STATCAN:
                if re.search(pat, title.strip()):
                    out.append(ev("CAD", key, date(y, mon, day), time(8, 30), "America/Toronto", "statcan.gc.ca"))
    return out


def statcan(today: date) -> list[dict]:
    return parse_statcan(_fetch("welt_statcan", "https://www150.statcan.gc.ca/n1/dai-quo/cal2-eng.htm", "Upcoming releases"),
                         today)


# ---------------------------------------------------------------- Australien: ABS (6 Monate)
ABS = [("cpi", r"^(Monthly )?Consumer Price Index"), ("trade", r"^International Trade in Goods\b"),
       ("hsi", r"^Monthly Household Spending Indicator"), ("unr", r"^Labour Force, Australia$"),
       ("gdp", r"^Australian National Accounts: National Income, Expenditure and Product")]


def parse_abs(page: str) -> list[dict]:
    """Je Eintrag <time datetime="...Z"> (UTC) und der Name in <h3 class="... event-name">."""
    out = []
    for m in re.finditer(r'<time datetime="(\d{4}-\d\d-\d\dT\d\d:\d\d):\d\dZ"[^>]*>.*?</time>.*?'
                         r'<h3 class="[^"]*event-name[^"]*">(.*?)</h3>', page, flags=re.S):
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", m.group(2)))).strip()
        for key, pat in ABS:
            if re.search(pat, title):
                u = datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
                out.append(ev("AUD", key, u.date(), u.time(), "UTC", "abs.gov.au"))
                break
    return out


def abs_au(today: date, months: int = 4) -> list[dict]:
    out, m = [], date(today.year, today.month, 1)
    for _ in range(months):
        for theme in ("rcc_economy", "rcc_labour"):
            out += parse_abs(_fetch(f"welt_abs_{m:%Y%m}_{theme}",
                                    f"https://www.abs.gov.au/release-calendar/future-releases/{m:%Y%m}/{theme}", "Release calendar"))
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    return out


# ---------------------------------------------------------------- Japan: Aussenhandel (Zoll)
def parse_jp_customs(page: str) -> list[dict]:
    """Tabelle je Monat: 'Mon.' dann 4 Termine (erste 10 Tage, erste 20 Tage, Monatswert vorlaeufig, Detail).
    Der dritte ist die Monatszahl (8:50 Tokio). Termine ohne Jahr: erstes Jahr ab dem Datenmonat."""
    x = _text(page)
    x = x[x.find("Monthly Data"):] if "Monthly Data" in x else x
    x = x.split("Trade Statistics (Revised")[0]
    out, ydata = [], None
    tok = re.findall(r"(?<![\w.])(\d{4})(?![\d,])|\b([A-Z][a-z]{2})\.?(?:(\d{1,2})(?:,(\d{4}))?)?(?=[\s(]|$)", x)
    i = 0
    while i < len(tok):
        yr, mon, day, dy = tok[i]
        if yr:
            ydata = int(yr)
        elif mon in MON and not day and ydata:
            dates = []
            j = i + 1
            while j < len(tok) and len(dates) < 4 and tok[j][2]:
                m2, d2, y2 = MON[tok[j][1]], int(tok[j][2]), tok[j][3]
                y = int(y2) if y2 else ydata + (1 if m2 < MON[mon] else 0)
                dates.append(date(y, m2, d2))
                j += 1
            if len(dates) == 4:
                out.append(ev("JPY", "trade", dates[2], time(8, 50), "Asia/Tokyo", "customs.go.jp"))
            if MON[mon] == 12:
                ydata += 1
            i = j
            continue
        i += 1
    return out


def jp_customs() -> list[dict]:
    return parse_jp_customs(_fetch("welt_jp_customs", "https://www.customs.go.jp/toukei/calendar/calend_e.htm",
                                   "Calendar of Release Dates"))


# ---------------------------------------------------------------- China: NBS
def parse_nbs(page: str, year: int) -> list[dict]:
    """Zeile 'National Economic Performance': je Monat 'TT/Wochentag' (oder '……' = kein Termin), 10:00 Peking."""
    out = []
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", page, flags=re.S | re.I):
        cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", r, flags=re.S | re.I)]
        if len(cells) == 14 and cells[1].startswith("National Economic Performance"):
            for mon, c in enumerate(cells[2:], start=1):
                m = re.match(r"(\d{1,2})/", c)
                if m:
                    out.append(ev("CNY", "nbs", date(year, mon, int(m.group(1))), time(10, 0), "Asia/Shanghai", "stats.gov.cn"))
    return out


def nbs(today: date) -> list[dict]:
    idx = _fetch("welt_nbs", "https://www.stats.gov.cn/english/PressRelease/ReleaseCalendar/", "Release Calendar")
    out = []
    for y in (today.year, today.year + 1):
        m = re.search(rf'href="\./([^"]+)"[^>]*>[^<]*Regular Press Release Calendar of NBS in {y}', idx)
        if m:
            page = _fetch(f"welt_nbs_{y}", "https://www.stats.gov.cn/english/PressRelease/ReleaseCalendar/" + m.group(1),
                          "Regular Press Release Calendar")
            out += parse_nbs(page, y)
    return out


# ---------------------------------------------------------------- Neuseeland: Stats NZ (iCal)
STATSNZ = [("cpi", r"^Consumers price index:"), ("unr", r"^Labour market statistics:"), ("gdp", r"^Gross domestic product:"),
           ("retail", r"^Retail trade survey:"), ("trade", r"^Overseas merchandise trade:")]


def parse_statsnz(ics: str) -> list[dict]:
    out = []
    for block in ics.replace("\r\n ", "").replace("\r\n", "\n").split("BEGIN:VEVENT")[1:]:
        f = dict(re.findall(r"^([A-Z\-]+)(?:;[^:\n]*)?:(.*)$", block, re.M))
        title, dt = f.get("SUMMARY", "").replace("\\,", ","), f.get("DTSTART", "")
        m = re.fullmatch(r"(\d{8})T(\d\d)(\d\d)\d\d", dt.strip())
        if not m:
            continue
        for key, pat in STATSNZ:
            if re.search(pat, title):
                d = datetime.strptime(m.group(1), "%Y%m%d").replace(tzinfo=timezone.utc).date()
                out.append(ev("NZD", key, d, time(int(m.group(2)), int(m.group(3))), "Pacific/Auckland", "stats.govt.nz"))
                break
    return out


def statsnz() -> list[dict]:
    return parse_statsnz(_fetch("welt_statsnz", "https://www.stats.govt.nz/release-calendar/calendar-export/", "BEGIN:VCALENDAR"))


# ---------------------------------------------------------------- Deutschland: Destatis Wochenvorschau
DESTATIS = [("cpi", r"^(Verbraucherpreis|Inflationsrate)"), ("prod", r"^Produktion im (Produzierenden|Verarbeitenden) Gewerbe"),
            ("ord", r"^Auftragseingang"), ("retail", r"^(Umsatz im )?Einzelhandel"), ("trade", r"^Außenhandel(?! \(Detail)"),
            ("gdp", r"^Bruttoinlandsprodukt"), ("unr", r"^Erwerbstätig|^Erwerbslos")]
DE_MON = {m: i + 1 for i, m in enumerate("Januar Februar März April Mai Juni Juli August September Oktober November "
                                         "Dezember".split())}


def parse_destatis(page: str) -> list[dict]:
    """Tabelle „l-press-weekly-preview“: je Zeile Nummer, EVAS, Titel (ggf. mit „HH:MM Uhr“), Zeitraum, Datum.
    Ohne Uhrzeit gilt laut Seite 8:00 Uhr."""
    t = page.split("l-press-weekly-preview", 1)[-1].split("</table>", 1)[0]
    out = []
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S | re.I):
        cells = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c))).strip()
                 for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", r, flags=re.S | re.I)]
        if len(cells) < 4:
            continue
        m = re.fullmatch(r"(\d{1,2})\. (\w+) (\d{4})", cells[-1])
        if not m or m.group(2) not in DE_MON:
            continue
        title = cells[-3]
        tm = re.search(r"(\d{1,2}):(\d\d) Uhr", title)
        title = re.sub(r"\s*\d{1,2}:\d\d Uhr", "", title).strip()
        for key, pat in DESTATIS:
            if re.search(pat, title):
                d = date(int(m.group(3)), DE_MON[m.group(2)], int(m.group(1)))
                t0 = time(int(tm.group(1)), int(tm.group(2))) if tm else time(8, 0)
                out.append(ev("DEU", key, d, t0, "Europe/Berlin", "destatis.de"))
                break
    return out


def destatis(today: date) -> list[dict]:
    """Die Seite zeigt nur eine Woche; gesehene Termine werden gemerkt (bis zum Tag), damit nichts verschwindet."""
    got = parse_destatis(_fetch("welt_destatis", "https://www.destatis.de/DE/Presse/Wochenvorschau/_inhalt.html",
                                "l-press-weekly-preview"))
    path = CACHE / "termine_welt_destatis_gesehen.json"
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        old = []
    keep = {(e["key"], e["date"]): e for e in old if e["date"] >= today.isoformat()}
    for e in got:
        for k in [k for k in keep if k[0] == e["key"] and abs((date.fromisoformat(k[1]) - date.fromisoformat(e["date"])).days) < 20]:
            del keep[k]                                   # gleiche Veröffentlichung verschoben: neuer Stand gilt
        keep[(e["key"], e["date"])] = e
    out = sorted(keep.values(), key=lambda e: e["date"])
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


# ---------------------------------------------------------------- Deutschland: ZEW (PDF-Terminliste)
def _fetch_bytes(name: str, url: str, magic: bytes) -> bytes:
    path = CACHE / f"termine_{name}.bin"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"})
        raw = urllib.request.urlopen(req, timeout=60).read()
        if not raw.startswith(magic):
            raise ValueError(f"{name}: unerwartete Datei")
        path.write_bytes(raw)
        return raw
    except Exception as e:
        if path.exists() and (datetime.now(timezone.utc).timestamp() - path.stat().st_mtime) < 40 * 86400:
            note_fallback(path, e)
            return path.read_bytes()
        raise


def parse_zew(text: str) -> list[dict]:
    """„… Released on the Following Dates (HH:MM a.m. Frankfurt Time)“ und darunter „TT Monat JJJJ“."""
    m = re.search(r"\((\d{1,2}):(\d\d) ?([ap])\.?m\.? Frankfurt", text)
    if not m:
        return []
    t0 = time(int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0), int(m.group(2)))
    return [ev("DEU", "zew", datetime.strptime(f"{d} {mo} {y}", "%d %B %Y").replace(tzinfo=timezone.utc).date(), t0,
               "Europe/Berlin", "zew.de")
            for d, mo, y in re.findall(rf"\b(\d{{1,2}}) ({MONTHS}) (\d{{4}})\b", text[m.end():])]


def zew() -> list[dict]:
    from pypdf import PdfReader
    page = _fetch("welt_zew", "https://www.zew.de/en/publications/zew-expertises-research-reports/research-reports/"
                  "business-cycle/zew-financial-market-survey", "Financial Market Survey")
    links = re.findall(r'href="(https://www\.zew\.de/fileadmin/[^"]*Termine[^"]*EN\.pdf)"', page)
    if not links:
        raise ValueError("ZEW: Link zur Terminliste nicht gefunden")
    pdf = _fetch_bytes("welt_zew_pdf", links[0], b"%PDF")
    return parse_zew("\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages))


# ---------------------------------------------------------------- Euroraum: sentix-Konjunkturindex
def parse_sentix(page: str) -> list[dict]:
    x = _text(page)
    return [ev("EUR", "sentix", date(int(y), DE_MON[mo], int(d)), time(int(h), int(mi)), "Europe/Berlin", "sentix.de")
            for d, mo, y, h, mi in re.findall(r"\w+, (\d{1,2})\. (\w+) (\d{4}) sentix Konjunkturindex um (\d{1,2}):(\d\d) Uhr", x)
            if mo in DE_MON]


def sentix() -> list[dict]:
    return parse_sentix(_fetch("welt_sentix", "https://www.sentix.de/termine", "sentix Konjunkturindex"))


# ---------------------------------------------------------------- Schweiz: BFS-Agenda
BFS = [("cpi", r"^Landesindex der Konsumentenpreise", None),
       ("retail", r"^Detailhandelsumsätze", None),
       ("prod", r"^Produktions-, Auftrags- und Umsatzstatistik des sekundären Sektors",
        "Produktion und Aufträge der Industrie (Quartal)"),
       ("unr", r"^Beschäftigungsbarometer", "Beschäftigungsbarometer (Arbeitsmarkt, Quartal)")]


def parse_bfs(page: str) -> list[dict]:
    """Agenda des Bundesamts für Statistik: je Eintrag <time datetime="…Z"> und der Titel."""
    out = []
    for dt, title in re.findall(r'datetime="(\d{4}-\d\d-\d\dT\d\d:\d\d):\d\dZ"[^>]*>[^<]*</time>\s*'
                                r'<span[^>]*bfs-dam-feed-packages__title[^>]*>([^<]*)</span>', page):
        title = html.unescape(title).strip()
        for key, pat, lab in BFS:
            if re.search(pat, title):
                x = datetime.strptime(dt, "%Y-%m-%dT%H:%M").replace(tzinfo=timezone.utc)
                out.append(ev("CHF", key, x.date(), x.time(), "UTC", "statistik.admin.ch (BFS)", lab))
                break
    return out


def bfs() -> list[dict]:
    # page=8 liefert die nächsten rund 96 Einträge (etwa ein halbes Jahr)
    return parse_bfs(_fetch("welt_bfs", "https://statistik.admin.ch/de/aktuell/agenda?page=8", "bfs-dam-feed-packages"))


# ---------------------------------------------------------------- USA: Fed-Finanzierungsrechnung Z.1
def parse_z1(page: str) -> list[dict]:
    """„The next Z.1 release will be March 11, 2027 at 12:00 noon.“ (Uhrzeit Washington)"""
    m = re.search(rf"next Z\.1 release will be ({MONTHS}) (\d{{1,2}}), (\d{{4}}) at (\d{{1,2}}):(\d\d)\s*(noon|a\.m\.|p\.m\.)?",
                  _text(page))
    if not m:
        return []
    h = int(m.group(4)) % 12 + (12 if m.group(6) in ("noon", "p.m.") else 0)
    d = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y").replace(tzinfo=timezone.utc).date()
    return [ev("USD", "z1", d, time(h, int(m.group(5))), "America/New_York", "federalreserve.gov")]


def z1() -> list[dict]:
    return parse_z1(_fetch("welt_z1", "https://www.federalreserve.gov/releases/z1/", "Financial Accounts"))


# ---------------------------------------------------------------- Deutschland: ifo-Geschäftsklima
def parse_ifo(page: str) -> list[dict]:
    """Englische ifo-Seite, Abschnitt „Upcoming Release Dates“: „25 January 2027 10:30 CET/CEST“."""
    x = _text(page)
    x = x[x.find("Upcoming Release Dates"):] if "Upcoming Release Dates" in x else ""
    return [ev("DEU", "ifo", date(int(y), MON[mo[:3]], int(d)), time(int(h), int(mi)), "Europe/Berlin", "ifo.de")
            for d, mo, y, h, mi in re.findall(rf"\b(\d{{1,2}}) ({MONTHS}) (\d{{4}}) (\d{{1,2}}):(\d\d) CET", x[:3000])]


def ifo() -> list[dict]:
    return parse_ifo(_fetch("welt_ifo", "https://www.ifo.de/en/survey/ifo-business-climate-index-germany",
                            "Upcoming Release Dates"))


# ---------------------------------------------------------------- Schweiz: SECO (BIP, Konsumentenstimmung, Arbeitsmarkt)
def parse_seco_kalender(page: str, key: str) -> list[dict]:
    """Abschnitt „Publikationskalender“: „Montag, 1. März 2027, 9:00 Uhr“ (provisorische Termine)."""
    x = _text(page)
    i = x.find("Publikationskalender Provisorische Termine")
    if i < 0:
        return []
    x = x[i:i + 2000].split("Vorabzugänge", 1)[0]
    return [ev("CHF", key, date(int(y), DE_MON[mo], int(d)), time(int(h), int(mi)), "Europe/Zurich", "seco.admin.ch")
            for d, mo, y, h, mi in re.findall(r"\w+, (\d{1,2})\. (\w+) (\d{4}), (\d{1,2}):(\d\d) Uhr", x) if mo in DE_MON]


def parse_seco_arbeitsmarkt(page: str) -> list[dict]:
    """„Provisorischer Kalender JJJJ“ mit Datumsliste (ohne Uhrzeit) der Arbeitsmarktstatistik."""
    out = []
    for m in re.finditer(r"Provisorischer Kalender \d{4}</strong>", page):
        seg = page[m.end():m.end() + 4000].split("</ul>", 1)[0]
        out += [ev("CHF", "unr", date(int(y), int(mo), int(d)), None, "Europe/Zurich", "seco.admin.ch",
                   "Arbeitslosenquote (SECO)")
                for d, mo, y in re.findall(r"<span>(\d\d)\.(\d\d)\.(\d{4})</span>", seg)]
    return out


def seco() -> list[dict]:
    base = "https://www.seco.admin.ch/de/"
    return (parse_seco_kalender(_fetch("welt_seco_bip", base + "bruttoinlandprodukt", "Publikationskalender"), "gdp")
            + parse_seco_kalender(_fetch("welt_seco_ks", base + "konsumentenstimmung", "Publikationskalender"), "cons")
            + parse_seco_arbeitsmarkt(_fetch("welt_seco_alq", base + "arbeitsmarktstatistik-berichte-rechtsgrundlagen",
                                             "Provisorischer Kalender")))


# ---------------------------------------------------------------- Schweiz: KOF-Medienagenda
def parse_kof(raw: str) -> list[dict]:
    """JSON der KOF-Medienagenda (dieselbe Quelle, die kof.ethz.ch/…/medienagenda.html anzeigt), Zeit in UTC."""
    out = []
    for e in json.loads(raw):
        if (e.get("topic") or {}).get("expressiveID") != "kofbaro":
            continue
        x = datetime.fromisoformat(e["dateTime"]).astimezone(timezone.utc)
        out.append(ev("CHF", "kof", x.date(), x.time().replace(second=0, microsecond=0), "UTC", "kof.ethz.ch (Medienagenda)"))
    return out


def kof() -> list[dict]:
    return parse_kof(_fetch("welt_kof", "https://communications.kof.ethz.ch/api/rest/media-agenda-date?scope=website",
                            "kofbaro"))


# ---------------------------------------------------------------- Japan: METI (Industrieproduktion, Handel)
def parse_meti_iip(text: str) -> list[dict]:
    """Terminplan-PDF: „November Preliminary Report Date of release： 8: 50 December 28, 2026“ (vorläufige Werte)."""
    x = re.sub(r"\s+", " ", text)
    return [ev("JPY", "prod", datetime.strptime(f"{mo} {d} {y}", "%B %d %Y").replace(tzinfo=timezone.utc).date(),
               time(int(h), int(mi)), "Asia/Tokyo", "meti.go.jp", "Industrieproduktion (vorläufig)")
            for h, mi, mo, d, y in re.findall(rf"Preliminary Report Date of release\s*[：:]\s*(\d{{1,2}}): ?(\d\d)\s+({MONTHS}) "
                                               rf"(\d{{1,2}}), (\d{{4}})", x)]


def parse_meti_handel(page: str) -> list[dict]:
    """„The Preliminary Report for November will be published on December 28, 2026 at 8:50 a.m.“"""
    m = re.search(rf"Preliminary Report for \w+ will be published on ({MONTHS}) (\d{{1,2}}), (\d{{4}}) at (\d{{1,2}}):(\d\d) "
                  r"?([ap])\.m\.", _text(page))
    if not m:
        return []
    d = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%B %d %Y").replace(tzinfo=timezone.utc).date()
    t0 = time(int(m.group(4)) % 12 + (12 if m.group(6) == "p" else 0), int(m.group(5)))
    return [ev("JPY", "retail", d, t0, "Asia/Tokyo", "meti.go.jp", "Einzelhandelsumsätze (Handelsstatistik, vorläufig)")]


def meti() -> list[dict]:
    from pypdf import PdfReader
    pdf = _fetch_bytes("welt_meti_iip", "https://www.meti.go.jp/english/statistics/tyo/iip/yotei/xml/e-statE_iip_e.pdf",
                       b"%PDF")
    return (parse_meti_iip("\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages))
            + parse_meti_handel(_fetch("welt_meti_handel", "https://www.meti.go.jp/english/statistics/tyo/syoudou/index.html",
                                       "Preliminary Report")))


# ---------------------------------------------------------------- Alle: S&P Global PMI
PMI_CC = [("Eurozone", "EUR"), ("Germany", "DEU"), ("UK", "GBP"), ("Japan", "JPY"), ("Australia", "AUD"),
          ("Canada", "CAD"), ("China", "CNY"), ("US", "USD")]


def parse_pmi(page: str) -> list[dict]:
    x = _text(page)
    out, y, d = [], None, None
    for m in re.finditer(rf"(?:(\d{{4}}) )?({MONTHS}) (\d{{1,2}}) (?=\d\d:\d\d UTC)|(\d\d):(\d\d) UTC (.+?)(?= \d\d:\d\d UTC| (?:\d{{4}} )?(?:{MONTHS}) \d{{1,2}} \d\d:\d\d UTC|$)", x):
        if m.group(2):
            y = int(m.group(1)) if m.group(1) else y
            d = date(y, MON[m.group(2)[:3]], int(m.group(3))) if y else None
            continue
        name = m.group(6).strip()
        if d is None or "Sector" in name or "Construction" in name or "PMI" not in name:
            continue
        cc = next((c for w, c in PMI_CC if re.search(rf"\b{w}\b", name)), None)
        if not cc or (cc == "USD" and "Flash" not in name):        # USA: ISM-Termine stehen schon im Kalender
            continue
        key = "pmi_f" if "Flash" in name else "pmi_m" if "Manufacturing" in name else "pmi_s" if "Services" in name else "pmi_c"
        out.append(ev(cc, key, d, time(int(m.group(4)), int(m.group(5))), "UTC", "S&P Global (pmi.spglobal.com)"))
    return out


def pmi() -> list[dict]:
    return parse_pmi(_fetch("welt_pmi", "https://www.pmi.spglobal.com/Public/Release/ReleaseDates", "PMI"))


# ---------------------------------------------------------------- China: Loan Prime Rate (Regel)
def lpr_dates(start: date, end: date) -> list[date]:
    out, m = [], date(start.year, start.month, 1)
    while m <= end:
        d = date(m.year, m.month, 20)
        while d.weekday() >= 5:
            d += timedelta(days=1)
        if start <= d <= end:
            out.append(d)
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    return out


LPR_NOTE = ("Datum nach der Regel der Volksbank berechnet (20. des Monats, am Wochenende der folgende Montag); "
            "chinesische Feiertage sind nicht berücksichtigt und können den Termin verschieben")


# ---------------------------------------------------------------- Zusammenfassen
def collect(today: date, us: list[dict] | None = None) -> tuple[list[dict], list[str]]:
    """Alle Termine ab heute (sortiert) und Warnungen je ausgefallener Quelle."""
    events, warnings = list(us or []), []
    for name, fn in (("Eurostat", eurostat), ("ONS", ons), ("Statistics Canada", lambda: statcan(today)),
                     ("ABS", lambda: abs_au(today)), ("Zoll Japan", jp_customs), ("NBS China", lambda: nbs(today)),
                     ("S&P Global PMI", pmi), ("Stats NZ", statsnz), ("Destatis", lambda: destatis(today)),
                     ("ZEW", zew), ("sentix", sentix), ("BFS Schweiz", bfs), ("Fed Z.1", z1),
                     ("ifo", ifo), ("SECO Schweiz", seco), ("KOF", kof), ("METI Japan", meti)):
        try:
            got = fn()
            if not got and name != "Destatis":   # Destatis: Woche ohne passende Termine ist normal (Tabelle geprüft)
                raise ValueError("keine Termine erkannt (Seitenaufbau geändert?)")
            events += got
        except Exception as e:
            warnings.append(f"{name}: Kalender nicht lesbar ({type(e).__name__}) – diese Termine fehlen heute.")
    for d in lpr_dates(today, today + timedelta(days=400)):
        events.append(ev("CNY", "lpr", d, time(9, 0), "Asia/Shanghai", "Regel der Volksbank (pbc.gov.cn)"))
    seen, out = set(), []
    for e in sorted(events, key=lambda e: (e["date"], e["time"] or "99:99", e["cc"], e["key"])):
        k = (e["cc"], e["key"], e["date"])
        if e["date"] >= today.isoformat() and k not in seen:
            seen.add(k)
            out.append(e)
    return out, warnings


# US-Termine aus termine.build (Schluessel dort -> hier)
US_KEYS = {"retail": "retail", "umich": "cons", "ism_m": "pmi_m", "ism_s": "pmi_s", "ip": "prod", "durable": "ord",
           "trade": "trade", "cpi": "cpi", "gdp": "gdp", "nfp": "unr"}
