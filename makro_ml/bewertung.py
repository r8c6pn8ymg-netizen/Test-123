"""Diskontierungsmodelle je Aktie (nur Anzeige und Rechner auf der Seite, nicht in der Rangfolge Kaufen/Verkaufen).

Brutto-Verfahren (Entity, FCFF): Unternehmenswert EV = Barwert der Free Cashflows to the Firm, abgezinst mit dem WACC;
Eigenkapitalwert = EV - Finanzschulden - Leasingverbindlichkeiten - Pensionsunterdeckung nach Steuern + Kasse
+ kurzfristige Wertpapiere - Anteile Dritter - Vorzugsaktien; je Aktie durch die Aktienzahl.
Jahresplanung: NOPAT waechst n1 Jahre mit g1, dann n2 Jahre linear auf das ewige Wachstum ge; FCFF = NOPAT x
(1 - Reinvestitionsquote). Die Quote bleibt in der Wachstumsphase auf dem Wert der letzten Jahre und naehert sich im
Uebergang der Reife-Quote ge / WACC (Reifephase: neues Kapital verdient nur noch die Kapitalkosten, RONIC = WACC,
Wachstum schafft keinen Wert mehr - Annahme der Terminal-Phase im DVFA-Handout); ewige Rente = NOPAT x (1 + ge) x
(1 - ge / WACC) / (WACC - ge). Einphasig (Gordon): heutiger FCFF waechst ewig mit ge. Invers-DCF: welches Wachstum
bzw. welcher Kapitalkostensatz ergibt genau den heutigen Kurs. Netto-Verfahren: Dividendendiskontierung (Gordon,
zweiphasig, H-Modell nach Fuller/Hsia 1984) und Residualgewinnmodell.

Kapitalkosten (in der Waehrung der Zahlen): risikoloser Zins r_f = 10-jaehrige Staatsanleihe; Marktrisikopraemie je
Markt aus den Kursen selbst gerechnet (aktien_signal.marktpraemien, Invers-DCF auf den Index), sonst MRP.
Hauptrechnung Fama-French 5: r_EK = r_f + Markt-Beta x Marktpraemie + Summe der uebrigen vier Faktorladungen x
langfristige Faktorpraemie der Region. Vergleich CAPM: r_f + Branchen-Beta x Marktpraemie (Branchen-Beta = Median der
um die Verschuldung bereinigten Betas der Branche, mit der Verschuldung der Firma wieder angepasst, Hamada).
Fremdkapital = Zinsaufwand / Finanzschulden, sonst r_f + Aufschlag des synthetischen Ratings aus der Zinsdeckung.
WACC mit Marktwert des Eigenkapitals und Schulden inkl. Leasing und Pensionen. Bei Leasing als Schuld wird der
Zinsanteil der Leasingrate (Leasing x r_FK) nach Steuern dem NOPAT zugeschlagen.

Die gleichen Formeln rechnet der Rechner auf der Seite (cockpit.html, bewRechne) nach; pruefe_cockpit.js vergleicht
beide Ergebnisse."""
from __future__ import annotations

import math

MRP = 5.5            # Ersatz-Marktrisikopraemie % p. a., wenn die Praemie des Markts nicht rechenbar ist (Dimson/Marsh/
                     # Staunton: Aktien gegenueber Anleihen langfristig rund 3-5 %, Deutschland 1900-2010 5,4 %)
ERP_SPANNE = (2.0, 10.0)  # selbst gerechnete Marktpraemie ausserhalb -> Ersatzwert MRP
G_EWIG = 2.5         # ewiges Wachstum % p. a. (hoechstens r_f)
G_SPANNE = (-5.0, 25.0)   # Wachstum der ersten Phase, % p. a.
N1, N2 = 5, 5        # Jahre Wachstum, Jahre Uebergang (dreiphasig)
H_JAHRE = 5          # H-Modell: halbe Dauer der Phase mit abnehmendem Wachstum (10 Jahre)
G_DIV_SPANNE = (0.0, 15.0)   # Dividendenwachstum der ersten Phase, % p. a.
RI_JAHRE = 10        # Residualgewinn: Eigenkapitalrendite naehert sich in so vielen Jahren den Eigenkapitalkosten
PHASE_WACHSTUM, PHASE_REIFE = 10.0, 3.0   # Faustregel: ueber 10 % dreiphasig, bis 3 % einphasig, dazwischen zweiphasig
KD_SPANNE = (1.0, 15.0)
STEUER_ERSATZ = 25.0
FF_FAKTOREN = ["Mkt-RF", "SMB", "HML", "RMW", "CMA"]   # Reihenfolge wie ff_modell.FAKTOREN und ff_lam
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


