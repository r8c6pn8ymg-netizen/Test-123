"""Reiter "Makrodaten": lange Historien je Land (nur Anzeige, keine Modelle, keine Prognosen).

Reihen (monatlich, Quartalsreihen bleiben quartalsweise):
  * Inflation      Verbraucherpreise ggü. Vorjahr in %          BIS WS_LONG_CPI (…771)        ab 1914 (je nach Land)
  * Leitzins       Leitzins der Notenbank in %                   BIS WS_CBPOL                   ab 1946 (je nach Land)
  * Realzins       Leitzins minus Inflation                      aus den beiden Reihen oben
  * Renditen       Staatsanleihen 2/5/10/30 J in %               10 J: FRED/OECD, Euroraum EZB; 2/5/30 J: nationale Quellen
  * Arbeitslos     Arbeitslosenquote in %                        FRED (UNRATE, OECD LRHUTTTT…), Euroraum: EZB
Quellen sind dieselben, die das Cockpit schon nutzt. Fehlt eine Reihe, entfaellt sie (wird in "missing" genannt).

Aufruf aus makro_ml/:  python3 makro_daten.py [--cache]   -> output/makro.json
"""
from __future__ import annotations

import io
import math
import sys
import zipfile
from pathlib import Path

import pandas as pd

import data_sources as ds

OUT = Path(__file__).parent / "output"

# id, Anzeige, BIS-Land, OECD-Land
COUNTRIES = [
    ("USD", "USA", "US", "US"),
    ("EUR", "Euroraum", "XM", "EZ"),
    ("JPY", "Japan", "JP", "JP"),
    ("GBP", "Großbritannien", "GB", "GB"),
    ("CHF", "Schweiz", "CH", "CH"),
    ("CAD", "Kanada", "CA", "CA"),
    ("AUD", "Australien", "AU", "AU"),
    ("NZD", "Neuseeland", "NZ", "NZ"),
    ("DEU", "Deutschland (vor dem Euro)", "DE", "DE"),
]

CHARTS = {
    "infl": dict(title="Inflation", unit="% ggü. Vorjahr",
                 note="Verbraucherpreise ggü. Vorjahresmonat. Quelle: BIS (lange Reihen, je nach Land ab 1914)."),
    "rate": dict(title="Leitzins", unit="%",
                 note="Leitzins der Notenbank, Monatsende. Quelle: BIS. Euroraum = EZB-Hauptrefinanzierungssatz; "
                      "Deutschland = Bundesbank bis 1998. Frühe Werte AUD/NZD sind Geldmarktzinsen mit starken Ausschlägen."),
    "real": dict(title="Realzins", unit="%",
                 note="Leitzins minus Inflation im selben Monat (berechnet). Negativ = Zins liegt unter der Inflation."),
    "yld": dict(title="Renditen Staatsanleihen", unit="% · 2 / 5 / 10 / 30 Jahre",
                note="10 J: FRED (USA GS10, sonst OECD IRLTLT01), Euroraum EZB-Langfristzins (ab 1990). "
                     "2/5/30 J: USA FRED (GS2/GS5/GS30), Euroraum EZB-Zinskurve AAA (ab 2004), Japan Finanzministerium, "
                     "Großbritannien Bank of England (Zinskurve, Monatsende), Schweiz SNB, Kanada Bank of Canada (30 J = langfristig), "
                     "Australien RBA (kein 30 J). Neuseeland und Deutschland nur 10 J. Sonst Monatsdurchschnitt."),
    "unr": dict(title="Arbeitslosenquote", unit="%",
                note="Saisonbereinigt. Quelle: FRED (USA: UNRATE; andere: OECD). Euroraum: EZB ab 2000. "
                     "Schweiz und Neuseeland nur quartalsweise."),
}


def monthly_end(s: pd.Series) -> pd.Series:
    """Ein Wert je Monat (letzter), Index = Monatsanfang."""
    s = s.dropna().sort_index()
    return s.groupby(s.index.to_period("M")).last().to_timestamp()


TENORS = (2, 5, 10, 30)


def monthly_mean(s: pd.Series) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce").dropna().sort_index()
    return s.groupby(s.index.to_period("M")).mean().to_timestamp()


def _csv(name: str, url: str, refresh: bool) -> bytes:
    """Wie data_sources._cached, aber mit Browser-Kennung (die Bank of England lehnt die Python-Kennung ab)."""
    import time
    import urllib.request
    path = ds.CACHE / name
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < 20 * 3600:
        return path.read_bytes()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"})
        raw = urllib.request.urlopen(req, timeout=120).read()
        if len(raw) < 50 or raw[:200].lstrip()[:1] in (b"<", b"{"):
            raise ValueError(f"Unerwartete Antwort von {url[:60]}")
        path.with_suffix(".tmp").write_bytes(raw)
        path.with_suffix(".tmp").replace(path)
        return raw
    except Exception:
        if path.exists():  # offline -> letzter Stand
            return path.read_bytes()
        raise


