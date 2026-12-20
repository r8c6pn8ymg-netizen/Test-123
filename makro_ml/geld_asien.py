"""Geldmengen Japan (Bank of Japan) und China (People's Bank of China) für die Grafik „Geldmenge“ (makro_daten.py).

Japan: Datenschnittstelle der BoJ (www.stat-search.boj.or.jp/api/v1, JSON), amtliche Veränderung ggü. Vorjahr in % der
Monatsdurchschnitte: Geldbasis (MD01 MABS1AN11@), M1, M2, M3 und L (MD02 MAM1YA…). Bis 03/2004 führt die BoJ in
denselben Reihen die Raten der früheren Geldmengenstatistik fort (M2 = M2+CDs); einen Sprung gibt es dort nicht.

China: Jahrestabellen „货币供应量 / Money Supply“ der PBoC (www.pbc.gov.cn, Statistik je Jahr, Monatsendstände M0, M1,
M2 in 100 Mio. Yuan). Daraus die Veränderung ggü. Vorjahr für M0 und M1 (gegengeprüft: 2012–2024 gleich den von der
PBoC gemeldeten Raten). M0 ab 2009. M2 nicht, weil die PBoC M2 im Oktober 2011 neu abgegrenzt hat (Sprung im Stand). M1 erst ab
2012: davor weichen die aus den Ständen gerechneten Raten von den gemeldeten ab (revidierte Vorjahreswerte).
Seit 01/2025 zählt die PBoC auch Girokonten von Privatpersonen zu M1; die Tabelle 2025 nennt dazu in einer Fußnote die
vergleichbaren Stände und Raten für 2024. Daher: bis 2023 alte Abgrenzung, 2024 die amtlichen vergleichbaren Raten,
ab 2025 neue Stände gegen die vergleichbaren Vorjahresstände. Abgeschlossene Jahre werden gespeichert
(cache/pbc_geld.json) und nicht erneut geladen.
"""
from __future__ import annotations

import html
import json
import re
import time
import urllib.request
from datetime import date, datetime, timezone

import pandas as pd

from data_sources import CACHE, note_fallback

UA = "Mozilla/5.0 (compatible; makro-ml-cockpit)"
BOJ = "https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=json&lang=en&db={db}&code={codes}"
BOJ_GELD = {"MD01": {"M0": "MABS1AN11@"},
            "MD02": {"M1": "MAM1YAM3M1MO", "M2": "MAM1YAM2M2MO", "M3": "MAM1YAM3M3MO", "B": "MAM1YABLBLMO"}}
PBC = "https://www.pbc.gov.cn"
PBC_INDEX = PBC + "/diaochatongjisi/116219/116319/index.html"
PBC_PATH = CACHE / "pbc_geld.json"
PBC_AB = 2008            # Stände ab 2008 -> M0-Raten ab 2009
M1_AB = "2012-01-01"     # M1-Raten erst ab 2012 (davor weichen sie von den gemeldeten ab)
VERSION = 1


def _get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=timeout).read()


# ---------------------------------------------------------------- Japan
def boj(refresh: bool, max_age_h: float = 20) -> dict[str, pd.Series]:
    """Je Stufe die amtliche Vorjahresrate (Index = Monatsanfang). Je Datenbank eine Datei im Zwischenspeicher;
    ist die BoJ nicht erreichbar, gilt der gespeicherte Stand (Hinweis über note_fallback)."""
    out = {}
    for db, codes in BOJ_GELD.items():
        path = CACHE / f"boj_geld_{db.lower()}.json"
        fresh = path.exists() and not refresh and time.time() - path.stat().st_mtime < max_age_h * 3600
        if fresh:
            d = json.loads(path.read_text())
        else:
            try:
                d = json.loads(_get(BOJ.format(db=db, codes=",".join(codes.values()))))
                if d.get("STATUS") != 200 or not d.get("RESULTSET"):
                    raise ValueError(f"BoJ {db}: {d.get('MESSAGE')}")
                path.write_text(json.dumps(d))
            except Exception as e:
                if not path.exists():
                    raise
                note_fallback(path, e)
                d = json.loads(path.read_text())
        by_code = {r["SERIES_CODE"]: r["VALUES"] for r in d["RESULTSET"]}
        for k, code in codes.items():
            v = by_code.get(code)
            if not v:
                continue
            idx = pd.to_datetime([f"{x}01" for x in v["SURVEY_DATES"]], format="%Y%m%d")
            s = pd.Series(pd.to_numeric(v["VALUES"], errors="coerce"), index=idx, dtype=float)
            out[k] = s[~s.index.duplicated(keep="last")].dropna().sort_index()
    return out


