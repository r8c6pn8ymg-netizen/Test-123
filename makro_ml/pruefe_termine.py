"""Unabhaengige Gegenpruefung der Termine (Aufruf nach pipeline.py: ``python3 pruefe_termine.py``).

Laedt die offiziellen Seiten selbst, wertet sie mit eigenen Mustern aus (nicht mit den Parsern
aus termine.py) und vergleicht:
- jeden Notenbank-Termin in termine.CENTRAL_BANKS mit der Seite der Notenbank,
- jeden US-Termin in output/termine.json mit Census, BEA bzw. Fed (G.17), inklusive Uhrzeit,
- ob ein offizieller Termin im Fenster im Cockpit fehlt.
Exit-Code 0 = alles stimmt, 1 = Abweichung (Details in der Ausgabe).
Ist eine einzelne Seite nicht erreichbar (z. B. HTTP 403), wird nur dieser Teil uebersprungen und als
"NICHT ERREICHBAR" gemeldet; die uebrigen Seiten werden trotzdem geprueft. Das allein ist keine Abweichung.
Bank of Canada: Sperrt die Seite (HTTP 403), wird ersatzweise der offizielle RSS-Feed "Upcoming Events"
der Bank (bankofcanada.ca, RSS-CB mit cb:occurrenceDate, seitenweise) gelesen und nur bis zum letzten
dort eingetragenen Termin verglichen.
"""
import html
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import termine  # nur fuer die Listen, die geprueft werden

TODAY = datetime.now(ZoneInfo("Europe/Berlin")).date()  # wie termine.py
Y0, Y1 = TODAY.year, TODAY.year + 1
URLS = {"ecb": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html",
        "boe": "https://www.bankofengland.co.uk/monetary-policy/upcoming-mpc-dates",
        "boj": "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm",
        "snb": "https://www.snb.ch/en/services-events/digital-services/event-schedule",
        "boc": "https://www.bankofcanada.ca/core-functions/monetary-policy/key-interest-rate/",
        "rba": "https://www.rba.gov.au/schedules-events/board-meeting-schedules.html",
        "fomc": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
        "bea": "https://www.bea.gov/news/schedule/full",
        "g17": "https://www.federalreserve.gov/releases/g17/release_dates.htm"}
for y in (Y0 - 1, Y0, Y1):  # Vorjahr: die Terminwoche kann um den Jahreswechsel noch im Vorjahr beginnen
    URLS[f"census{y}"] = f"https://www.census.gov/economic-indicators/calendar-listview-{y}.html"
M = {m: i + 1 for i, m in enumerate("January February March April May June July August September "
                                    "October November December".split())}
MN = "|".join(M)
CB_PAGE = {"EUR": "ecb", "GBP": "boe", "JPY": "boj", "CHF": "snb", "CAD": "boc", "AUD": "rba", "USD": "fomc"}
UNREACHABLE: dict[str, str] = {}  # Seite -> Fehler (Abruf gescheitert, Teil nicht geprueft)
ERSATZ: dict[str, tuple[str, date]] = {}  # Seite -> (Hinweis, letzter Termin der Ersatzquelle)
BOC_FEED = "https://www.bankofcanada.ca/content_type/upcoming-events/feed/"
UA = {"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"}
BOJ_M = {"Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "June": 6, "July": 7, "Aug": 8,
         "Sept": 9, "Oct": 10, "Nov": 11, "Dec": 12}


def page(name: str) -> str:
    req = urllib.request.Request(URLS[name], headers=UA)
    raw = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "ignore")
    raw = re.sub(r"<(script|style).*?</\1>", "", raw, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)).replace("\xa0", " "))


def fetch(name: str) -> str:
    """Wie page(), aber ein Netzfehler (HTTP-Fehler, Zeitueberschreitung, Verbindung) wird nur notiert und
    ein leerer Text geliefert; die zugehoerige Pruefung wird in main() uebersprungen."""
    try:
        return page(name)
    except OSError as e:  # urllib.error.URLError/HTTPError, TimeoutError, ConnectionError sind OSError
        UNREACHABLE[name] = f"{type(e).__name__}: {str(e)[:80]}"
        return ""


def feed_page(n: int) -> str:
    """Seite n des BoC-Feeds; leerer Text, wenn die Seite nicht mehr existiert (HTTP 404 = Ende der Liste)."""
    url = BOC_FEED + (f"?paged={n}" if n > 1 else "")
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        if e.code == 404 and n > 1:
            return ""
        raise


