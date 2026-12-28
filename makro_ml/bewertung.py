"""Diskontierungsmodelle je Aktie (nur Anzeige und Rechner auf der Seite, nicht in der Rangfolge Kaufen/Verkaufen).

Brutto-Verfahren (Entity, FCFF): Unternehmenswert EV = Barwert der Free Cashflows to the Firm, abgezinst mit dem WACC;
Eigenkapitalwert = EV - Finanzschulden + Kasse + kurzfristige Wertpapiere (nicht betriebsnotwendig) - Anteile Dritter
- Vorzugsaktien; je Aktie durch die Aktienzahl. Einphasig (Gordon), zweiphasig (Wachstum, dann ewige Rente) und
dreiphasig (Wachstum, linearer Uebergang, ewige Rente). Invers-DCF: welches Wachstum bzw. welcher Kapitalkostensatz
ergibt genau den heutigen Kurs. Netto-Verfahren: Dividendendiskontierung (Gordon, zweiphasig, H-Modell nach
Fuller/Hsia 1984) und Residualgewinnmodell (Buchwert + Barwert der Gewinne ueber den Eigenkapitalkosten).

Kapitalkosten: Eigenkapital nach CAPM r_EK = r_f + angepasstes Beta x Marktrisikopraemie (r_f = 10-jaehrige Staatsanleihe der
Kurswaehrung) und alternativ nach Fama-French 5 (aktien_signal); Fremdkapital = Zinsaufwand / Finanzschulden, sonst
r_f + Aufschlag des synthetischen Ratings aus der Zinsdeckung EBIT / Zinsaufwand (Tabelle nach Damodaran);
WACC = EK-Quote x r_EK + FK-Quote x r_FK x (1 - Steuersatz) mit Marktwert des Eigenkapitals und Buchwert der Schulden.

Die gleichen Formeln rechnet der Rechner auf der Seite (cockpit.html, bewRechne) nach; pruefe_cockpit.js vergleicht
beide Ergebnisse."""
from __future__ import annotations

import math

MRP = 5.5            # Marktrisikopraemie % p. a. (Annahme, im Rechner aenderbar; Dimson/Marsh/Staunton: Aktien gegenueber
                     # Anleihen langfristig rund 3-5 %, Deutschland 1900-2010 geometrisch 5,4 %, GuruFocus nimmt 6 %)
G_EWIG = 2.5         # ewiges Wachstum % p. a. (hoechstens r_f)
G_SPANNE = (-5.0, 25.0)   # Wachstum der ersten Phase, % p. a.
N1, N2 = 5, 5        # Jahre Wachstum, Jahre Uebergang (dreiphasig)
H_JAHRE = 5          # H-Modell: halbe Dauer der Phase mit abnehmendem Wachstum (10 Jahre)
G_DIV_SPANNE = (0.0, 15.0)   # Dividendenwachstum der ersten Phase, % p. a.
RI_JAHRE = 10        # Residualgewinn: Eigenkapitalrendite naehert sich in so vielen Jahren den Eigenkapitalkosten
PHASE_WACHSTUM, PHASE_REIFE = 10.0, 3.0   # Faustregel: ueber 10 % dreiphasig, bis 3 % einphasig, dazwischen zweiphasig
KD_SPANNE = (1.0, 15.0)
STEUER_ERSATZ = 25.0
# Synthetisches Rating aus der Zinsdeckung EBIT / Zinsaufwand (Damodaran): (Untergrenze grosse Firmen, Untergrenze
# kleine Firmen, Rating, Aufschlag in %); grosse Firmen = Boersenwert ab 5 Mrd.
RATING = [(8.5, 12.5, "AAA", 0.75), (6.5, 9.5, "AA", 1.25), (5.5, 7.5, "A+", 1.40), (4.25, 6.0, "A", 1.50),
          (3.0, 4.5, "A-", 1.70), (2.5, 4.0, "BBB", 2.50), (2.25, 3.5, "BB+", 3.20), (2.0, 3.0, "BB", 3.65),
          (1.75, 2.5, "B+", 4.50), (1.5, 2.0, "B", 5.65), (1.25, 1.5, "B-", 6.50), (0.8, 1.25, "CCC", 7.50),
          (0.65, 0.8, "CC", 10.0), (0.2, 0.5, "C", 12.0), (-math.inf, -math.inf, "D", 20.0)]