# ---------------------------------------------------------------- China
def _dec(raw: bytes) -> str:
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("gb18030", "ignore")


def _cells(row: str) -> list[str]:
    c = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, re.S | re.I)
    return [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", x))).replace("\xa0", " ").strip() for x in c]


def _num(x: str) -> float | None:
    x = x.replace(",", "").replace(" ", "")
    return float(x) if re.fullmatch(r"-?\d+(\.\d+)?", x) else None


def parse_tabelle(raw: bytes) -> dict:
    """Tabelle Money Supply: {"M0"|"M1"|"M2": {"JJJJ-MM": Stand}} aus der ersten Datumszeile; dazu, falls vorhanden,
    die Fußnote zur neuen M1-Abgrenzung: {"m1_vgl": {"JJJJ-MM": Stand}, "m1_vgl_rate": {"JJJJ-MM": %}}."""
    text = _dec(raw)
    rows = [_cells(r) for r in re.findall(r"<tr.*?</tr>", text, re.S | re.I)]
    m1_neu = bool(re.search(r"狭义货币[（(]M1[)）]统计口径", text))
    out: dict = {}
    dates = None
    note_dates = None
    for c in rows:
        ne = [i for i, x in enumerate(c) if x]
        if not ne:
            continue
        ds = [x for x in c if re.fullmatch(r"\d{4}\.\d{1,2}", x)]
        if ds and len(ds) >= len(ne) - 1:          # reine Datumszeile (ggf. mit „项目 Item“ davor)
            ds = [f"{x[:4]}-{int(x[5:]):02d}" for x in ds]
            if dates is None:
                dates = ds
            else:
                note_dates = ds
            continue
        if not dates:
            continue
        i0 = ne[0]
        lab = c[i0]
        vals = c[i0 + 1:]
        if note_dates is None:
            for k in ("M2", "M1", "M0"):
                if k not in out and re.search(r"[（(]\s*" + k + r"\s*[)）]", lab):
                    out[k] = {d: v for d, v in zip(dates, map(_num, vals[:len(dates)])) if v is not None}
        elif m1_neu:
            if lab.startswith("余额"):
                out["m1_vgl"] = {d: v for d, v in zip(note_dates, map(_num, vals)) if v is not None}
            elif lab.startswith("同比"):
                out["m1_vgl_rate"] = {d: _num(v.rstrip("%")) for d, v in zip(note_dates, vals)
                                      if v.endswith("%") and _num(v.rstrip("%")) is not None}
    return out


def _jahresseiten(index_html: str) -> dict[int, str]:
    """Statistikseite: je Jahr der Link „货币统计概览“ (Geldstatistik im Überblick)."""
    toks = re.findall(r"<a href='([^']+)'[^>]*class='guidlevel0(\d)[^']*'>([^<]*)", index_html)
    years: dict[int, str] = {}
    cur = None
    for href, lv, text in toks:
        m = re.search(r"(\d{4})年", text)
        if lv == "1" and m:
            cur = int(m.group(1))
        elif lv == "2" and "货币统计概览" in text and cur and cur not in years:
            years[cur] = href
    return years


def _abs(href: str) -> str:
    return PBC + re.sub(r"^https?://www\.pbc\.gov\.cn", "", href)


def _tabelle_des_jahres(page: str, year: int) -> dict:
    """Die Tabelle Money Supply des Jahres finden: zuerst der htm-Link hinter „货币供应量“, sonst (ältere Seiten mit
    anderer Reihenfolge) jeder htm-Link der Seite, bis eine Tabelle mit M0 und M1 des Jahres gefunden ist."""
    i = page.find("货币供应量")
    first = re.findall(r"href=[\"']([^\"']+\.htm)[\"']", page[i:i + 3000]) if i >= 0 else []
    rest = [h for h in dict.fromkeys(re.findall(r"href=[\"']([^\"']+\.htm)[\"']", page))
            if ("fileDir" in h or "attachDir" in h) and h not in first[:1]]
    for href in first[:1] + rest:
        try:
            t = parse_tabelle(_get(_abs(href)))
        except Exception:
            continue
        if t.get("M0") and t.get("M1") and next(iter(t["M1"])).startswith(str(year)):
            return t
    raise ValueError(f"PBoC {year}: Tabelle Money Supply nicht gefunden")


def pbc_load() -> dict:
    try:
        return json.loads(PBC_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pbc_update(heute: date | None = None) -> dict:
    """Jahrestabellen lesen. Gespeichert bleiben abgeschlossene Jahre mit 12 Monaten; das laufende und das Vorjahr
    (Dezember erscheint erst im Januar, die Tabelle wird dann neu hochgeladen) werden jedes Mal neu gelesen."""
    heute = heute or datetime.now(timezone.utc).date()
    store = pbc_load()
    if store.get("v") != VERSION:
        store = {"v": VERSION, "jahre": {}}
    try:
        years = _jahresseiten(_dec(_get(PBC_INDEX)))
        if not years:
            raise ValueError("PBoC: keine Jahresseiten gefunden")
        fehler = []
        for y in sorted(x for x in years if x >= PBC_AB):
            alt = store["jahre"].get(str(y))
            if alt and len(alt.get("M1", {})) == 12 and y < heute.year - 1:
                continue
            try:
                store["jahre"][str(y)] = _tabelle_des_jahres(_dec(_get(_abs(years[y]))), y)
            except Exception as e:
                fehler.append(f"{y} ({type(e).__name__})")
            time.sleep(0.3)
        PBC_PATH.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
        if fehler:
            note_fallback(PBC_PATH, RuntimeError("PBoC: nicht geladen " + ", ".join(fehler)))
    except Exception as e:
        if not store["jahre"]:
            raise
        note_fallback(PBC_PATH, e)
    return store


def _ser(d: dict) -> pd.Series:
    return pd.Series({pd.Timestamp(k + "-01"): v for k, v in d.items()}, dtype=float).sort_index()


def pbc_series(store: dict) -> dict[str, pd.Series]:
    """M0 und M1: Veränderung ggü. Vorjahr in % (Index = Monatsanfang, fehlende Monate als Lücke)."""
    jahre = store.get("jahre", {})
    stand = {k: {} for k in ("M0", "M1")}
    vgl, vgl_rate = {}, {}
    for y in sorted(jahre):
        t = jahre[y]
        for k in stand:
            stand[k].update(t.get(k, {}))
        vgl.update(t.get("m1_vgl", {}))
        vgl_rate.update(t.get("m1_vgl_rate", {}))
    out = {}
    for k, d in stand.items():
        s = _ser(d)
        if not len(s):
            continue
        s = s.reindex(pd.date_range(s.index[0], s.index[-1], freq="MS"))
        g = (s / s.shift(12) - 1) * 100
        if k == "M1":
            if not vgl or not vgl_rate:
                raise ValueError("PBoC: Fußnote zur neuen M1-Abgrenzung fehlt")
            v = _ser(vgl)
            neu = pd.concat([v, s[s.index > v.index[-1]]])            # vergleichbare Stände 2024 + neue ab 2025
            g = g[g.index < v.index[0]]                                 # alte Abgrenzung bis 2023
            g = pd.concat([g, _ser(vgl_rate), ((neu / neu.shift(12) - 1) * 100)[lambda x: x.index > v.index[-1]]])
            g = g[g.index >= M1_AB]
            g = g.reindex(pd.date_range(g.index[0], g.index[-1], freq="MS"))
        g = g.round(2).dropna(how="all")
        g = g.loc[g.first_valid_index():]
        g.attrs["luecken"] = True
        out[k] = g
    return out
