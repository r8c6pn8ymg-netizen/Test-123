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
  China Leitzins  Volksbank: Loan Prime Rate am 20. jedes Monats um 9:00 Peking, an Feiertagen am nächsten Arbeitstag
                  (Regel der Volksbank, berechnet: Wochenenden berücksichtigt, chinesische Feiertage nicht)

Nicht automatisch lesbar (Seiten laden die Termine nur per JavaScript oder sperren Abrufe): Destatis, Stats NZ,
Bundesamt für Statistik (Schweiz), METI (Japan, Einzelhandel/Produktion), OECD, BIS. Für Deutschland gelten die
Eurostat-Termine des Euroraums nicht – die Felder nennen das.
"""
from __future__ import annotations

import html
import re
from datetime import date, datetime, time, timedelta, timezone

from termine import MONTHS, _fetch, _text, _to_berlin

# Schluessel -> deutsche Bezeichnung
LABEL = {
    "retail": "Einzelhandelsumsätze", "prod": "Industrieproduktion", "ord": "Auftragseingänge", "trade": "Außenhandel",
    "cpi": "Inflation (Verbraucherpreise)", "gdp": "Wirtschaftswachstum (BIP)", "unr": "Arbeitsmarkt",
    "cons": "Verbrauchervertrauen", "pmi_m": "Einkaufsmanagerindex Industrie (PMI)",
    "pmi_s": "Einkaufsmanagerindex Dienstleistung (PMI)", "pmi_c": "Einkaufsmanagerindex gesamt (PMI)",
    "pmi_f": "Einkaufsmanagerindizes vorab (Flash-PMI)", "nbs": "Wirtschaftsdaten des Monats (Einzelhandel, Produktion u. a.)",
    "hsi": "Haushaltsausgaben (Nachfolger der Einzelhandelsstatistik)", "lpr": "Leitzins (Loan Prime Rate)",
}
# Wichtigkeit im Reiter Termine (1–3)
IMP = {"cpi": 3, "gdp": 3, "unr": 2, "retail": 2, "hsi": 2, "prod": 2, "ord": 1, "trade": 2, "cons": 1, "pmi_m": 2,
       "pmi_s": 2, "pmi_c": 1, "pmi_f": 2, "nbs": 2, "lpr": 3}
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
                     ("S&P Global PMI", pmi)):
        try:
            got = fn()
            if not got:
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