def ok(*v) -> bool:
    return all(x is not None and isinstance(x, (int, float)) and math.isfinite(x) for x in v)


def rating(icr: float | None, gross: bool) -> tuple[str, float] | None:
    if not ok(icr):
        return None
    for lg, lk, r, sp in RATING:
        if icr >= (lg if gross else lk):
            return r, sp
    return "D", 20.0


def wacc(e: float, d: float, ke: float, kd: float, t: float) -> float | None:
    """Alles in % bzw. Mrd.; Schulden negativ oder fehlend zaehlen als 0."""
    if not ok(e, ke, kd, t) or e <= 0:
        return None
    d = max(d, 0.0) if ok(d) else 0.0
    return (e * ke + d * kd * (1 - t / 100)) / (e + d)


def mehrphasen(cf0: float, r: float, g1: float, n1: int, n2: int, ge: float) -> float | None:
    """Barwert eines Zahlungsstroms cf0 (heute, Jahr 0): n1 Jahre Wachstum g1, n2 Jahre linear auf ge, dann ewige
    Rente mit ge. Raten in %. n1 = n2 = 0: Gordon cf0 (1 + ge) / (r - ge)."""
    if not ok(cf0, r, g1, ge) or r <= ge:
        return None
    r, g1, ge = r / 100, g1 / 100, ge / 100
    w, cf = 0.0, cf0
    for j in range(1, n1 + n2 + 1):
        g = g1 if j <= n1 else g1 + (ge - g1) * (j - n1) / n2
        cf *= 1 + g
        w += cf / (1 + r) ** j
    return w + cf * (1 + ge) / (r - ge) / (1 + r) ** (n1 + n2)


def tv_anteil(cf0: float, r: float, g1: float, n1: int, n2: int, ge: float) -> float | None:
    """Anteil der ewigen Rente (Terminal Value) am Barwert in %."""
    ges = mehrphasen(cf0, r, g1, n1, n2, ge)
    if ges is None or ges <= 0:
        return None
    rr, g1_, ge_ = r / 100, g1 / 100, ge / 100
    cf = cf0
    for j in range(1, n1 + n2 + 1):
        cf *= 1 + (g1_ if j <= n1 else g1_ + (ge_ - g1_) * (j - n1) / n2)
    return cf * (1 + ge_) / (rr - ge_) / (1 + rr) ** (n1 + n2) / ges * 100


def je_aktie(ev: float | None, B: dict) -> float | None:
    """Unternehmenswert (Mrd.) -> Eigenkapitalwert je Aktie."""
    if ev is None or not ok(B.get("sh")) or B["sh"] <= 0:
        return None
    eqv = ev - (B.get("debt") or 0) + (B.get("cash") or 0) + (B.get("sec") or 0) - (B.get("nci") or 0) - (B.get("pref") or 0)
    return eqv / B["sh"]


def _bisekt(f, lo: float, hi: float, n: int = 80) -> float | None:
    flo, fhi = f(lo), f(hi)
    if flo is None or fhi is None or flo * fhi > 0:
        return None
    for _ in range(n):
        mid = (lo + hi) / 2
        fm = f(mid)
        if fm is None:
            return None
        if (fm > 0) == (flo > 0):
            lo, flo = mid, fm
        else:
            hi = mid
    return (lo + hi) / 2


def invers_g(px: float, B: dict, fcff0: float, r: float, ge: float) -> float | None:
    """Wachstum der ersten 5 Jahre (dreiphasig), bei dem der DCF-Wert je Aktie genau dem Kurs entspricht."""
    if not ok(px, fcff0, r) or fcff0 <= 0 or r <= ge:
        return None
    def f(g):
        v = je_aktie(mehrphasen(fcff0, r, g, N1, N2, ge), B)
        return None if v is None else v - px
    return _bisekt(f, -50.0, 150.0)