def boc_feed(pages: int = 12) -> tuple[set, date | None]:
    """Zinstermine aus dem offiziellen Feed "Upcoming Events" der Bank of Canada.
    Liefert (Termine, letzter Termin irgendeiner Art im Feed = Reichweite der Quelle)."""
    dates, last = set(), None
    for n in range(1, pages + 1):
        items = re.findall(r"<item\b.*?</item>", feed_page(n), re.S)
        if not items:
            break
        for it in items:
            t = re.search(r"<title>(.*?)</title>", it, re.S)
            d = re.search(r"<cb:occurrenceDate>(\d{4}-\d\d-\d\d)</cb:occurrenceDate>", it)
            if not (t and d):
                continue
            d = date.fromisoformat(d.group(1))
            last = max(last or d, d)
            if html.unescape(t.group(1)).strip().startswith("Interest Rate Announcement"):
                dates.add(d)
    return dates, last


def between(x: str, a: str, b: str) -> str:
    i = x.find(a)
    if i < 0:
        return ""
    j = x.find(b, i + len(a)) if b else -1
    return x[i:j] if j > 0 else x[i:i + 4000]


def official_cb() -> dict:
    off = {}
    x = fetch("ecb")
    off["EUR"] = {datetime.strptime(d, "%d/%m/%Y").replace(tzinfo=timezone.utc).date() for d in
                  re.findall(r"(\d\d/\d\d/\d{4}) Governing Council of the ECB: monetary policy meeting[^()]*\(Day 2\)", x)
                  # auswärtige Sitzung („hosted by …“, z. B. 28.10.2027 in Bulgarien) hat keinen Tag 2, nur die Pressekonferenz
                  + re.findall(r"(\d\d/\d\d/\d{4}) Governing Council of the ECB: monetary policy meeting hosted by [^/]*?"
                               r"followed by press conference", x)}
    x = fetch("boe")
    off["GBP"] = set()
    for y in (Y0, Y1):   # Abschnitt eines Jahres endet beim nächsten Jahr (bestätigt oder vorläufig) bzw. bei den Berichten
        seg = between(x, f"{y} confirmed dates", "")
        cut = [i for i in (seg.find(f"{y + 1} confirmed dates"), seg.find(f"{y + 1} provisional dates"),
                           seg.find("Monetary Policy Committee Reports")) if i > 0]
        seg = seg[:min(cut)] if cut else seg
        off["GBP"] |= {date(y, M[m], int(d)) for d, m in re.findall(r"Thursday (\d{1,2}) (\w+)", seg) if m in M}
    x = fetch("boj")
    off["JPY"] = set()
    for y in (Y0, Y1):  # Sitzung "Mon. d1 (Tag), d2 (Tag)" -> Entscheid am 2. Tag
        seg = between(x, f"{y} Table", "Note:")
        off["JPY"] |= {date(y, BOJ_M[m], int(d2)) for m, d1, d2 in
                       re.findall(r"(Jan|Feb|Mar|Apr|May|June|July|Aug|Sept|Oct|Nov|Dec)\.? (\d{1,2}) \(\w+\.\), (\d{1,2}) \(", seg)}
    x = fetch("snb")
    off["CHF"] = {datetime.strptime(d, "%d.%m.%Y").replace(tzinfo=timezone.utc).date() for d in
                  re.findall(r"(\d\d\.\d\d\.\d{4}) \d\d:\d\d Monetary policy assessment of [^(]*\(press release\)", x)}
    x = fetch("boc")
    off["CAD"] = set()
    for y, end in ((Y0, f"Schedule for {Y1}"), (Y1, "See Blackout")):
        off["CAD"] |= {date(y, M[m], int(d)) for m, d in
                       re.findall(r"(\w+) (\d{1,2}) Interest rate announcement", between(x, f"Schedule for {y}", end)) if m in M}
    if "boc" in UNREACHABLE:  # Hauptseite gesperrt -> offizieller Feed derselben Bank
        try:
            d, last = boc_feed()
        except OSError as e:
            UNREACHABLE["boc"] += f"; Feed: {type(e).__name__}: {str(e)[:60]}"
        else:
            if d and last:
                ERSATZ["boc"] = (f"Seite gesperrt ({UNREACHABLE.pop('boc')}), geprüft über den offiziellen "
                                 f"RSS-Feed der Bank bis {last}", last)
                off["CAD"] = d
    # RBA schreibt die Ueberschrift mal "schedules", mal "schedule" (Nov. 2026 geaendert) -> beide akzeptieren
    x = fetch("rba").replace("Board meeting schedules", "Board meeting schedule")
    off["AUD"] = set()
    for y in (Y0, Y1):
        end = f"Board meeting schedule {y + 1}" if f"Board meeting schedule {y + 1}" in x else "Related Information"
        seg = between(x, f"Board meeting schedule {y}", end)
        off["AUD"] |= {date(y, M[m2], int(d2)) for d1, m1, d2, m2 in
                       re.findall(r"(\d{1,2})(?: (\w+))?–(\d{1,2}) (\w+)", seg) if m2 in M}
    x = fetch("fomc")
    off["USD"] = set()
    for y, end in ((Y0, f"{Y0 - 1} FOMC Meetings"), (Y1, f"{Y0} FOMC Meetings")):
        seg = between(x, f"{y} FOMC Meetings", end).split("Note:")[0]  # Hinweis auf Termine im Folgejahr ignorieren
        for m1, m2, _d1, d2 in re.findall(rf"({MN})(?:/({MN}))? (\d{{1,2}})-(\d{{1,2}})", seg):
            off["USD"].add(date(y, M[m2 or m1], int(d2)))
    return off


