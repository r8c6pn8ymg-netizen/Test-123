"""China: Monatswerte aus den Pressemitteilungen des Statistikamts NBS (www.stats.gov.cn, chinesische Fassung).

Die Datenbank data.stats.gov.cn ist aus dieser Umgebung gesperrt (Zugriffssperre, wird nicht umgangen). Dieselben
Zahlen stehen aber in der monatlichen Pressemitteilung „…月份国民经济…“ (Volkswirtschaft im Monat), die seit
Dezember 2021 in der Liste https://www.stats.gov.cn/sj/zxfb/ steht. Gelesen werden nur wörtlich genannte Zahlen:

  prod    „M 月份，(全国)规模以上工业增加值同比增长 X%“      Industrieproduktion, real, % ggü. Vorjahr
  unr     „M 月份，全国城镇调查失业率为 X%“                   Arbeitslosenquote (städtisch, Umfrage)
  core    „扣除食品和能源价格后的核心 CPI 同比上涨 X%“        Kerninflation, % ggü. Vorjahr (nur echte Monatswerte;
          Quartals- und Mehrmonatsdurchschnitte bleiben leer)
  retail  „M 月份，社会消费品零售总额 … 同比增长 X%“          Einzelhandelsumsätze, NOMINAL (nicht preisbereinigt)
  svc     „JJJJ年M月份，全国居民消费价格同比 … 其中，… 服务价格上涨 X%“  Dienstleistungspreise im CPI, % ggü. Vorjahr
          (aus der monatlichen CPI-Mitteilung „…居民消费价格…“, auch für Januar)

Januar und Februar meldet das NBS zusammen („1—2 月份“); dieser Wert steht beim Februar, der Januar bleibt leer.
Bereits gelesene Mitteilungen werden gespeichert (cache/nbs_monat.json) und nicht erneut geladen. Solange kein
Listendurchgang ganz durchgelaufen ist (cache/nbs_monat_komplett fehlt), wird die ganze Liste gelesen.
"""
from __future__ import annotations

import html
import json
import re
import urllib.request

import pandas as pd

from data_sources import CACHE, note_fallback

LIST = "https://www.stats.gov.cn/sj/zxfb/"
UA = "Mozilla/5.0 (compatible; makro-ml-cockpit)"
PATH = CACHE / "nbs_monat.json"
KOMPLETT = CACHE / "nbs_monat_komplett2"  # erst nach einem ganz durchgelaufenen Listendurchgang angelegt (2: mit CPI-Mitteilungen)
VERSION = 2          # Leser geändert -> gespeicherte Mitteilungen werden neu geladen und gelesen
SKIP = ("统计公报", "生产总值", "收入", "产能", "文化", "三新", "普查", "核算", "数字经济", "海洋", "农业", "新动能")
JF = r"1[—\-－~～]2月份"
NUM = r"(增长|上涨|下降|回落|持平)\s*(?:([\d.]+)\s*%)?"


def _get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", errors="replace")


def _plain(page: str) -> str:
    x = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    x = html.unescape(re.sub(r"<[^>]+>", " ", x))
    x = re.sub(r"\s+", " ", x)
    return re.sub(r"(?<=[\d%）)，。；、]) (?=[\d%（(，。；、月份])|(?<=[^\x00-\x7f]) (?=[\d])|(?<=[\d%]) (?=[^\x00-\x7f])", "", x)


def _val(word: str, num: str | None) -> float | None:
    if word == "持平":
        return 0.0
    if num is None:
        return None
    return -float(num) if word in ("下降", "回落") else float(num)


def parse_list(page: str) -> dict[str, str]:
    """Kandidaten für Monatsberichte: Titel mit „经济“ (Volkswirtschaft/Wirtschaftslage), ohne Kommuniqués, BIP-,
    Einkommens- und Sonderberichte. Ob es ein Monatsbericht ist, entscheidet parse_release am Inhalt."""
    out = {}
    for href, title in re.findall(r'<a[^>]+href="([^"]*/t\d{8}_\d+\.html)"[^>]*>(.*?)</a>', page, flags=re.S):
        t = re.sub(r"<[^>]+>|\s+", "", html.unescape(title))
        if ("经济" in t and not any(w in t for w in SKIP)) or "居民消费价格" in t:
            out[re.sub(r"^\./", LIST, href)] = t
    return out