def invers_r(px: float, B: dict, fcff0: float, g1: float, ge: float) -> float | None:
    """Kapitalkostensatz (WACC), bei dem der dreiphasige DCF-Wert mit unserem Wachstum genau dem Kurs entspricht."""
    if not ok(px, fcff0, g1) or fcff0 <= 0:
        return None
    def f(r):
        v = je_aktie(mehrphasen(fcff0, r, g1, N1, N2, ge), B)
        return None if v is None else v - px
    return _bisekt(f, ge + 0.05, 60.0)


def h_modell(d0: float, r: float, gs: float, gl: float, h: float) -> float | None:
    if not ok(d0, r, gs, gl) or r <= gl:
        return None
    r, gs, gl = r / 100, gs / 100, gl / 100
    return d0 * (1 + gl) / (r - gl) + d0 * h * (gs - gl) / (r - gl)


def residualgewinn(bv0: float, roe0: float, ke: float, b: float, n: int = RI_JAHRE) -> float | None:
    """Buchwert + Barwert der Residualgewinne (ROE - ke) x Buchwert Vorjahr; ROE naehert sich in n Jahren linear ke,
    danach kein Residualgewinn mehr (Annahme der Reifephase: Rendite = Kapitalkosten). b = Thesaurierungsquote."""
    if not ok(bv0, roe0, ke, b) or bv0 <= 0:
        return None
    k, roe0 = ke / 100, roe0 / 100
    w, bv = bv0, bv0
    for t in range(1, n + 1):
        roe = roe0 + (k - roe0) * t / n
        w += (roe - k) * bv / (1 + k) ** t
        bv *= 1 + b * roe
    return w


def beta_angepasst(b: float | None) -> float | None:
    """Angepasstes Beta (Blume 1971, wie Bloomberg): 2/3 x historisches Beta + 1/3 x 1 - historische Betas schwanken
    stark und naehern sich langfristig 1 (Mean Reversion)."""
    return 2 / 3 * b + 1 / 3 if ok(b) else None


def phase(g1: float | None) -> str:
    if not ok(g1):
        return "zweiphasig"
    return "dreiphasig" if g1 > PHASE_WACHSTUM else "einphasig" if g1 <= PHASE_REIFE else "zweiphasig"


def _r(v, n=2):
    return None if not ok(v) else round(float(v), n)