def planung(nopat0: float, rr0: float, r: float, g1: float, n1: int, n2: int, ge: float) -> dict | None:
    """Jahresplanung (Raten und Quote in %): je Jahr Wachstum, NOPAT, Reinvestitionsquote, FCFF, Abzinsungsfaktor,
    Barwert; dazu ewige Rente (Wert am Ende von Jahr n1 + n2 und Barwert) und Summe = Unternehmenswert."""
    if not ok(nopat0, rr0, r, g1, ge) or r <= ge:
        return None
    rT = ge / r * 100                                    # Reife-Reinvestitionsquote (RONIC = WACC)
    a, e, k = g1 / 100, ge / 100, r / 100
    nop, rows, w = nopat0, [], 0.0
    for j in range(1, n1 + n2 + 1):
        g = a if j <= n1 else a + (e - a) * (j - n1) / n2
        q = rr0 if j <= n1 else rr0 + (rT - rr0) * (j - n1) / n2
        nop *= 1 + g
        f = nop * (1 - q / 100)
        df = 1 / (1 + k) ** j
        w += f * df
        rows.append({"j": j, "g": g * 100, "nopat": nop, "rr": q, "fcff": f, "df": df, "pv": f * df})
    tv = nop * (1 + e) * (1 - rT / 100) / (k - e)
    tv_pv = tv / (1 + k) ** (n1 + n2)
    return {"rows": rows, "tv": tv, "tv_pv": tv_pv, "rr_T": rT, "ev": w + tv_pv}


def wert_ev(art: str, nopat0: float, rr0: float, r: float, g1: float, ge: float, n1: int = N1, n2: int = N2) -> float | None:
    """Unternehmenswert: 'ein' Gordon auf den heutigen FCFF, 'zwei' n1 + n2 Jahre g1, 'drei' g1, Uebergang, Rente."""
    if art == "ein":
        return mehrphasen(nopat0 * (1 - rr0 / 100), r, ge, 0, 0, ge) if ok(nopat0, rr0) else None
    p = planung(nopat0, rr0, r, g1, n1 + n2, 0, ge) if art == "zwei" else planung(nopat0, rr0, r, g1, n1, n2, ge)
    return p["ev"] if p else None


def schulden(B: dict, mit: bool = True) -> float:
    """Schuldenaehnliche Posten (Mrd.): Finanzschulden + (mit=True) Leasing + Pensionsunterdeckung nach Steuern."""
    d = B.get("debt") or 0.0
    if mit:
        t = B["tax"] if ok(B.get("tax")) else STEUER_ERSATZ
        d += (B.get("lease") or 0.0) + (B.get("pens") or 0.0) * (1 - t / 100)
    return d


def je_aktie(ev: float | None, B: dict, mit: bool = True) -> float | None:
    """Unternehmenswert (Mrd.) -> Eigenkapitalwert je Aktie."""
    if ev is None or not ok(B.get("sh")) or B["sh"] <= 0:
        return None
    eqv = ev - schulden(B, mit) + (B.get("cash") or 0) + (B.get("sec") or 0) - (B.get("nci") or 0) - (B.get("pref") or 0)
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


def invers_g(px: float, B: dict, nopat0: float, rr0: float, r: float, ge: float, mit: bool = True) -> float | None:
    """Wachstum der ersten 5 Jahre (dreiphasig), bei dem der DCF-Wert je Aktie genau dem Kurs entspricht."""
    if not ok(px, nopat0, rr0, r) or r <= ge:
        return None
    def f(g):
        v = je_aktie(wert_ev("drei", nopat0, rr0, r, g, ge), B, mit)
        return None if v is None else v - px
    return _bisekt(f, -50.0, 150.0)


def invers_r(px: float, B: dict, nopat0: float, rr0: float, g1: float, ge: float, mit: bool = True) -> float | None:
    """Kapitalkostensatz (WACC), bei dem der dreiphasige DCF-Wert mit unserem Wachstum genau dem Kurs entspricht."""
    if not ok(px, nopat0, rr0, g1):
        return None
    def f(r):
        v = je_aktie(wert_ev("drei", nopat0, rr0, r, g1, ge), B, mit)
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