def yields_jp(refresh: bool) -> dict[int, pd.Series]:
    """Finanzministerium Japan: Tageswerte je Laufzeit (Historie + laufender Monat)."""
    base = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/"
    parts = []
    for name, url in (("mof_jgb_all.csv", base + "historical/jgbcme_all.csv"), ("mof_jgb_cur.csv", base + "jgbcme.csv")):
        txt = _csv(name, url, refresh).decode("utf-8-sig", "ignore")  # Fusszeile enthaelt japanische Zeichen
        d = pd.read_csv(io.StringIO(txt), skiprows=1, na_values=["-"])
        d = d[pd.to_datetime(d["Date"], format="%Y/%m/%d", errors="coerce").notna()]
        d.index = pd.to_datetime(d["Date"], format="%Y/%m/%d")
        parts.append(d)
    d = pd.concat(parts)
    d = d[~d.index.duplicated(keep="last")]
    return {t: monthly_mean(d[f"{t}Y"]) for t in TENORS}


def yields_ch(refresh: bool) -> dict[int, pd.Series]:
    """SNB: Kassazinssaetze Bundesobligationen (Monatswerte)."""
    d = pd.read_csv(io.BytesIO(_csv("snb_rendoblim.csv", "https://data.snb.ch/api/cube/rendoblim/data/csv/en", refresh)),
                    sep=";", skiprows=3)
    d["Date"] = pd.to_datetime(d["Date"], format="%Y-%m")
    out = {}
    for t in TENORS:
        x = d[d["D0"] == f"{t}J"].set_index("Date")["Value"]
        out[t] = pd.to_numeric(x, errors="coerce").dropna()
    return out


def yields_ca(refresh: bool) -> dict[int, pd.Series]:
    """Bank of Canada (Valet): Benchmark-Renditen, taeglich."""
    ids = {2: "BD.CDN.2YR.DQ.YLD", 5: "BD.CDN.5YR.DQ.YLD", 10: "BD.CDN.10YR.DQ.YLD", 30: "BD.CDN.LONG.DQ.YLD"}
    raw = _csv("boc_benchmark.csv", "https://www.bankofcanada.ca/valet/observations/" + ",".join(ids.values())
               + "/csv?start_date=1950-01-01", refresh).decode("utf-8-sig")
    body = raw[raw.index('"OBSERVATIONS"') + len('"OBSERVATIONS"'):].strip()
    d = pd.read_csv(io.StringIO(body))
    d.index = pd.to_datetime(d["date"])
    return {t: monthly_mean(d[sid]) for t, sid in ids.items() if sid in d}


def yields_au(refresh: bool) -> dict[int, pd.Series]:
    """RBA Tabelle F2.1 (Monatswerte), Spalten 2/3/5/10 Jahre."""
    raw = _csv("rba_f21.csv", "https://www.rba.gov.au/statistics/tables/csv/f2.1-data.csv", refresh).decode("utf-8-sig", "ignore")
    lines = raw.splitlines()
    titles = lines[1].split(",")
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Series ID")) + 1
    d = pd.read_csv(io.StringIO("\n".join(lines[start:])), header=None, names=range(len(titles)))
    d.index = pd.to_datetime(d[0], format="%d-%b-%Y", errors="coerce")
    d = d[d.index.notna()]
    out = {}
    for t in (2, 5, 10):
        col = next(i for i, ti in enumerate(titles) if ti.strip() == f"Australian Government {t} year bond")
        out[t] = monthly_mean(d[col])
    return out


def yields_gb(refresh: bool) -> dict[int, pd.Series]:
    """Bank of England: nominale Kassazinskurve (Monatsende), Blatt '4. spot curve'."""
    z = zipfile.ZipFile(io.BytesIO(_csv(
        "boe_glc_nominal_month.zip",
        "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/glcnominalmonthedata.zip", refresh)))
    parts = []
    for n in sorted(z.namelist()):
        x = pd.read_excel(io.BytesIO(z.read(n)), sheet_name="4. spot curve", header=None)
        yrs = x.iloc[3, 1:].tolist()
        body = x.iloc[4:].copy()
        body.index = pd.to_datetime(body[0], errors="coerce")
        body = body[body.index.notna()].iloc[:, 1:]
        body.columns = yrs
        parts.append(body)
    d = pd.concat(parts)
    d = d[~d.index.duplicated(keep="last")].sort_index()
    return {t: monthly_end(pd.to_numeric(d[float(t)], errors="coerce")) for t in TENORS if float(t) in d.columns}