def main() -> bool:
    ok = True
    off = official_cb()
    print(f"=== Notenbanken: Cockpit-Liste gegen offizielle Seite (ab {TODAY}) ===")
    for ccy, bank, _t, _tz, _src, dates in termine.CENTRAL_BANKS:
        mine = [date.fromisoformat(d) for d in dates if d >= TODAY.isoformat()]
        if ccy == "NZD":
            print(f"{bank:16s} nicht prüfbar (Seite sperrt Abruf) – Liste: {dates}")
            continue
        if CB_PAGE.get(ccy) in UNREACHABLE:
            print(f"{bank:16s} NICHT ERREICHBAR ({UNREACHABLE[CB_PAGE[ccy]]}) – heute nicht geprüft")
            continue
        note = ""
        if CB_PAGE.get(ccy) in ERSATZ:  # Ersatzquelle reicht nur bis zu ihrem letzten Eintrag
            note, last = ERSATZ[CB_PAGE[ccy]]
            mine = [d for d in mine if d <= last]
            note = f" ({note})"
            if not mine:
                print(f"{bank:16s} nicht geprüft – Ersatzquelle reicht nicht bis zum nächsten Termin{note}")
                continue
        o = sorted(d for d in off[ccy] if TODAY <= d <= max(mine or [TODAY]))
        good = bool(mine) and o == mine
        ok &= good
        print(f"{bank:16s} {'OK' if good else 'ABWEICHUNG'}  offiziell {len(o)} / Cockpit {len(mine)}{note}"
              + ("" if good else f"\n   offiziell: {[str(d) for d in o]}\n   Cockpit:   {[str(d) for d in mine]}"))

    ev = json.load(open(HERE / "output" / "termine.json"))
    ws, we = ev["week_start"], ev["week_end"]
    cen = []
    for y in (Y0 - 1, Y0, Y1):
        try:
            x = page(f"census{y}")
        except Exception:
            continue  # Liste fuers naechste Jahr evtl. noch nicht veroeffentlicht
        for m in re.finditer(r"A(\d{8})(\d{4}) A\d{5,6}", x):
            name = re.split(r"A\d{12} A\d{5,6}", x[max(0, m.start() - 250):m.start()])[-1]
            cen.append((datetime.strptime(m.group(1), "%Y%m%d").replace(tzinfo=timezone.utc).date(), f"{m.group(2)[:2]}:{m.group(2)[2:]}", name))

    def near(mo, d):
        c = [date(y, M[mo], int(d)) for y in (Y0 - 1, Y0, Y1)]
        return min(c, key=lambda z: abs((z - TODAY).days))
    xbea = fetch("bea")
    bea = [(near(mo, d), datetime.strptime(tm, "%I:%M %p").replace(tzinfo=timezone.utc).strftime("%H:%M"), nm) for mo, d, tm, nm in
           re.findall(rf"({MN}) (\d{{1,2}}) (\d{{1,2}}:\d\d [AP]M) [A-Z] ?(?:ews|rticle|ata)\s+(.+?)(?= View| (?:{MN}) \d| Quick)",
                      xbea)]
    g17 = [datetime.strptime(s, "%d-%B-%Y").replace(tzinfo=timezone.utc).date() for s in re.findall(r"\d{1,2}-[A-Z][a-z]+-\d{4}", fetch("g17"))]
    NY, BER = ZoneInfo("America/New_York"), ZoneInfo("Europe/Berlin")

    def ber(d, hhmm):
        h, mi = map(int, hhmm.split(":"))
        return datetime(d.year, d.month, d.day, h, mi, tzinfo=NY).astimezone(BER).strftime("%Y-%m-%d %H:%M")

    print(f"\n=== US-Termine im Cockpit ({ws} bis {we}) gegen offizielle Kalender ===")
    for e in [e for e in ev["events"] if e["kind"] == "data" and e["ccy"] == "USD"]:
        r = next(r for r in termine.US_RELEASES.values() if r["label"] == e["title"])
        got = f"{e['date']} {e['time']}"
        if e["src"] == "census.gov":
            hits = [ber(d, tm) for d, tm, nm in cen if r["key"] in nm]
        elif e["src"] == "bea.gov" and "bea" in UNREACHABLE or e["src"] == "federalreserve.gov" and "g17" in UNREACHABLE:
            print(f"{got}  {e['title'][:42]:42s} NICHT ERREICHBAR ({e['src']}) – heute nicht geprüft")
            continue
        elif e["src"] == "bea.gov":
            hits = [ber(d, tm) for d, tm, nm in bea if r["key"] in nm]
        elif e["src"] == "federalreserve.gov":
            hits = [ber(d, "09:15") for d in g17]
        else:
            print(f"{got}  {e['title'][:42]:42s} Quelle {e['src']} – nicht direkt prüfbar")
            continue
        good = got in hits
        ok &= good
        print(f"{got}  {e['title'][:42]:42s} {'OK, steht so bei ' + e['src'] if good else 'ABWEICHUNG'}")

    andere = [e for e in ev["events"] if e["kind"] == "data" and e["ccy"] != "USD"]
    if andere:
        welt = json.load(open(HERE / "output" / "termine_welt.json"))["events"]
        wset = {(w["date"], w["time"], w["src"]) for w in welt}
        print(f"\n=== Andere Länder ({len(andere)}): direkt aus den amtlichen Kalendern gelesen, "
              "hier nur Abgleich mit termine_welt.json ===")
        for e in andere:
            good = (e["date"], e["time"], e["src"]) in wset
            ok &= good
            print(f"{e['date']} {e['time']}  {e['ccy']} {e['title'][:40]:40s} "
                  f"{'OK (' + e['src'] + ')' if good else 'ABWEICHUNG'}")

    print("\n=== Fehlt im Cockpit etwas, das offiziell im Fenster steht? ===")
    have = {(e["date"], e["title"]) for e in ev["events"]}
    missing = 0
    for lst, src in ((cen, "census"), (bea, "bea")):
        for d, tm, nm in lst:
            for r in termine.US_RELEASES.values():
                if r["src"] == src and r["key"] in nm and not (src == "bea" and nm.startswith("GDP by")):
                    b = ber(d, tm)[:10]
                    if ws <= b <= we and (b, r["label"]) not in have:
                        missing += 1
                        print("FEHLT:", b, nm[:70])
    for d in g17:
        b = ber(d, "09:15")[:10]
        if ws <= b <= we and (b, "Industrieproduktion") not in have:
            missing += 1
            print("FEHLT:", b, "Industrieproduktion")
    ok &= missing == 0
    print("nichts" if missing == 0 else "")
    for k, (v, _last) in ERSATZ.items():
        print(f"\nERSATZQUELLE {k}: {v}")
    if UNREACHABLE:
        print("\nNICHT ERREICHBAR (nur diese Teile ungeprüft, keine Abweichung):",
              "; ".join(f"{k} – {v}" for k, v in UNREACHABLE.items()))
    print("\nGESAMT:", ("ALLES OK" if not UNREACHABLE else "ALLES OK (ohne nicht erreichbare Seiten)") if ok
          else "ES GIBT ABWEICHUNGEN")
    return ok


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