def parse_cpi(page: str, url: str = "") -> dict | None:
    """CPI-Mitteilung -> {ref, released, svc}: Dienstleistungspreise ggü. Vorjahr aus dem ersten Satz
    „JJJJ年M月份，全国居民消费价格同比…。其中，…服务价格上涨X%“. None, wenn der Satz fehlt."""
    x = _plain(page)
    m = re.search(r"(\d{4})年(\d{1,2})月份，全国居民消费价格同比" + NUM + r"。其中，[^。]*?服务价格" + NUM, x)
    if not m:
        return None
    d = re.search(r"/t(\d{4})(\d{2})(\d{2})_", url)
    rel = f"{d.group(1)}-{d.group(2)}-{d.group(3)}" if d else f"{m.group(1)}-{int(m.group(2)):02d}-28"
    return dict(ref=f"{m.group(1)}-{int(m.group(2)):02d}", released=rel, svc=_val(m.group(5), m.group(6)))


def parse_release(page: str) -> dict | None:
    """Ein Monatsbericht -> {ref: "JJJJ-MM", prod, unr, core, retail, released}; None, wenn kein Monatsbericht.
    Der Berichtsmonat folgt aus dem Datum der Mitteilung (Vormonat; im März der zusammengefasste Januar/Februar)."""
    x = _plain(page)
    m = re.search(r"（(\d{4})年(\d{1,2})月(\d{1,2})日）\s*国\s*家\s*统\s*计\s*局", x)
    if not m:
        return None
    ry, rm = int(m.group(1)), int(m.group(2))
    mon = rm - 1 if rm > 1 else 12
    y = ry - 1 if rm == 1 else ry
    one = rf"(?<![—\-－~～\d]){mon}月份"
    ip = r"(?:全国)?规模以上工业增加值同比"
    p = (re.search(one + r"，?" + ip + NUM, x)
         or re.search(ip + r"[^。]*?[；，]" + one + NUM, x)                # „…其中，4月份…；6月份增长3.9%“
         or (re.search(JF + r"，?" + ip + NUM, x) if mon == 2 else None))
    if not p:
        return None
    ms = one if re.search(one + r"，?" + ip, x) or mon != 2 else JF
    r = re.search(ms + r"，?社会消费品零售总额(?:[\d.]+亿元，)?同比" + NUM, x)
    u = re.search(one + r"，全国城镇调查失业率为([\d.]+)%", x)
    return dict(ref=f"{y}-{mon:02d}", released=f"{ry}-{rm:02d}-{int(m.group(3)):02d}", prod=_val(p.group(1), p.group(2)),
                retail=_val(r.group(1), r.group(2)) if r else None,
                unr=float(u.group(1)) if u else None,
                core=_core(x, mon))


PERIOD = re.compile(r"(一季度|上半年|前三季度|全年|1\s*[—\-－~～]\s*\d{1,2}月份|(?<![—\-－\d])\d{1,2}月份)，")


def _core(x: str, mon: int) -> float | None:
    """Kerninflation des Monats. In Quartals- und Mehrmonatsberichten steht oft nur der Durchschnitt mehrerer Monate
    („一季度…核心CPI“, „1—4月份…核心CPI“); der zählt nicht. Genommen wird „其中，M月份核心CPI…“ oder der Satz, vor
    dem als letzte Zeitangabe genau „M月份，“ steht."""
    m = re.search(rf"(?<![—\-－\d]){mon}月份\s*核心\s*CPI\s*同比" + NUM, x)
    if m:
        return _val(m.group(1), m.group(2))
    for m in re.finditer(r"扣除食品和能源价格(?:后)?的核心\s*CPI\s*同比" + NUM, x):
        sec = x[max(0, m.start() - 1500):m.start()]
        per = PERIOD.findall(sec)
        if per and per[-1] == f"{mon}月份":
            return _val(m.group(1), m.group(2))
    return None