def beta_unlevered(b: float, d: float, e: float, t: float) -> float | None:
    """Hamada: Beta ohne Verschuldung = Beta / (1 + (1 - Steuer) x Schulden / Eigenkapital zu Marktwerten)."""
    if not ok(b, d, e, t) or e <= 0:
        return None
    return b / (1 + (1 - t / 100) * max(d, 0.0) / e)


def beta_relevered(bu: float, d: float, e: float, t: float) -> float | None:
    if not ok(bu, d, e, t) or e <= 0:
        return None
    return bu * (1 + (1 - t / 100) * max(d, 0.0) / e)


FF_T_MIN = 2.0              # uebrige Faktoren zaehlen nur mit belastbarer Ladung (|t| >= 2)
FF_PRAEMIE_ANTEIL = 0.5     # ... und mit der halben historischen Praemie (nach Veroeffentlichung etwa halb so gross,
                            # McLean/Pontiff 2016); die Marktpraemie zaehlt voll


def ke_ff(rf: float, erp: float, b: dict | None, lam: list | None, t: dict | None = None,
          t_min: float = FF_T_MIN, anteil: float = FF_PRAEMIE_ANTEIL) -> tuple[float | None, float | None, dict]:
    """Fama-French 5 in der Waehrung der Zahlen: r_f + Markt-Beta x Marktpraemie + uebrige Faktoren
    (Ladung x Praemie x anteil, nur Ladungen mit |t| >= t_min; ohne t-Werte zaehlen alle).
    Rueckgabe (r_EK begrenzt auf r_f + 1 bis 30 %, Beitrag der uebrigen Faktoren in %-Punkten,
    {Faktor: Beitrag oder None = nicht belastbar, nicht gezaehlt})."""
    if not ok(rf, erp) or not b or not lam or not ok(b.get("Mkt-RF")):
        return None, None, {}
    teile = {}
    for i, k in enumerate(FF_FAKTOREN):
        if i == 0 or not ok(b.get(k), lam[i]):
            continue
        tk = (t or {}).get(k)
        teile[k] = b[k] * lam[i] * anteil if t is None or (ok(tk) and abs(tk) >= t_min) else None
    sonst = sum(v for v in teile.values() if v is not None)
    return min(max(rf + b["Mkt-RF"] * erp + sonst, rf + 1.0), 30.0), sonst, teile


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
    erp = B["erp"] if ok(B.get("erp")) and ERP_SPANNE[0] <= B["erp"] <= ERP_SPANNE[1] else MRP
    out: dict = {"ge": ge, "mrp": _r(erp), "erp_quelle": B.get("erp_markt") if erp == B.get("erp") else None,
                 "tax": _r(tax, 1), "mcap": _r(mcap, 3)}
    # Schulden inkl. Leasing und Pensionen
    D = schulden(B, True)
    out.update(debt_mit=_r(D, 3), lease=_r(B.get("lease"), 3), pens=_r(B.get("pens"), 3),
               pens_nst=_r((B.get("pens") or 0) * (1 - tax / 100), 3) if ok(B.get("pens")) else None)
    # Fremdkapitalkosten
    icr = B["ebit"] / B["int"] if ok(B.get("ebit"), B.get("int")) and B["int"] > 0 else None
    rt = rating(icr, bool(mcap and mcap >= 5)) if icr is not None else (("AAA", 0.75) if ok(B.get("ebit")) and B["ebit"] > 0
                                                                       and not (B.get("debt") or 0) > 0 else None)
    kd_ist = B.get("kd_ist") if ok(B.get("kd_ist")) and KD_SPANNE[0] <= B["kd_ist"] <= KD_SPANNE[1] else None
    kd_syn = rf + rt[1] if rt and ok(rf) else None
    kd = kd_ist if kd_ist is not None else kd_syn
    out.update(icr=_r(icr, 1), rating=rt[0] if rt else None, spread=rt[1] if rt else None, kd_ist=_r(kd_ist),
               kd_syn=_r(kd_syn), kd=_r(kd))
    # Eigenkapitalkosten: Fama-French 5 (Haupt) und CAPM mit Branchen-Beta (Vergleich)
    kff, sonst, teile = ke_ff(rf, erp, B.get("ff_b"), B.get("ff_lam"), B.get("ff_t"))
    beta_b = B.get("beta_branche") if ok(B.get("beta_branche")) else beta_angepasst(B.get("beta_roh"))
    kc = min(max(rf + beta_b * erp, rf + 1.0), 30.0) if ok(rf, beta_b) else None
    ke = {"ff": kff, "capm": kc}
    out["ke"] = {k: _r(v) for k, v in ke.items()}
    out.update(ff_sonst=_r(sonst), ff_teile={k: _r(v) for k, v in teile.items()}, b_mkt=_r((B.get("ff_b") or {}).get("Mkt-RF"), 3), beta=_r(beta_b, 3),
               beta_quelle="branche" if ok(B.get("beta_branche")) else "aktie",
               beta_blume=_r(beta_angepasst(B.get("beta_roh")), 3))
    out["d_quote"] = _r(D / (mcap + D) * 100, 1) if ok(mcap) and D > 0 and mcap > 0 else 0.0
    w = {k: (wacc(mcap, D, v, kd if kd is not None else v, tax) if v is not None and mcap else None) for k, v in ke.items()}
    out["wacc"] = {k: _r(v) for k, v in w.items()}
    # Bewertungsbasis: NOPAT (bei Leasing als Schuld + Zinsanteil der Leasingrate nach Steuern), Reinvestitionsquote
    nop, rr, g1 = B.get("nopat"), B.get("rr"), B.get("g1")
    kd_l = kd if kd is not None else None
    zus = (B.get("lease") or 0) * (kd_l / 100) * (1 - tax / 100) if ok(kd_l) and (B.get("lease") or 0) > 0 else 0.0
    nop_m = nop + zus if ok(nop) else None
    out.update(nopat_mit=_r(nop_m, 4), lease_zins=_r(zus, 4), rr=_r(rr, 2),
               fcff0=_r(nop_m * (1 - rr / 100), 4) if ok(nop_m, rr) else None, g1=_r(g1, 1), phase=phase(g1))
    fin = bool(B.get("fin"))
    res: dict = {}
    for k, r in w.items():
        if r is None or fin or not ok(nop_m, rr) or nop_m * (1 - rr / 100) <= 0 or r <= ge + 0.5:
            res[k] = None
            continue
        g1_ = g1 if ok(g1) else ge
        p3 = planung(nop_m, rr, r, g1_, N1, N2, ge)
        res[k] = {"ein": _r(je_aktie(wert_ev("ein", nop_m, rr, r, g1_, ge), B)),
                  "zwei": _r(je_aktie(wert_ev("zwei", nop_m, rr, r, g1_, ge), B)),
                  "drei": _r(je_aktie(p3["ev"], B)) if p3 else None,
                  "drei_ohne": _r(je_aktie(wert_ev("drei", nop, rr, r, g1_, ge), B, False)) if ok(nop) else None,
                  "tv": _r(p3["tv_pv"] / p3["ev"] * 100, 0) if p3 and p3["ev"] > 0 else None,
                  "inv_g": _r(invers_g(px, B, nop_m, rr, r, ge), 1), "inv_r": _r(invers_r(px, B, nop_m, rr, g1_, ge), 1)}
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


PRAEMIE_JAHRE = (1, 9)   # Marktpraemie: 1 Jahr Gewinnwachstum laut Analysten, dann 9 Jahre Uebergang zur Reife


def marktpraemie(fcf_rendite: float, g1: float, rf: float, ge: float = G_EWIG) -> float | None:
    """Implizite Marktrisikopraemie (Invers-DCF auf den Index, Verfahren nach Damodaran mit Free Cashflow statt
    Ausschuettungen): Rendite r, bei der Boersenwert = Barwert der Free Cashflows der Indexfirmen (heute fcf_rendite %
    des Boersenwerts; im ersten Jahr Wachstum g1 laut Analysten, dann linear in 9 Jahren auf ge, ewige Rente);
    Praemie = r - r_f. Raten in %. Die Analysten schaetzen nur die naechsten 12 Monate, deshalb nur 1 Jahr g1."""
    if not ok(fcf_rendite, g1, rf) or fcf_rendite <= 0:
        return None
    ge = min(ge, rf)
    n1, n2 = PRAEMIE_JAHRE
    r = _bisekt(lambda x: (mehrphasen(fcf_rendite / 100, x, g1, n1, n2, ge) or 0) - 1.0, ge + 0.05, 40.0)
    return None if r is None else r - rf