def modelle(B: dict) -> dict:
    """B: Eingaben je Firma (siehe aktien_signal.bewertung_eingaben). Ergebnis: Eingaben, Herleitung, Werte je Aktie."""
    px, sh, rf = B.get("px"), B.get("sh"), B.get("rf")
    mcap = px * sh if ok(px, sh) else None
    tax = B["tax"] if ok(B.get("tax")) else STEUER_ERSATZ
    ge = min(G_EWIG, rf) if ok(rf) else G_EWIG
    out: dict = {"ge": ge, "mrp": MRP, "tax": _r(tax, 1), "mcap": _r(mcap, 3)}
    # Fremdkapitalkosten
    icr = B["ebit"] / B["int"] if ok(B.get("ebit"), B.get("int")) and B["int"] > 0 else None
    rt = rating(icr, bool(mcap and mcap >= 5)) if icr is not None else (("AAA", 0.75) if ok(B.get("ebit")) and B["ebit"] > 0
                                                                       and not (B.get("debt") or 0) > 0 else None)
    kd_ist = B.get("kd_ist") if ok(B.get("kd_ist")) and KD_SPANNE[0] <= B["kd_ist"] <= KD_SPANNE[1] else None
    kd_syn = rf + rt[1] if rt and ok(rf) else None
    kd = kd_ist if kd_ist is not None else kd_syn
    out.update(icr=_r(icr, 1), rating=rt[0] if rt else None, spread=rt[1] if rt else None, kd_ist=_r(kd_ist),
               kd_syn=_r(kd_syn), kd=_r(kd))
    # Eigenkapitalkosten
    beta = beta_angepasst(B.get("beta_roh"))
    ke = {"capm": rf + beta * MRP if ok(rf, beta) else None, "ff": B.get("ke_ff") if ok(B.get("ke_ff")) else None}
    if ke["capm"] is not None:
        ke["capm"] = min(max(ke["capm"], rf + 1.0), 30.0)    # mindestens 1 %-Punkt ueber r_f, hoechstens 30 %
    out["ke"] = {k: _r(v) for k, v in ke.items()}
    out["beta"] = _r(beta, 3)
    out["ke_roh"] = _r(rf + B["beta_roh"] * MRP, 2) if ok(rf, B.get("beta_roh")) else None   # mit Roh-Beta (Vergleich)
    out["d_quote"] = _r(B["debt"] / (mcap + B["debt"]) * 100, 1) if ok(mcap, B.get("debt")) and B["debt"] > 0 and mcap > 0 else 0.0
    w = {k: (wacc(mcap, B.get("debt"), v, kd if kd is not None else v, tax) if v is not None and mcap else None)
         for k, v in ke.items()}
    out["wacc"] = {k: _r(v) for k, v in w.items()}
    # FCFF-Basis und Wachstum
    fcff0, g1 = B.get("fcff0"), B.get("g1")
    out.update(fcff0=_r(fcff0, 4), g1=_r(g1, 1), phase=phase(g1))
    fin = bool(B.get("fin"))
    res: dict = {}
    for k, r in w.items():
        if r is None or fin or not ok(fcff0) or fcff0 <= 0 or r <= ge + 0.5:
            res[k] = None
            continue
        g1_ = g1 if ok(g1) else ge
        res[k] = {"ein": _r(je_aktie(mehrphasen(fcff0, r, ge, 0, 0, ge), B)),
                  "zwei": _r(je_aktie(mehrphasen(fcff0, r, g1_, N1 + N2, 0, ge) if N1 + N2 else None, B)),
                  "drei": _r(je_aktie(mehrphasen(fcff0, r, g1_, N1, N2, ge), B)),
                  "tv": _r(tv_anteil(fcff0, r, g1_, N1, N2, ge), 0),
                  "inv_g": _r(invers_g(px, B, fcff0, r, ge), 1), "inv_r": _r(invers_r(px, B, fcff0, g1_, ge), 1)}
    out["fcff"] = res
    # Dividenden und Residualgewinn (Eigenkapitalkosten, Netto-Verfahren)
    d0, pay, roe = B.get("dps"), B.get("payout"), B.get("roe")
    b = 1 - pay / 100 if ok(pay) and 0 <= pay <= 100 else None
    g_d = min(max(B["g_div"], G_DIV_SPANNE[0]), G_DIV_SPANNE[1]) if ok(B.get("g_div")) else None
    out["g_dps"] = _r(g_d, 1)
    ddm, ri = {}, {}
    for k, r in ke.items():
        if r is None:
            ddm[k] = ri[k] = None
            continue
        if ok(d0) and d0 > 0 and r > ge + 0.5:
            gs = g_d if g_d is not None else ge
            ddm[k] = {"gordon": _r(mehrphasen(d0, r, ge, 0, 0, ge)), "zwei": _r(mehrphasen(d0, r, gs, N1 + N2, 0, ge)),
                      "h": _r(h_modell(d0, r, gs, ge, H_JAHRE)),
                      "ke_impl": _r((d0 * (1 + ge / 100) / px + ge / 100) * 100, 1) if ok(px) and px > 0 else None}
        else:
            ddm[k] = None
        ri[k] = _r(residualgewinn(B.get("bv"), roe, r, b if b is not None else 1.0)) if ok(B.get("bv"), roe) else None
    out["ddm"], out["ri"] = ddm, ri
    # Gewinnmultiplikatoren: KGV der letzten 12 Monate und erwartetes KGV (naechste 12 Monate, Analysten)
    pe, fpe = B.get("pe"), B.get("fpe")
    out["kgv"] = {"ttm": _r(pe, 1), "fwd": _r(fpe, 1),
                  "eps_g": _r((pe / fpe - 1) * 100, 1) if ok(pe, fpe) and pe > 0 and fpe > 0 else None}
    return out
