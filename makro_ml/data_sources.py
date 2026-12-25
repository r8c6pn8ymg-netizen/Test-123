"""Datenabruf fuer das Makro-ML-Cockpit (FRED, BIS, EZB, SIPRI).

Alle Quellen sind kostenlos. FRED/ALFRED: ist die Umgebungsvariable FRED_API_KEY gesetzt (kostenloser Schluessel,
fredaccount.stlouisfed.org), laufen alle Abrufe ueber die offizielle Schnittstelle api.stlouisfed.org; sonst wie
bisher ueber die CSV-Downloads der Webseite (seit 18.12.2026 fuer automatische Abrufe gesperrt). Rohdaten werden
in ``cache/`` abgelegt; ``refresh=True`` laedt neu, sonst wird der Cache
genutzt, wenn er juenger als ``max_age_h`` Stunden ist.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

CACHE = Path(__file__).parent / "cache"
CACHE.mkdir(exist_ok=True)
UA: dict = {}  # FRED blockt eigene User-Agents -> Python-Standard nutzen
# Audit 3 (R1): Abrufe, die heute fehlschlugen und durch den letzten gespeicherten Stand ersetzt wurden. Nur Protokoll -
# das Verhalten (Rueckgriff auf den Cache) bleibt unveraendert. pipeline.py/returns_stats.py schreiben es in status.json.
FALLBACKS: dict[str, dict] = {}


def note_fallback(path: Path, err: Exception | str) -> None:
    """Rueckgriff auf den gespeicherten Stand vermerken (Datei, Datum des Stands, Fehlerart)."""
    path = Path(path)
    try:
        seit = time.strftime("%Y-%m-%d", time.gmtime(path.stat().st_mtime))
    except OSError:
        seit = None
    FALLBACKS[path.name] = {"seit": seit, "grund": f"Quelle nicht erreichbar ({type(err).__name__ if isinstance(err, Exception) else err}) – letzter Stand weiterverwendet"}


# ------------------------------------------------------------------ FRED-Schnittstelle (api.stlouisfed.org)
FRED_API = "https://api.stlouisfed.org/fred/"
_FRED_LOCK = threading.Lock()
_FRED_LAST = [0.0]
FRED_MIN_ABSTAND = 0.55        # Sekunden zwischen zwei Anfragen (Grenze der Schnittstelle: 120 je Minute)


def fred_key() -> str | None:
    """Schluessel aus der Umgebung (wird nie gespeichert, protokolliert oder in Fehlermeldungen genannt)."""
    k = os.environ.get("FRED_API_KEY", "").strip()
    return k or None


class FredApiError(RuntimeError):
    pass


def fred_api(endpoint: str, params: dict, tries: int = 5) -> dict:
    """Eine Anfrage an die FRED-Schnittstelle (JSON). Haelt den Mindestabstand ein, wiederholt bei 429/5xx und
    Netzfehlern. Fehlermeldungen enthalten nie die Adresse (dort steht der Schluessel)."""
    import urllib.parse
    key = fred_key()
    if not key:
        raise FredApiError("FRED_API_KEY nicht gesetzt")
    url = FRED_API + endpoint + "?" + urllib.parse.urlencode({**params, "api_key": key, "file_type": "json"})
    last = "?"
    for i in range(tries):
        with _FRED_LOCK:
            wait = _FRED_LAST[0] + FRED_MIN_ABSTAND - time.time()
            if wait > 0:
                time.sleep(wait)
            _FRED_LAST[0] = time.time()
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url), timeout=90).read())
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code == 400 or e.code == 404:       # unbekannte Reihe / ungueltige Anfrage: Wiederholen hilft nicht
                try:
                    msg = json.loads(e.read()).get("error_message", "")
                except Exception:
                    msg = ""
                raise FredApiError(f"FRED {endpoint} {params.get('series_id', '')}: {last} {msg}".strip()) from None
        except Exception as e:
            last = type(e).__name__
        time.sleep(min(30, 2 ** (i + 1)))
    raise FredApiError(f"FRED {endpoint} {params.get('series_id', '')}: {last}")


def fred_csv_api(series_id: str) -> bytes:
    """Ganze Reihe ueber die Schnittstelle, als CSV im Format des Webseiten-Downloads (observation_date,<ID>)."""
    rows, offset = [], 0
    while True:
        d = fred_api("series/observations", {"series_id": series_id, "limit": 100000, "offset": offset})
        obs = d.get("observations", [])
        rows += obs
        if len(obs) < 100000:
            break
        offset += len(obs)
    if not rows:
        raise FredApiError(f"FRED {series_id}: keine Werte")
    out = io.StringIO()
    out.write(f"observation_date,{series_id}\n")
    for o in rows:
        v = o.get("value", ".")
        out.write(f"{o['date']},{'' if v == '.' else v}\n")
    return out.getvalue().encode()


def _download(url: str, tries: int = 4, headers: dict | None = None) -> bytes:
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA if headers is None else headers)
            return urllib.request.urlopen(req, timeout=90).read()
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2 ** i)
    raise RuntimeError(url)


# Ein Prozess = ein Lauf: Mit refresh wird jede Datei hoechstens einmal je Lauf neu geladen (pipeline.py rechnet drei
# Varianten, die dieselben Reihen nutzen). Gleiche Adresse am selben Tag -> gleiche Daten, nur ohne Mehrfach-Abruf.
LAUF_START = time.time()
ABRUFE: dict[str, str] = {}   # Datei -> Adresse aller Abrufe ohne eigene Kopfzeilen (fuer das Vorab-Laden des naechsten Laufs)
MANIFEST = CACHE / "_abrufe.json"


def _valid(raw: bytes, url: str) -> bytes:
    head = raw[:200].lstrip()
    if len(raw) < 20 or head[:1] in (b"<", b"{", b"["):  # HTML-/JSON-Fehlerseite statt CSV
        raise ValueError(f"Unerwartete Antwort von {url[:60]}")
    return raw


def _write(path: Path, raw: bytes) -> None:
    tmp = path.with_name(path.name + f".{threading.get_ident()}.tmp")
    tmp.write_bytes(raw)
    tmp.replace(path)


def _cached(name: str, url: str, refresh: bool, max_age_h: float = 20, headers: dict | None = None) -> bytes:
    path = CACHE / name
    if headers is None:
        ABRUFE[name] = url
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < max_age_h * 3600:
        return path.read_bytes()
    if path.exists() and refresh and path.stat().st_mtime >= LAUF_START:   # in diesem Lauf schon neu geladen
        return path.read_bytes()
    try:
        raw = _valid(_download(url, headers=headers), url)
        _write(path, raw)
        return raw
    except Exception as e:
        ersatz = bis_ersatz(path, url)
        if ersatz is not None:
            return ersatz
        if path.exists():  # offline -> letzter Stand
            note_fallback(path, e)
            return path.read_bytes()
        raise


# ------------------------------------------------------------------ BIS: Ersatz ueber die Gesamtdateien (data.bis.org)
# Antwortet die Datenschnittstelle stats.bis.org nicht, liefert die BIS dieselben Reihen als Gesamtdatei je Datenfluss
# (https://data.bis.org/static/bulk/<FLOW>_csv_flat.zip, taeglich neu erzeugt). Daraus wird genau die angefragte Reihe
# im Format der Schnittstelle (Spalten mit Kurzcodes, TIME_PERIOD, OBS_VALUE) gebaut. Nur Laender des Cockpits werden
# im Speicher gehalten. Ersetzt wird der gespeicherte Stand nur, wenn die Gesamtdatei mindestens so weit reicht.
BIS_BULK = "https://data.bis.org/static/bulk/{flow}_csv_flat.zip"
BIS_LAENDER = {"US", "XM", "JP", "GB", "CH", "CA", "AU", "NZ", "DE", "CN"}
BIS_FREITEXT = {"TITLE", "TITLE_TS", "TITLE_GRP", "COMPILATION", "SOURCE_REF", "SUPP_INFO_BREAKS", "BREAKS",
                "COVERAGE", "ADDITIONAL_INFORMATION"}        # Spalten mit Freitext: nie auf einen Code kuerzen
BIS_BULK_GENUTZT: dict[str, str] = {}      # Datei -> Hinweis (fuer das Protokoll)
_BIS_BULK: dict[str, tuple[list[str], list[list[str]]] | None] = {}
_BIS_LOCK = threading.Lock()


def _bis_bulk_rows(flow: str) -> tuple[list[str], list[list[str]]] | None:
    """Kopfzeile (Kurzcodes) und Zeilen der Gesamtdatei eines Datenflusses, gefiltert auf BIS_LAENDER. Einmal je Lauf;
    die ZIP-Datei liegt 20 Stunden im Zwischenspeicher. None, wenn auch data.bis.org nicht antwortet."""
    import csv
    import re
    import zipfile
    with _BIS_LOCK:
        if flow in _BIS_BULK:
            return _BIS_BULK[flow]
        path = CACHE / f"bis_bulk_{flow}.zip"
        try:
            if not path.exists() or time.time() - path.stat().st_mtime > 20 * 3600:
                raw = _download(BIS_BULK.format(flow=flow), tries=3,
                                headers={"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"})
                if raw[:2] != b"PK":
                    raise ValueError("keine ZIP-Datei")
                _write(path, raw)
            with zipfile.ZipFile(path) as z:
                name = next(n for n in z.namelist() if n.endswith(".csv"))
                with z.open(name) as f:
                    r = csv.reader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))
                    head = [h.split(":")[0] for h in next(r)]
                    i_t, i_v = head.index("TIME_PERIOD"), head.index("OBS_VALUE")
                    dims = list(range(head.index("ACTION") + 1, i_t))
                    rows = []
                    code = re.compile(r"^([A-Za-z0-9_.-]+): .*$", re.S)   # "D: Daily" -> "D"
                    kodiert = {j for j, h in enumerate(head) if j in dims or (j > i_v and h not in BIS_FREITEXT)}
                    for x in r:
                        if len(x) <= i_v or not x[i_t]:
                            continue
                        x = [code.sub(r"\1", v) if j in kodiert else v for j, v in enumerate(x)]
                        if any(x[j] in BIS_LAENDER for j in dims):
                            rows.append(x)
            _BIS_BULK[flow] = (head, rows)
        except Exception:
            _BIS_BULK[flow] = None
        return _BIS_BULK[flow]


def bis_bulk_csv(url: str) -> bytes | None:
    """Antwort der Schnittstelle ``url`` (stats.bis.org/api/v2/data/dataflow/BIS/<FLOW>/<Version>/<Key>?format=csv
    [&startPeriod=...]) aus der Gesamtdatei nachgebaut, oder None."""
    import csv
    import re
    m = re.search(r"stats\.bis\.org/api/v2/data/dataflow/BIS/([A-Z_]+)/[\d.]+/([^?]+)", url)
    if not m:
        return None
    flow, key = m.group(1), m.group(2)
    start = re.search(r"startPeriod=([\d-]+)", url)
    got = _bis_bulk_rows(flow)
    if got is None:
        return None
    head, rows = got
    i_t = head.index("TIME_PERIOD")
    dims = list(range(head.index("ACTION") + 1, i_t))
    want = key.split(".")
    if len(want) != len(dims):
        return None
    sel = [x for x in rows if all(w == "" or x[j] in w.split("+") for w, j in zip(want, dims))
           and (start is None or x[i_t] >= start.group(1))]
    if not sel:
        return None
    keep = [j for j in range(len(head)) if j > head.index("ACTION")]
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow([head[j] for j in keep])
    for x in sorted(sel, key=lambda x: tuple(x[j] for j in dims) + (x[i_t],)):
        w.writerow([x[j] for j in keep])
    return out.getvalue().encode()


def _letzte_periode(raw: bytes) -> str:
    try:
        d = pd.read_csv(io.BytesIO(raw), usecols=["TIME_PERIOD"], dtype=str, encoding="utf-8-sig")
        return str(d["TIME_PERIOD"].max())
    except Exception:
        return ""


def bis_ersatz(path: Path, url: str) -> bytes | None:
    """Ersatz fuer einen gescheiterten Abruf von stats.bis.org (siehe oben). Schreibt die Datei und gibt die Daten
    zurueck, wenn die Gesamtdatei mindestens bis zum gespeicherten Stand reicht; sonst None (alter Rueckgriff)."""
    if "stats.bis.org" not in url:
        return None
    raw = bis_bulk_csv(url)
    if raw is None:
        return None
    alt = path.read_bytes() if path.exists() else b""
    if alt and _letzte_periode(raw) < _letzte_periode(alt):
        return None
    _write(path, raw)
    BIS_BULK_GENUTZT[path.name] = "BIS-Gesamtdatei data.bis.org (Schnittstelle stats.bis.org nicht erreichbar)"
    return raw


def vorab_laden(threads: int = 6) -> tuple[int, int]:
    """Laedt alle Dateien, die der letzte Lauf ueber _cached abgerufen hat, gleichzeitig neu (FRED antwortet je Abruf
    erst nach ~8 s). Nur Erfolge werden gespeichert; Fehler bleiben still, der normale Abruf versucht es dann wie bisher
    selbst (mit Wiederholungen und Rueckgriff). Rueckgabe: (geladen, Liste)."""
    from concurrent.futures import ThreadPoolExecutor
    try:
        liste = json.loads(MANIFEST.read_text())
    except Exception:
        return 0, 0

    def eins(item):
        name, url = item
        try:
            if fred_key() and "fred.stlouisfed.org/graph/fredgraph.csv" in url:
                _write(CACHE / name, fred_csv_api(name[len("fred_"):-len(".csv")]))
                return 1
            _write(CACHE / name, _valid(_download(url, tries=2), url))
            return 1
        except Exception:
            return 0
    with ThreadPoolExecutor(threads) as ex:
        ok = sum(ex.map(eins, sorted(liste.items())))
    return ok, len(liste)


def abrufe_speichern() -> None:
    """Liste der Abrufe dieses Laufs fuer das Vorab-Laden morgen (bisherige Eintraege bleiben, neue kommen dazu)."""
    try:
        alt = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    except Exception:
        alt = {}
    alt.update(ABRUFE)
    _write(MANIFEST, json.dumps(alt, indent=0, sort_keys=True).encode())


def to_json(obj) -> str:
    """JSON ohne NaN/Inf (die waeren ungueltiges JSON und wuerden das Cockpit leer lassen) -> null."""
    import json
    import math

    def clean(o):
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        if isinstance(o, float) or type(o).__module__ == "numpy":
            try:
                f = float(o)
            except (TypeError, ValueError):
                return o
            if not math.isfinite(f):
                return None
            return int(o) if type(o).__name__.startswith("int") else f
        return o
    return json.dumps(clean(obj), ensure_ascii=False, allow_nan=False)


def _fred_cached(series_id: str, refresh: bool, max_age_h: float = 20) -> bytes:
    """Wie _cached, aber ueber die FRED-Schnittstelle (gleiche Datei, gleiches Format, gleicher Rueckgriff)."""
    name = f"fred_{series_id}.csv"
    path = CACHE / name
    ABRUFE[name] = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"   # ohne Schluessel
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < max_age_h * 3600:
        return path.read_bytes()
    if path.exists() and refresh and path.stat().st_mtime >= LAUF_START:
        return path.read_bytes()
    try:
        raw = fred_csv_api(series_id)
        _write(path, raw)
        return raw
    except Exception as e:
        if path.exists():
            note_fallback(path, e)
            return path.read_bytes()
        raise


def fred(series_id: str, refresh: bool = False) -> pd.Series:
    if fred_key():
        raw = _fred_cached(series_id, refresh)
    else:
        raw = _cached(f"fred_{series_id}.csv",
                      f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}", refresh)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = ["date", "v"]
    s = pd.Series(pd.to_numeric(df["v"], errors="coerce").values,
                  index=pd.to_datetime(df["date"]), name=series_id)
    return s.dropna()


def bis(flow: str, key: str, refresh: bool = False) -> pd.Series:
    raw = _cached(f"bis_{flow}_{key}.csv",
                  f"https://stats.bis.org/api/v2/data/dataflow/BIS/{flow}/1.0/{key}?format=csv",
                  refresh)
    df = pd.read_csv(io.BytesIO(raw))
    s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").values,
                  index=pd.to_datetime(df["TIME_PERIOD"]), name=f"{flow}.{key}")
    return s.dropna().sort_index()


def oecd(flow: str, key: str, refresh: bool = False) -> pd.DataFrame:
    """OECD-SDMX-Abfrage (CSV) fuer die Familie "Andere Modelle". Rueckgabe: Spalten je REF_AREA (Monats- bzw.
    Quartalsbeginn als Index). flow z. B. "OECD.SDD.STES,DSD_STES@DF_CLI,4.1"."""
    safe = flow.replace(",", "_").replace("@", "_") + "_" + key.replace("+", "-")
    raw = _cached(f"oecd_{safe}.csv",
                  f"https://sdmx.oecd.org/public/rest/data/{flow}/{key}?startPeriod=1985-01&format=csvfilewithlabels",
                  refresh, headers={"User-Agent": "Mozilla/5.0 (makro-ml-cockpit)"})   # OECD lehnt den Python-Standard ab
    df = pd.read_csv(io.BytesIO(raw))
    t = df["TIME_PERIOD"].astype(str)
    df["d"] = pd.PeriodIndex(t.str.replace("-Q", "Q"), freq="Q").start_time if t.str.contains("Q").all() \
        else pd.to_datetime(t)
    df["v"] = pd.to_numeric(df["OBS_VALUE"], errors="coerce")
    return df.pivot_table(index="d", columns="REF_AREA", values="v").sort_index()


def bis_daily_recent(flow: str, key: str, days: int = 400, refresh: bool = True) -> pd.Series:
    """Tageswerte der letzten ``days`` Tage (z. B. Leitzinsen); ``refresh=False`` nutzt den Cache (bis 20 h)."""
    start = (pd.Timestamp.today() - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    raw = _cached(f"bis_{flow}_{key}_recent.csv",
                  f"https://stats.bis.org/api/v2/data/dataflow/BIS/{flow}/1.0/{key}?format=csv&startPeriod={start}",
                  refresh)
    df = pd.read_csv(io.BytesIO(raw))
    s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").values,
                  index=pd.to_datetime(df["TIME_PERIOD"]), name=f"{flow}.{key}")
    return s.dropna().sort_index()


def ecb(flow: str, key: str, refresh: bool = False) -> pd.Series:
    raw = _cached(f"ecb_{flow}_{key}.csv",
                  f"https://data-api.ecb.europa.eu/service/data/{flow}/{key}?format=csvdata",
                  refresh)
    df = pd.read_csv(io.BytesIO(raw))
    s = pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").values,
                  index=pd.to_datetime(df["TIME_PERIOD"]), name=f"{flow}.{key}")
    return s.dropna().sort_index()


def ecb_fx_daily(days: int = 450) -> pd.DataFrame:
    """Taegliche EZB-Referenzkurse (16 Uhr MEZ, ohne Key), umgerechnet in US-Dollar je Waehrungseinheit.
    Spalten EUR, JPY, GBP, CHF, CAD, AUD, NZD, SEK. Nur fuer den aktuellen Stand gedacht (siehe live_extend)."""
    cur = ["USD", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD", "SEK"]
    start = (pd.Timestamp.today() - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    raw = _cached("ecb_fx_daily.csv", "https://data-api.ecb.europa.eu/service/data/EXR/D." + "+".join(cur)
                  + f".EUR.SP00.A?format=csvdata&startPeriod={start}", True)
    df = pd.read_csv(io.BytesIO(raw))
    p = df.pivot(index="TIME_PERIOD", columns="CURRENCY", values="OBS_VALUE").sort_index()
    p.index = pd.to_datetime(p.index)
    p = p.apply(pd.to_numeric, errors="coerce")
    out = pd.DataFrame({"EUR": p["USD"]})                     # USD je EUR
    for c in cur[1:]:
        out[c] = p["USD"] / p[c]                              # USD je Einheit = (USD je EUR) / (Einheit je EUR)
    return out.dropna(how="all")


def live_extend(fed: pd.Series, ecb: pd.Series) -> tuple[pd.Series, str | None]:
    """Fed-Reihe (Backtest-Quelle) um die Tage nach ihrem letzten Wert verlaengern. Uebernommen wird nur die
    VERAENDERUNG der EZB-Kurse seit dem letzten Fed-Tag (Verkettung), nicht ihr Niveau: Fed (12 Uhr New York)
    und EZB (Konzertation ca. 14:10 Uhr MEZ, veroeffentlicht ca. 16 Uhr) messen zu verschiedenen Zeiten. Gibt die Reihe und das letzte Datum zurueck."""
    fed = fed.dropna()
    ecb = ecb.dropna()
    base = ecb[ecb.index <= fed.index[-1]]
    if base.empty:
        return fed, None
    new = ecb[ecb.index > fed.index[-1]]
    if new.empty:
        return fed, None
    ext = fed.iloc[-1] * new / base.iloc[-1]
    return pd.concat([fed, ext]), str(new.index[-1].date())


def live_prices(px: dict) -> tuple[dict, dict]:
    """Fed-Kurse (USD je Waehrung, dazu 'DXY') um die neuesten EZB-Tage verlaengert (verkettet, siehe live_extend).
    Nur fuer den aktuellen Stand (Rangliste, 52 Wochen), nie fuer Backtests. Rueckfall bei Fehler: reine Fed-Kurse."""
    meta = {"fed_last": str(min(s.dropna().index[-1] for k, s in px.items() if k != "USD").date()), "ecb_last": None}
    try:
        e = ecb_fx_daily()
    except Exception as ex:  # EZB nicht erreichbar -> Fed-Stand bleibt
        meta["error"] = type(ex).__name__
        return dict(px), meta
    out = dict(px)
    for c in ["EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD"]:
        if c in px and c in e:
            out[c], d = live_extend(px[c], e[c])
            meta["ecb_last"] = d or meta["ecb_last"]
    if "DXY" in px:  # Dollar-Index nach ICE-Formel aus den EZB-Kursen, ebenfalls nur verkettet
        d = e[["EUR", "JPY", "GBP", "CAD", "SEK", "CHF"]].dropna()
        dxy = (50.14348112 * d["EUR"] ** -0.576 * (1 / d["JPY"]) ** 0.136 * d["GBP"] ** -0.119
               * (1 / d["CAD"]) ** 0.091 * (1 / d["SEK"]) ** 0.042 * (1 / d["CHF"]) ** 0.036)
        out["DXY"], _ = live_extend(px["DXY"], dxy)
    return out, meta


SIPRI_PAGE = "https://www.sipri.org/databases/milex"


def sipri_share_of_gdp(refresh: bool = False) -> pd.DataFrame:
    """Militaerausgaben in % des BIP (jaehrlich), Spalten = Laendername."""
    path = CACHE / "sipri_milex.xlsx"
    if refresh or not path.exists() or time.time() - path.stat().st_mtime > 30 * 86400:
        try:
            html = _download(SIPRI_PAGE).decode("utf-8", "ignore")
            import re
            m = re.search(r'href="([^"]*SIPRI-Milex-data[^"]*\.xlsx)"', html)
            url = m.group(1)
            if url.startswith("//"):
                url = "https:" + url
            path.write_bytes(_download(url))
        except Exception as e:
            if not path.exists():
                raise
            note_fallback(path, e)
    xl = pd.ExcelFile(path)
    sheet = next(s for s in xl.sheet_names if "GDP" in s and "Share" in s)
    raw = xl.parse(sheet, header=None)
    hdr = next(i for i in range(15) if str(raw.iloc[i, 0]).strip().lower() == "country")
    df = xl.parse(sheet, header=hdr)
    df = df.rename(columns={df.columns[0]: "Country"}).set_index("Country")
    years = [c for c in df.columns if str(c).strip().split(".")[0].isdigit()]
    df = df[years]
    df.columns = [int(str(c).split(".")[0]) for c in years]
    df = df.apply(pd.to_numeric, errors="coerce")
    return df.T  # index = Jahr


def cftc_net(code: str, refresh: bool = False) -> pd.DataFrame:
    """CFTC Commitments of Traders (Legacy, Futures only) fuer einen Kontrakt.

    Woechentlich (Index = Stichtag Dienstag). Netto-Positionen in % Open Interest:
    ``net_pct`` = Non-Commercials (grosse Spekulanten), ``comm_pct`` = Commercials
    (Absicherer, z. B. Banken/Unternehmen), ``small_pct`` = Non-Reportables (Kleinspekulanten).
    """
    cols = ["noncomm_positions_long_all", "noncomm_positions_short_all", "comm_positions_long_all",
            "comm_positions_short_all", "nonrept_positions_long_all", "nonrept_positions_short_all",
            "open_interest_all"]
    url = ("https://publicreporting.cftc.gov/resource/6dca-aqww.csv?"
           "$select=report_date_as_yyyy_mm_dd," + ",".join(cols) +
           f"&$where=cftc_contract_market_code=%27{code}%27"
           "&$order=report_date_as_yyyy_mm_dd&$limit=50000")
    raw = _cached(f"cftc3_{code}.csv", url, refresh)
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = ["date", "nc_l", "nc_s", "c_l", "c_s", "nr_l", "nr_s", "oi"]
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index().apply(pd.to_numeric, errors="coerce").dropna()
    df = df[~df.index.duplicated(keep="last")]
    df["net_pct"] = 100 * (df["nc_l"] - df["nc_s"]) / df["oi"]
    df["comm_pct"] = 100 * (df["c_l"] - df["c_s"]) / df["oi"]
    df["small_pct"] = 100 * (df["nr_l"] - df["nr_s"]) / df["oi"]
    return df


def alfred_vintages(series_id: str, vintage_dates: list[pd.Timestamp], refresh: bool = False) -> pd.DataFrame:
    """ALFRED-Echtzeitdaten: je Datenstand (Spalte) die damals veroeffentlichte Reihe.

    Mit FRED_API_KEY ueber die Schnittstelle (_alfred_api), sonst ueber den ALFRED-CSV-Download, 12 Datenstaende je
    Anfrage.
    Alte Datenstaende aendern sich nie und werden dauerhaft im Cache gehalten; die
    letzten zwei werden bei ``refresh`` neu geladen.
    """
    path = CACHE / f"alfred_{series_id}.csv"
    if fred_key():
        return _alfred_api(series_id, vintage_dates, refresh)
    have = pd.read_csv(path, index_col=0, parse_dates=True) if path.exists() else pd.DataFrame()
    want = [pd.Timestamp(v).strftime("%Y-%m-%d") for v in vintage_dates]
    # Datenstaende, die ALFRED mit 404 beantwortet hat und die vor dem ersten vorhandenen Stand der Reihe liegen, gibt es
    # nie (die Reihe ist dort erst spaeter gespeichert) -> nicht bei jedem Lauf erneut einzeln abfragen (je ~10 s).
    nie_path = CACHE / f"alfred_{series_id}.nie.json"
    try:
        nie = set(json.loads(nie_path.read_text())) if nie_path.exists() else set()
    except Exception:
        nie = set()
    first = min(have.columns) if not have.empty else None
    missing = [v for v in want if v not in have.columns and not (v in nie and first is not None and v < first)]
    if refresh:
        missing = sorted(set(missing) | set(want[-2:]))
    nie_neu = set()
    for i in range(0, len(missing), 12):
        chunk = missing[i:i + 12]
        url = ("https://alfred.stlouisfed.org/graph/alfredgraph.csv?id=" + ",".join([series_id] * len(chunk))
               + "&vintage_date=" + ",".join(chunk))
        try:
            df = pd.read_csv(io.BytesIO(_download(url)))
        except Exception:
            # Einzeln versuchen (ein fehlender Datenstand laesst die ganze Anfrage scheitern)
            parts = []
            for v in chunk:
                try:
                    parts.append(pd.read_csv(io.BytesIO(_download(
                        f"https://alfred.stlouisfed.org/graph/alfredgraph.csv?id={series_id}&vintage_date={v}",
                        tries=1))))
                except urllib.error.HTTPError as e:
                    if e.code == 404 and v not in want[-2:]:
                        nie_neu.add(v)
                except Exception:
                    pass
                time.sleep(0.3)
            if not parts:
                # Nur die neuesten gewuenschten Staende betreffen die Aktualitaet; alte Staende, die es bei ALFRED gar nicht
                # gibt (Reihe beginnt spaeter), werden bei jedem Lauf vergeblich angefragt und sind kein Rueckgriff.
                neu = [v for v in chunk if v in want[-2:]]
                if neu:
                    note_fallback(path, "ALFRED-Datenstand " + ",".join(neu))
                continue
            df = parts[0]
            for p in parts[1:]:
                df = df.merge(p, on="observation_date", how="outer")
        df["observation_date"] = pd.to_datetime(df["observation_date"])
        df = df.set_index("observation_date").apply(pd.to_numeric, errors="coerce")
        df.columns = [f"{c.split('_')[-1][:4]}-{c.split('_')[-1][4:6]}-{c.split('_')[-1][6:8]}" for c in df.columns]
        have = df if have.empty else have.drop(columns=[c for c in df.columns if c in have.columns]).join(df, how="outer")
        time.sleep(0.5)
    have = have.reindex(sorted(have.columns), axis=1)
    have.to_csv(path)
    if nie_neu - nie and not have.empty:
        first = min(have.columns)
        _write(nie_path, json.dumps(sorted(nie | {v for v in nie_neu if v < first})).encode())
    # ALFRED benennt einen Datenstand nach dem letzten Veroeffentlichungstag <= Abfragedatum (heute z. B. 2026-11-20
    # statt 2026-11-21). Fehlt ein gewuenschtes Datum, gilt daher der juengste vorhandene Stand davor (nie danach).
    cols = list(have.columns)
    out = {}
    for w in want:
        prev = [c for c in cols if c <= w]
        if prev:
            out[w] = have[w] if w in have.columns else have[prev[-1]]
    return pd.DataFrame(out, index=have.index)


def alfred_staende(hist: pd.DataFrame, want: list[str]) -> pd.DataFrame:
    """Aus der Revisionsgeschichte (Spalten date, realtime_start, realtime_end, value) je Stichtag w die Reihe, wie sie
    an w bekannt war: der Wert, dessen Gueltigkeitszeitraum w enthaelt. Stichtage vor dem ersten Stand bleiben weg."""
    rs, re_ = hist["realtime_start"].values, hist["realtime_end"].values
    out = {}
    for w in want:
        m = (rs <= w) & (re_ >= w)
        if m.any():
            sub = hist.loc[m]
            out[w] = pd.Series(sub["value"].values, index=pd.to_datetime(sub["date"].values))
    df = pd.DataFrame(out)
    return df[~df.index.duplicated(keep="last")].sort_index()


def _alfred_api(series_id: str, vintage_dates: list[pd.Timestamp], refresh: bool) -> pd.DataFrame:
    """Alle Datenstaende einer Reihe in einer Anfragefolge: series/observations mit realtime_start = erster Stichtag
    (bzw. 1998) bis heute liefert jede Beobachtung mit ihrem Gueltigkeitszeitraum. Gespeichert wird die
    Revisionsgeschichte (cache/alfred_api_<ID>.csv); ohne refresh und mit vorhandener Datei kein Abruf."""
    want = [pd.Timestamp(v).strftime("%Y-%m-%d") for v in vintage_dates]
    path = CACHE / f"alfred_api_{series_id}.csv"
    if path.exists() and not refresh:
        hist = pd.read_csv(path, dtype={"date": str, "realtime_start": str, "realtime_end": str})
    elif path.exists() and refresh and path.stat().st_mtime >= LAUF_START:   # in diesem Lauf schon geladen
        hist = pd.read_csv(path, dtype={"date": str, "realtime_start": str, "realtime_end": str})
    else:
        try:
            rows, offset = [], 0
            start = min(want) if want else "1998-01-01"
            while True:
                d = fred_api("series/observations", {"series_id": series_id, "realtime_start": start,
                                                      "realtime_end": "9999-12-31", "limit": 100000, "offset": offset})
                obs = d.get("observations", [])
                rows += obs
                if len(obs) < 100000:
                    break
                offset += len(obs)
            hist = pd.DataFrame(rows, columns=["realtime_start", "realtime_end", "date", "value"])
            if hist.empty:
                raise FredApiError(f"ALFRED {series_id}: keine Werte")
            _write(path, hist.to_csv(index=False).encode())
        except Exception as e:
            if not path.exists():
                raise
            note_fallback(path, e)
            hist = pd.read_csv(path, dtype={"date": str, "realtime_start": str, "realtime_end": str})
    hist = hist.assign(value=pd.to_numeric(hist["value"].replace(".", None), errors="coerce"))
    return alfred_staende(hist, want)
