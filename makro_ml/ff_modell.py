"""Fama-French-Faktormodelle je Aktie und DCF mit den daraus abgeleiteten Eigenkapitalkosten.

Quelle der Faktoren: Kenneth R. French Data Library (Dartmouth), Monatswerte in Prozent:
  - USA: Fama/French 5 Faktoren (2x3) ab 07/1963 (Mkt-RF, SMB, HML, RMW, CMA, RF)
  - Europa, Japan, Asien-Pazifik ohne Japan: 5 Faktoren ab 07/1990, in US-Dollar
Die Faktoren erscheinen mit rund zwei Monaten Verzug; der juengste Monat der Regression ist deshalb der juengste
veroeffentlichte Faktormonat.

Je Aktie und Monat t (zeitpunktgenau, nur Renditen bis einschliesslich t):
  - Zeitreihen-Regression der Ueberrendite (Aktie minus risikoloser Zins) ueber die letzten FENSTER Monate
    (mindestens MIN_MONATE) auf CAPM (Markt), FF3 (Markt, Groesse, Wert) und FF5 (+ Profitabilitaet, Investition).
  - Ergebnisse: Bestimmtheitsmass R² je Modell (wie viel der Schwankung das Modell erklaert), Faktorladungen (Betas)
    und Alpha des FF5-Modells mit t-Wert (unerklaerte Rendite; ein |t| ueber 2 erwartet man bei 5 % der Aktien
    auch rein zufaellig).
  - Erwartete Rendite laut Faktormodell (Eigenkapitalkosten): risikoloser Zins + Summe(Beta x langfristige
    Faktorpraemie). Die Praemie ist der Mittelwert des Faktors von Beginn der Reihe bis t (nur Vergangenheit),
    die Kosten werden auf KE_MIN..KE_MAX begrenzt (einzelne Betas sind unsicher).
Aktien ausserhalb der USA: Kursrendite in US-Dollar umgerechnet (FRED-Wechselkurse), regionale Faktoren in US-Dollar.
Ohne Wechselkurs (z. B. Polen) bleibt das Faktormodell leer.
"""
from __future__ import annotations

import io
import time
import zipfile

import numpy as np
import pandas as pd

import data_sources as ds

BASIS = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
DATEIEN = {"us": "F-F_Research_Data_5_Factors_2x3_CSV.zip", "europa": "Europe_5_Factors_CSV.zip",
           "japan": "Japan_5_Factors_CSV.zip", "asien": "Asia_Pacific_ex_Japan_5_Factors_CSV.zip"}
FAKTOREN = ["Mkt-RF", "SMB", "HML", "RMW", "CMA"]
MODELLE = {"capm": FAKTOREN[:1], "ff3": FAKTOREN[:3], "ff5": FAKTOREN}
FENSTER = 60
MIN_MONATE = 36
KE_MIN, KE_MAX = 0.05, 0.20          # Eigenkapitalkosten p. a. (Grenzen gegen Ausreisser einzelner Betas)
CACHE_STUNDEN = 7 * 24               # Faktoren erscheinen monatlich

# Boersenendung -> (Region, Waehrung, FRED-Reihe, True = Reihe in US-$ je Fremdwaehrung)
EURO = ("europa", "EUR", "DEXUSEU", True)
ENDUNG = {"DE": EURO, "PA": EURO, "MI": EURO, "MC": EURO, "AS": EURO, "HE": EURO, "BR": EURO, "VI": EURO, "LS": EURO,
          "IR": EURO, "AT": EURO, "L": ("europa", "GBP", "DEXUSUK", True), "SW": ("europa", "CHF", "DEXSZUS", False),
          "ST": ("europa", "SEK", "DEXSDUS", False), "CO": ("europa", "DKK", "DEXDNUS", False),
          "OL": ("europa", "NOK", "DEXNOUS", False), "T": ("japan", "JPY", "DEXJPUS", False),
          "HK": ("asien", "HKD", "DEXHKUS", False)}


def region(ticker: str, us: bool) -> tuple | None:
    if us:
        return ("us", "USD", None, True)
    return ENDUNG.get(ticker.rsplit(".", 1)[-1]) if "." in ticker else None