def load() -> dict:
    """Gespeicherter Stand ohne Netzabruf (für Läufe mit --cache)."""
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save(store: dict) -> None:
    PATH.write_text(json.dumps(store, ensure_ascii=False, indent=0), encoding="utf-8")


def update(max_pages: int = 80, full: bool = False) -> dict:
    """Liste durchgehen, neue Monatsberichte lesen. Mit vollständigem, aktuellem Stand: Abbruch nach drei Listenseiten
    ohne neue Links (die meisten Listenseiten enthalten keinen Monatsbericht); sonst alle Seiten. Mitteilungen, die mit
    einem älteren Leser gelesen wurden oder nicht ladbar waren, werden danach einzeln (per Adresse) erneut gelesen.
    Fällt die Liste selbst aus, gilt der gespeicherte Stand (Hinweis über note_fallback)."""
    store = load()
    full = full or not store or not KOMPLETT.exists()   # Abbruch beim ersten Laden -> nächster Lauf liest wieder alles
    failed, quiet = 0, 0

    def read(u: str) -> None:
        nonlocal failed
        try:
            page = _get(u)
            r = parse_release(page)
            if not r or all(r.get(k) is None for k in ("prod", "unr", "core", "retail")):
                r = parse_cpi(page, u) or r     # CPI-Mitteilung (kein Monatsbericht der Volkswirtschaft)
            store[u] = {**(r or {}), "v": VERSION}
        except Exception:
            store[u] = {**store.get(u, {}), "v": store.get(u, {}).get("v", 0)}   # bleibt veraltet -> nächster Lauf
            failed += 1

    try:
        first = _get(LIST)
        n = re.search(r"createPageHTML\((\d+),", first)
        pages = int(n.group(1)) if n else 1
        for i in range(min(pages, max_pages)):
            page = first if i == 0 else _get(f"{LIST}index_{i}.html")
            new = [u for u in parse_list(page) if u not in store]
            for u in new:
                read(u)
            _save(store)
            quiet = 0 if new else quiet + 1
            if quiet >= 3 and not full:       # drei Listenseiten ohne Neues: der Rest ist bekannt
                break
        if full:
            KOMPLETT.write_text("1", encoding="utf-8")
        for u in [u for u, r in store.items() if r.get("v") != VERSION]:   # älterer Leser oder zuvor nicht ladbar
            read(u)
        _save(store)
    except Exception as e:
        if not store:
            raise
        note_fallback(PATH, e)
    if failed:
        note_fallback(PATH, RuntimeError(f"NBS: {failed} Mitteilungen nicht geladen, nächster Lauf versucht es erneut"))
    return store


def series(store: dict) -> dict[str, pd.Series]:
    """Je Kennzahl eine Monatsreihe (Index = Monatsanfang wie monthly_end), jüngste Mitteilung gewinnt bei Doppelungen."""
    # nur mit dem aktuellen Leser gelesene Mitteilungen (ältere Stände können den Monat anders zugeordnet haben)
    recs = sorted((r for r in store.values() if r.get("ref") and r.get("v") == VERSION), key=lambda r: r["released"])
    out = {}
    for k in ("prod", "unr", "core", "retail", "svc"):
        d = {pd.Period(r["ref"], "M").to_timestamp(): r[k] for r in recs if r.get(k) is not None}
        s = pd.Series(d, dtype=float).sort_index()
        if len(s):          # fehlende Monate als Lücke (NaN), damit die Linie dort abbricht statt zu überbrücken
            s = s.reindex(pd.date_range(s.index[0], s.index[-1], freq="MS"))
        s.attrs["luecken"] = True
        out[k] = s
    return out