def load(refresh: bool) -> tuple[dict, list]:
    data = {k: {} for k in CHARTS}
    missing = []

    def put(chart, cid, fn):
        try:
            s = fn()
            if s is not None and len(s.dropna()) >= 12:
                data[chart][cid] = s.dropna().sort_index()
                return
            missing.append(f"{chart}:{cid}")
        except Exception as e:  # Quelle fehlt -> Reihe entfaellt
            missing.append(f"{chart}:{cid} ({type(e).__name__})")

    for cid, _, bis_cc, oe in COUNTRIES:
        put("infl", cid, lambda: monthly_end(ds.bis("WS_LONG_CPI", f"M.{bis_cc}.771", refresh)))
        put("rate", cid, lambda: monthly_end(ds.bis("WS_CBPOL", f"M.{bis_cc}", refresh)))
        if cid == "EUR":  # EZB-Reihe ist aktuell (OECD-Euroraum endet 01/2026); Euroraum gibt es erst ab 1990/99
            put("yld", f"{cid}_10", lambda: monthly_end(ds.ecb("IRS", "M.U2.L.L40.CI.0000.EUR.N.Z", refresh)))
        else:
            put("yld", f"{cid}_10", lambda: monthly_end(ds.fred("GS10" if cid == "USD" else f"IRLTLT01{oe}M156N", refresh)))
        if cid == "USD":
            put("unr", cid, lambda: monthly_end(ds.fred("UNRATE", refresh)))
        elif cid == "EUR":
            put("unr", cid, lambda: monthly_end(ds.ecb("LFSI", "M.I9.S.UNEHRT.TOTAL0.15_74.T", refresh)))
        elif oe in ("CH", "NZ"):
            put("unr", cid, lambda: ds.fred(f"LRHUTTTT{oe}Q156S", refresh))
        else:
            put("unr", cid, lambda: monthly_end(ds.fred(f"LRHUTTTT{oe}M156S", refresh)))
        if cid in data["infl"] and cid in data["rate"]:
            j = pd.concat([data["rate"][cid], data["infl"][cid]], axis=1, join="inner").dropna()
            if len(j) >= 12:
                data["real"][cid] = j.iloc[:, 0] - j.iloc[:, 1]
    # weitere Laufzeiten (2/5/30 J) aus den nationalen Quellen; 10 J bleibt die lange Reihe oben
    for t in (2, 5, 30):
        put("yld", f"USD_{t}", lambda: monthly_end(ds.fred(f"GS{t}", refresh)))
        put("yld", f"EUR_{t}", lambda: monthly_mean(ds.ecb("YC", f"B.U2.EUR.4F.G_N_A.SV_C_YM.SR_{t}Y", refresh)))
    for cid, fn in (("JPY", yields_jp), ("GBP", yields_gb), ("CHF", yields_ch), ("CAD", yields_ca), ("AUD", yields_au)):
        try:
            got = fn(refresh)
        except Exception as e:
            missing.append(f"yld:{cid} 2/5/30 ({type(e).__name__})")
            continue
        for t in (2, 5, 30):
            if t in got:
                put("yld", f"{cid}_{t}", lambda: got[t])
    return data, missing


def pack(s: pd.Series) -> dict:
    vals = [None if not math.isfinite(v) else round(float(v), 3) for v in s.values]
    return {"d": [d.strftime("%Y-%m") for d in s.index], "v": vals}


def main(refresh: bool = True) -> dict:
    data, missing = load(refresh)
    out = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"),
           "countries": [{"id": c, "label": lab} for c, lab, _, _ in COUNTRIES],
           "charts": {k: dict(CHARTS[k], series={cid: pack(s) for cid, s in data[k].items()}) for k in CHARTS},
           "missing": missing}
    OUT.mkdir(exist_ok=True)
    (OUT / "makro.json").write_text(ds.to_json(out), encoding="utf-8")
    for ch in out["charts"].values():
        rng = ", ".join(f"{c} {s['d'][0][:4]}–{s['d'][-1]}" for c, s in ch["series"].items())
        print(f"{ch['title']:34s} {rng}")
    if missing:
        print("Fehlt:", ", ".join(missing))
    return out


if __name__ == "__main__":
    o = main(refresh="--cache" not in sys.argv)
    sys.exit(1 if o["missing"] else 0)