def _lesen(raw: bytes, kopf_mit: str = "Mkt-RF") -> pd.DataFrame:
    """Monatsblock der French-CSV (erste Tabelle, JJJJMM-Zeilen) -> Anteile (nicht Prozent), Index Monat.
    Bei Portfolio-Dateien ist der erste Block der wertgewichtete (Average Value Weighted Returns -- Monthly)."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    zeilen = z.read(z.namelist()[0]).decode("latin1").splitlines()
    kopf, daten = None, []
    for z_ in zeilen:
        teile = [t.strip() for t in z_.split(",")]
        if kopf is None:
            if (kopf_mit in teile) if kopf_mit else (len(teile) > 2 and teile[0] == "" and teile[1]):
                kopf = teile
            continue
        if not teile[0]:
            if daten:
                break
            continue
        if len(teile[0]) != 6 or not teile[0].isdigit():
            break                                     # Ende des Monatsblocks (danach Jahreswerte)
        daten.append(teile)
    if kopf is None or not daten:
        raise ValueError("French-Datei: kein Monatsblock gefunden")
    df = pd.DataFrame([d[1:len(kopf)] for d in daten], columns=[k.strip() for k in kopf[1:]], dtype=float)
    df.index = pd.PeriodIndex([d[0][:4] + "-" + d[0][4:] for d in daten], freq="M")
    df = df.where(df > -99.0) / 100
    return df.dropna()


def _datei(datei: str, refresh: bool, kopf_mit: str = "Mkt-RF") -> pd.DataFrame:
    """Eine Datei der French Data Library (Zwischenspeicher CACHE_STUNDEN, bei Ausfall gespeicherter Stand)."""
    pfad = ds.CACHE / f"ff_{datei}"
    frisch = pfad.exists() and time.time() - pfad.stat().st_mtime < CACHE_STUNDEN * 3600
    if not frisch or refresh:
        try:
            import urllib.request
            req = urllib.request.Request(BASIS + datei, headers={"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"})
            raw = urllib.request.urlopen(req, timeout=60).read()
            _lesen(raw, kopf_mit)                      # pruefen, bevor der alte Stand ersetzt wird
            pfad.write_bytes(raw)
        except Exception as e:
            if not pfad.exists():
                raise
            ds.note_fallback(pfad, e)
    return _lesen(pfad.read_bytes(), kopf_mit)


def faktoren(reg: str, refresh: bool = False) -> pd.DataFrame:
    """Monatsfaktoren einer Region."""
    return _datei(DATEIEN[reg], refresh)


TESTPORTFOLIOS = {"groesse_bewertung": ("25_Portfolios_5x5_CSV.zip", "25 Portfolios nach Größe × Buchwert/Kurs"),
                  "profit_invest": ("25_Portfolios_OP_INV_5x5_CSV.zip", "25 Portfolios nach Profitabilität × Investition"),
                  "branchen": ("49_Industry_Portfolios_CSV.zip", "49 Branchen-Portfolios")}


def grs(alpha: np.ndarray, resid: np.ndarray, fx: np.ndarray) -> tuple[float, float]:
    """Gibbons-Ross-Shanken-Test (1989): sind alle Alphas zugleich null? Rueckgabe (F-Wert, p-Wert)."""
    from scipy.stats import f as fdist
    T, N = resid.shape
    L = fx.shape[1]
    sig = resid.T @ resid / (T - L - 1)
    mu = fx.mean(axis=0)
    om = np.atleast_2d(np.cov(fx, rowvar=False, ddof=1))
    stat = (T / N) * ((T - N - L) / (T - L - 1)) * float(alpha @ np.linalg.solve(sig, alpha)) / (1 + float(mu @ np.linalg.solve(om, mu)))
    return stat, float(1 - fdist.cdf(stat, N, T - N - L))


def modelltest(ports: pd.DataFrame, f: pd.DataFrame) -> dict:
    """Je Modell ueber den ganzen Zeitraum: mittleres R², mittleres |Alpha| p. a., Zahl der Alphas mit |t| > 2, GRS.
    Zusaetzlich: A|a|/A|r - Mittel| nach Fama/French (2015)."""
    d = ports.join(f, how="inner").dropna()
    ex = d[ports.columns].sub(d["RF"], axis=0).to_numpy()
    T = len(d)
    out = {"von": str(d.index[0]), "bis": str(d.index[-1]), "monate": T, "portfolios": ports.shape[1]}
    mittel = ex.mean(axis=0)
    for name, fk in MODELLE.items():
        X = np.column_stack([np.ones(T), d[fk].to_numpy()])
        b, *_ = np.linalg.lstsq(X, ex, rcond=None)
        res = ex - X @ b
        sig2 = (res ** 2).sum(axis=0) / (T - X.shape[1])
        se_a = np.sqrt(sig2 * np.linalg.inv(X.T @ X)[0, 0])
        r2 = 1 - (res ** 2).sum(axis=0) / ((ex - mittel) ** 2).sum(axis=0)
        a = b[0]
        stat, p = grs(a, res, d[fk].to_numpy())
        out[name] = {"r2": round(float(r2.mean()), 3), "alpha_abs_pa": round(float(np.abs(a).mean() * 1200), 2),
                     "alpha_sig": int((np.abs(a / se_a) > 2).sum()),
                     # Fama/French (2015): A|a| / A|r - Mittel r| - Anteil der Streuung der mittleren Renditen,
                     # den das Modell NICHT erklaert (0 = alles erklaert, 1 = nichts)
                     "unerklaert": round(float(np.abs(a).mean() / np.abs(mittel - mittel.mean()).mean()), 2),
                     "grs_f": round(stat, 2), "grs_p": round(p, 4)}
    return out


def portfolio_tests(refresh: bool = False) -> dict:
    """Test von CAPM, FF3 und FF5 an den Testportfolios von French (alle US-Aktien inkl. spaeter verschwundener -
    ohne Survivorship Bias), ganzer Zeitraum und je Haelfte (bis/ab 1990)."""
    f = faktoren("us", refresh)
    out = {}
    for key, (datei, text) in TESTPORTFOLIOS.items():
        p = _datei(datei, refresh, kopf_mit="")
        p = p[[c for c in p.columns if p[c].notna().all()]]
        teile = {"gesamt": p, "bis_1990": p[p.index <= pd.Period("1990-12", "M")], "ab_1991": p[p.index >= pd.Period("1991-01", "M")]}
        out[key] = {"text": text, **{k: modelltest(v, f) for k, v in teile.items() if len(v) > 120}}
    return out


_FX: dict[str, pd.Series] = {}


def fx_monat(reihe: str, usd_je_fremd: bool) -> pd.Series:
    """US-$ je Einheit der Fremdwaehrung, Monatsende."""
    if reihe not in _FX:
        s = ds.fred(reihe, False)
        s = s.groupby(s.index.to_period("M")).last()
        _FX[reihe] = s if usd_je_fremd else 1 / s
    return _FX[reihe]


def regression(r: pd.Series, f: pd.DataFrame, fenster: int = FENSTER, min_monate: int = MIN_MONATE) -> pd.DataFrame:
    """Rollende Regressionen (Ende = jeder Monat von r) der Ueberrendite auf CAPM, FF3, FF5 - vektorisiert ueber
    gleitende Summen. r: Monatsrendite der Aktie (Anteil, US-$), f: Faktoren derselben Region. Fehlende Monate
    zaehlen nicht (es muessen mindestens min_monate im Fenster vorhanden sein)."""
    idx = r.index.union(f.index).sort_values()
    rr, ff = r.reindex(idx), f.reindex(idx)
    y = (rr - ff["RF"]).to_numpy()
    ok = ~np.isnan(y) & ff[FAKTOREN].notna().all(axis=1).to_numpy()
    w = ok.astype(float)
    y0 = np.where(ok, y, 0.0)
    X = np.column_stack([np.ones(len(idx))] + [np.where(ok, ff[k].to_numpy(), 0.0) for k in FAKTOREN])

    def roll(a: np.ndarray) -> np.ndarray:           # gleitende Summe ueber 'fenster' Zeilen (erste Achse)
        c = np.cumsum(a, axis=0)
        c[fenster:] = c[fenster:] - c[:-fenster]
        return c

    n = roll(w)
    XtX = roll(np.einsum("ti,tj->tij", X * w[:, None], X))
    Xty = roll(X * (w * y0)[:, None])
    yy, ys = roll(w * y0 * y0), roll(w * y0)
    sst = yy - ys ** 2 / np.where(n > 0, n, 1)
    out = pd.DataFrame(index=idx)
    gut = n >= min_monate
    for name, fk in MODELLE.items():
        sp = [0] + [1 + FAKTOREN.index(k) for k in fk]
        A = XtX[:, sp][:, :, sp]
        b = np.full((len(idx), len(sp)), np.nan)
        det_ok = gut & (np.abs(np.linalg.det(A)) > 1e-14)
        if det_ok.any():
            b[det_ok] = np.linalg.solve(A[det_ok], Xty[det_ok][:, sp][..., None])[..., 0]
        ssr = yy - np.einsum("ti,ti->t", np.nan_to_num(b), Xty[:, sp])
        r2 = np.where(det_ok & (sst > 0), 1 - ssr / np.where(sst > 0, sst, 1), np.nan)
        k = len(sp)
        out[f"r2_{name}"] = r2
        out[f"r2a_{name}"] = 1 - (1 - r2) * (n - 1) / np.where(n - k > 0, n - k, np.nan)
        if name == "ff5":
            sig2 = ssr / np.where(n - k > 0, n - k, np.nan)
            dg = np.full((len(idx), k), np.nan)          # Diagonale von (X'X)^-1 -> Standardfehler je Koeffizient
            if det_ok.any():
                dg[det_ok] = np.diagonal(np.linalg.inv(A[det_ok]), axis1=1, axis2=2)
            out["alpha"] = b[:, 0]
            out["alpha_t"] = b[:, 0] / np.sqrt(sig2 * dg[:, 0])
            for j, fk_ in enumerate(FAKTOREN):
                out[f"b_{fk_}"] = b[:, 1 + j]
                out[f"t_{fk_}"] = b[:, 1 + j] / np.sqrt(sig2 * dg[:, 1 + j])
        if name == "capm":
            out["beta_capm"] = b[:, 1]
    out["n"] = n
    # Zerlegung im selben Fenster: mittlere Ueberrendite = Alpha + Summe(Beta x mittlerer Faktorwert) (exakt bei OLS)
    nn = np.where(n > 0, n, np.nan)
    out["mittel_y"] = ys / nn
    xm = roll(X * w[:, None])
    for j, fk_ in enumerate(FAKTOREN):
        out[f"mittel_{fk_}"] = xm[:, 1 + j] / nn
    return out.reindex(r.index)


def praemien(f: pd.DataFrame) -> pd.DataFrame:
    """Langfristige Faktorpraemie je Monat: Mittel der Monatswerte von Beginn bis einschliesslich diesem Monat."""
    return f[FAKTOREN].expanding().mean()


def eigenkapitalkosten(reg: pd.DataFrame, f: pd.DataFrame) -> pd.Series:
    """Erwartete Rendite p. a. laut FF5: risikoloser Zins (aktueller Monat x 12) + Summe(Beta x Praemie) x 12."""
    pr = praemien(f).reindex(reg.index).ffill()
    rf = f["RF"].reindex(reg.index).ffill() * 12
    ke = rf + sum(reg[f"b_{k}"] * pr[k] for k in FAKTOREN) * 12
    return ke.clip(KE_MIN, KE_MAX).where(reg["b_Mkt-RF"].notna())


DCF_JAHRE1, DCF_JAHRE2 = 5, 5         # 5 Jahre Wachstum, 5 Jahre Uebergang, dann ewige Rente
G_MIN, G_MAX, G_EWIG = -0.05, 0.15, 0.025


def dcf_wert(fcf_je_aktie: float, wachstum: float, ke: float) -> float | None:
    """Wert je Aktie aus Free Cashflow je Aktie (Durchschnitt der letzten bis zu 3 Jahre): Wachstum g1 (begrenzt auf
    G_MIN..G_MAX) fuer DCF_JAHRE1 Jahre, dann linear auf G_EWIG, danach ewige Rente; abgezinst mit ke."""
    if not (fcf_je_aktie > 0) or not np.isfinite(ke) or ke <= G_EWIG:
        return None
    g1 = float(np.clip(wachstum if np.isfinite(wachstum) else G_EWIG, G_MIN, G_MAX))
    wert, cf = 0.0, fcf_je_aktie
    for j in range(1, DCF_JAHRE1 + DCF_JAHRE2 + 1):
        g = g1 if j <= DCF_JAHRE1 else g1 + (G_EWIG - g1) * (j - DCF_JAHRE1) / DCF_JAHRE2
        cf *= 1 + g
        wert += cf / (1 + ke) ** j
    wert += cf * (1 + G_EWIG) / (ke - G_EWIG) / (1 + ke) ** (DCF_JAHRE1 + DCF_JAHRE2)
    return wert


def dcf_wert_vec(fcf_je_aktie: np.ndarray, wachstum: np.ndarray, ke: np.ndarray) -> np.ndarray:
    """dcf_wert fuer ganze Reihen (gleiche Rechnung, NaN wo nicht rechenbar)."""
    fcf = np.asarray(fcf_je_aktie, float)
    ke = np.asarray(ke, float)
    g1 = np.clip(np.where(np.isfinite(wachstum), wachstum, G_EWIG), G_MIN, G_MAX)
    ok = (fcf > 0) & np.isfinite(ke) & (ke > G_EWIG)
    wert, cf = np.zeros_like(fcf), np.where(ok, fcf, 0.0)
    for j in range(1, DCF_JAHRE1 + DCF_JAHRE2 + 1):
        g = g1 if j <= DCF_JAHRE1 else g1 + (G_EWIG - g1) * (j - DCF_JAHRE1) / DCF_JAHRE2
        cf = cf * (1 + g)
        wert = wert + cf / (1 + np.where(ok, ke, 1.0)) ** j
    kk = np.where(ok, ke, 1.0)
    wert = wert + cf * (1 + G_EWIG) / (kk - G_EWIG) / (1 + kk) ** (DCF_JAHRE1 + DCF_JAHRE2)
    return np.where(ok, wert, np.nan)
