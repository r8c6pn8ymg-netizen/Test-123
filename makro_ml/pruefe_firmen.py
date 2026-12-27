"""Gegenpruefung der Unternehmensbewertung gegen die Jahresberichte: Steht jeder Basiswert, den das Cockpit zeigt,
genau so in den Abschluss-Tabellen des Jahresberichts (10-K) der Firma?

Je Firma der juengste Jahresbericht (berichte.py, Zwischenspeicher), je Basiswert der Wert des letzten Geschaeftsjahres
aus firmen.py (companyfacts bzw. Jahresbericht). Gleich = eine Zeile der passenden Tabelle hat den Wert (Abweichung bis
0,5 %, Rundung der Tabellen in Mio./Tsd.). Ausgabe: Zusammenfassung je Basiswert und alle Abweichungen mit den Zeilen
des Berichts. Exit-Code 1, wenn mehr als 2 % der Werte abweichen.

Zusaetzlich (Audit 2) zum juengsten Quartals-/Jahresbericht: die im heutigen EV verwendeten Finanzschulden gegen die
Schuldenzeilen der Bilanz, Kasse gegen die Kassenzeile(n) und die Aktienzahl laut SEC-Deckblattangabe (dei) gegen das
Deckblatt des Berichts. Zeigt das Cockpit zum Stichtag keinen EV-Wert (z. B. 'unvollständig'), ist das nicht pruefbar.

Plausibilitaet (immer, alle Firmen, alle Jahre, ohne Netz; auch allein: python3 pruefe_firmen.py --plausi): sachlich
unmoegliche Werte der Cockpit-Ausgabe - Bruttogewinn ueber dem Umsatz, Umsatzbruch auf unter ein Viertel der
Nachbarjahre bei gleich grossem positivem Gewinn (Teilposten statt Gesamtumsatz, z. B. General Mills 2019-2024 mit 2,0 statt
16,9-20,1 Mrd. $). Jeder Treffer ist ein Fehler (Exit-Code 1), ausser er steht mit Begruendung in PLAUSI_OK (geprueft:
echter Fall laut Jahresbericht). Auffaellig, aber moeglich (nur gemeldet): Netto- oder operative Marge ueber 100 %,
Umsatzsprung um mehr als Faktor 4.

Aufruf aus makro_ml/:  python3 pruefe_firmen.py [TICKER ...] | --plausi
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

import pandas as pd

import berichte
import firmen

# Basiswert: (Schluessel in firmen.fundamentals, Tabelle im Bericht, Name)
BASIS = [("rev", "is", "Umsatz"), ("gross", "is", "Bruttogewinn"), ("ebit", "is", "Operatives Ergebnis"),
         ("ni", "is", "Nettogewinn"), ("eps", "is", "EPS verwässert"), ("ocf", "cf", "Operativer Cashflow"),
         ("capex", "cf", "Investitionen"), ("div", "cf", "Dividenden"), ("equity", "bs", "Eigenkapital"),
         ("assets", "bs", "Bilanzsumme"), ("ca", "bs", "Umlaufvermögen"), ("cl", "bs", "Kurzfristige Schulden")]


def check(ticker: str, cik: int) -> list[dict]:
    f = firmen.fundamentals(cik, refresh=False)
    if not f:
        return []
    reps = berichte.annual_reports(cik)
    if not reps:
        return []
    rep = reps[-1]
    st = berichte.statements(rep.get("cik", cik), rep["acc"])
    out = []
    for key, tab, name in BASIS:
        s = f.get(key) or {}
        if not s.get("end"):
            continue
        # Wert des Geschaeftsjahres, das der Bericht zeigt (Ende bis 10 Tage verschieden)
        hit = [(e, v) for e, v in zip(s["end"], s["val"]) if abs((pd.Timestamp(e) - pd.Timestamp(rep["end"])).days) <= 10]
        if not hit:
            continue
        e, v = hit[-1]
        t = st.get(tab)
        if not t:
            out.append(dict(t=ticker, kz=name, gj=e, wert=v, ergebnis="Tabelle fehlt"))
            continue
        d = next((x for x in t.get("dates", []) if abs((pd.Timestamp(x) - pd.Timestamp(e)).days) <= 10), None)
        if d is None:
            out.append(dict(t=ticker, kz=name, gj=e, wert=v, ergebnis="Jahr fehlt in Tabelle"))
            continue
        cand = [(r["label"], r["vals"][d]) for r in t["rows"] if d in r["vals"]]
        if key == "capex":   # Investitionen koennen mehrere Zeilen sein (Summe)
            rows = berichte.capex_rows(t) or []
            cand.append(("Summe Investitionszeilen", -sum(abs(r["vals"].get(d, 0) or 0) for r in rows)))
        if key == "rev":     # Banken: Zinsueberschuss + uebrige Ertraege
            nii = next((r["vals"][d] for r in t["rows"] if r["el"].endswith("InterestIncomeExpenseNet") and d in r["vals"]), None)
            non = next((r["vals"][d] for r in t["rows"] if r["el"].endswith("NoninterestIncome") and d in r["vals"]), None)
            if nii is not None and non is not None:
                cand.append(("Zinsüberschuss + übrige Erträge", nii + non))
        tol = 0.006 if key != "eps" else 0.0051
        same = [lab for lab, x in cand if v and x and (abs(abs(x) / abs(v) - 1) <= tol if key != "eps" else abs(abs(x) - abs(v)) <= tol)]
        out.append(dict(t=ticker, kz=name, gj=e, wert=v, ergebnis="gleich" if same else "abweichend",
                        zeile=same[0] if same else "", kandidaten=[] if same else
                        [(lab, x) for lab, x in cand if x and 0.3 < abs(x) / abs(v or 1) < 3][:6]))
    return out


_IDX: dict = {}


# Geprueft echte Faelle (Ticker, Geschaeftsjahr JJJJ) -> Begruendung laut Jahresbericht
PLAUSI_OK: dict[tuple[str, str], str] = {
    ("LNG", "2015"): "Cheniere: Herstellungskosten laut 10-K negativ (-15 Mio. $, Derivategewinne), Umsatz 271 Mio. $",
    ("NBIS", "2023"): "Nebius: Gewinn aus aufgegebenem Geschäftsbereich (Verkauf Yandex-Geschäft, 0,56 Mrd. $), "
                      "Umsatz fortgeführt laut Jahresbericht 9,8 Mio. $",
}


def _reihe(m: dict, k: str) -> dict:
    s = m.get(k) or {}
    return {d: v for d, v in zip(s.get("d", []), s.get("v", [])) if v is not None}


def plausibel(firms: list[dict]) -> tuple[list[dict], list[dict]]:
    """(Fehler, Auffaelligkeiten) ueber alle Firmen und Geschaeftsjahre der Cockpit-Ausgabe."""
    err, warn = [], []
    for F in firms:
        t, m = F.get("t", "?"), F.get("m") or {}
        rev, gm, om, nm, ni = (_reihe(m, k) for k in ("rev", "gm", "om", "nm", "ni"))
        for d, v in gm.items():
            if v > 100.5:
                err.append(dict(t=t, gj=d, regel="Bruttogewinn über Umsatz", text=f"Bruttomarge {v:.1f} %, Umsatz {rev.get(d)} Mrd. $"))
        ds_ = sorted(rev)
        for k, d in enumerate(ds_):
            v = rev[d]
            nb = [rev[x] for x in ds_[max(0, k - 2):k] + ds_[k + 1:k + 3] if rev[x] > 0]
            if v > 0 and len(nb) >= 2:
                med = float(pd.Series(nb).median())
                gn = [abs(ni[x]) for x in ds_[max(0, k - 2):k] + ds_[k + 1:k + 3] if x in ni and ni[x]]
                g_med = float(pd.Series(gn).median()) if gn else None
                if v < 0.25 * med and ni.get(d, 0) > 0 and g_med and 1 / 3 <= ni[d] / g_med <= 3:   # Gewinn: echter Einbruch hat Verlust
                    err.append(dict(t=t, gj=d, regel="Umsatzbruch bei gleichem Gewinn",
                                    text=f"Umsatz {v:.3g} Mrd. $ statt um {med:.3g} (Nachbarjahre), Gewinn {ni[d]:.3g} Mrd. $"))
            if k and rev[ds_[k - 1]] > 0 and v > 0 and not 0.25 <= v / rev[ds_[k - 1]] <= 4:
                warn.append(dict(t=t, gj=d, regel="Umsatzsprung", text=f"{rev[ds_[k - 1]]:.3g} -> {v:.3g} Mrd. $"))
        # Wertschoepfung/Substanz: Substanzwert = Buchwert - Goodwill - immaterielle Werte kann nicht ueber dem Buchwert
        # liegen; Liquidationswert (Umlaufvermoegen - alle Schulden) nicht wesentlich ueber dem Buchwert
        bv, tbv, ncav = (_reihe(m, k) for k in ("bv_ps", "tbv_ps", "ncav_ps"))
        for d, v in tbv.items():
            if d in bv and v > bv[d] + 0.01 * abs(bv[d]) + 1e-6:
                err.append(dict(t=t, gj=d, regel="Substanzwert über Buchwert", text=f"Substanz {v:.4g}, Buchwert {bv[d]:.4g} je Aktie"))
        for d, v in ncav.items():
            if d in bv and v > 0 and v > 1.2 * bv[d] + 1e-6:
                warn.append(dict(t=t, gj=d, regel="Liquidationswert über Buchwert", text=f"Liquidation {v:.4g}, Buchwert {bv[d]:.4g} je Aktie"))
        for name, ser in (("Nettomarge", nm), ("operative Marge", om)):
            for d, v in ser.items():
                if v > 100:
                    warn.append(dict(t=t, gj=d, regel=f"{name} über 100 %", text=f"{v:.0f} %, Umsatz {rev.get(d)} Mrd. $"))
    ok = lambda r: (r["t"], r["gj"][:4]) in PLAUSI_OK   # noqa: E731
    return [r for r in err if not ok(r)], warn + [dict(r, regel=r["regel"] + " (geprüft: " + PLAUSI_OK[(r["t"], r["gj"][:4])] + ")")
                                                  for r in err if ok(r)]


def sec_abgleich(sec_dir=None, namen: dict | None = None, nur_namen: bool = False) -> tuple[list[dict], list[dict]]:
    """Gegenprobe im SEC-Zwischenspeicher (cache/sec) je Firma und Geschaeftsjahr:
    - 12-Monats-Wert zum Geschaeftsjahresende = Jahreswert (Erstmeldung) fuer Umsatz, Gewinn, operativen Cashflow und
      operatives Ergebnis (sonst rechnet die Bewertung je Monat mit anderen Zahlen als die Jahresgrafik);
    - kein Jahresumsatz aus einem aelteren Bericht als beide Nachbarjahre (andere Abgrenzung, z. B. vor einer
      Abspaltung) und keine zwei Geschaeftsjahre im Abstand unter 60 Tagen (zwei Firmen vermischt, z. B. nach einer
      umgekehrten Fusion)."""
    sec_dir = sec_dir or firmen.SEC_DIR
    namen = namen or {}
    err, warn = [], []
    for path in sorted(pathlib.Path(sec_dir).glob("*.json")):
        try:
            f = json.loads(path.read_text())
        except Exception:
            continue
        cik = int(path.stem) if path.stem.isdigit() else 0
        if nur_namen and cik not in namen:   # Zwischenspeicher teilt sich der Bestand mit alle_us.py: nur eigene Firmen
            continue
        t = namen.get(cik, path.stem)
        # umgekehrte Fusion: 12-Monats-Werte bis zum Vollzug gehoeren zur damals boersennotierten Firma (wie der Kurs),
        # die Jahreswerte zum buchhalterischen Vorgaenger -> dort kein Abgleich
        grenze = pd.Timestamp(firmen.FREMD_BIS[cik]) if cik in firmen.FREMD_BIS else None
        for k in ("rev", "ni", "ocf", "ebit"):
            a, b = f.get(k) or {}, f.get("t_" + k) or {}
            tt = {pd.Timestamp(e): v for e, v in zip(b.get("end", []), b.get("val0", [])) if v is not None}
            for e, v in zip(a.get("end", []), a.get("val0", [])):
                if v is None or v != v:
                    continue
                e = pd.Timestamp(e)
                if grenze is not None and e < grenze:
                    continue
                w = next((x for d, x in tt.items() if abs((d - e).days) <= 10), None)
                if w is None or w != w:
                    continue
                tol = 0.02 * max(abs(v), abs(w)) + 1e5
                if abs(w - v) > tol:
                    err.append(dict(t=t, gj=str(e.date()), regel=f"12 Monate ≠ Jahreswert ({k})",
                                    text=f"Jahr {v / 1e9:.4g}, 12 Monate {w / 1e9:.4g} Mrd. $ (Erstmeldung)"))
        r = f.get("rev") or {}
        E, FL = [pd.Timestamp(x) for x in r.get("end", [])], r.get("filed", [])
        for i in range(1, len(E) - 1):
            if FL[i] < FL[i - 1] and FL[i] < FL[i + 1]:
                warn.append(dict(t=t, gj=str(E[i].date()), regel="Umsatz aus älterem Bericht als die Nachbarjahre",
                                 text=f"Bericht {FL[i]}, Nachbarn {FL[i - 1]} / {FL[i + 1]}"))
        for i in range(1, len(E)):
            if (E[i] - E[i - 1]).days < 60:
                err.append(dict(t=t, gj=str(E[i].date()), regel="zwei Geschäftsjahre fast gleichen Datums",
                                text=f"{E[i - 1].date()} und {E[i].date()} – zwei Firmen vermischt?"))
    ok = lambda r: (r["t"], r["gj"][:4]) in PLAUSI_OK   # noqa: E731
    return [r for r in err if not ok(r)], warn + [dict(r, regel=r["regel"] + " (geprüft: " + PLAUSI_OK[(r["t"], r["gj"][:4])] + ")")
                                                  for r in err if ok(r)]


def _namen() -> dict:
    """SEC-Nummer -> Ticker aus der Firmenliste des Zwischenspeichers (ohne Abruf); fehlt sie, bleibt die Nummer."""
    try:
        sp = firmen.universe(False)[0]
        return {int(c): t for c, t in zip(sp["cik"], sp["ticker"])}
    except Exception:
        return {}


def plausi_main() -> int:
    firms = [r for p in sorted((firmen.OUT / "firmen").glob("*.json")) for r in json.loads(p.read_text())["firms"]]
    err, warn = plausibel(firms)
    nm = _namen()
    e2, w2 = sec_abgleich(namen=nm, nur_namen=bool(nm))
    err, warn = err + e2, warn + w2
    print(f"PLAUSIBILITÄT: {len(firms)} Firmen, Fehler {len(err)}, auffällig {len(warn)}")
    for r in err:
        print(f"  FEHLER {r['t']:8} {r['gj']}  {r['regel']}: {r['text']}")
    for r in warn:
        print(f"  auffällig {r['t']:8} {r['gj']}  {r['regel']}: {r['text']}")
    return 1 if err or not firms else 0


def _record(ticker: str) -> dict:
    """Datensatz einer Firma aus der Cockpit-Ausgabe (output/firmen/*.json)."""
    if not _IDX:
        for p in (firmen.OUT / "firmen").glob("*.json"):
            for r in json.loads(p.read_text())["firms"]:
                _IDX[r["t"]] = r
    return _IDX.get(ticker, {})


def check_bilanz(ticker: str, cik: int) -> list[dict]:
    """Finanzschulden, Kasse und Aktienzahl zum Stichtag des juengsten Berichts gegen dessen Bilanz/Deckblatt."""
    f = firmen.fundamentals(cik, refresh=False)
    reps = berichte.all_reports(cik)
    if not f or not reps:
        return []
    rep = reps[-1]
    tb = berichte.filing_tables(rep.get("cik", cik), rep["acc"])
    bsi = berichte.bs_items(tb.get("bs", {}))
    out = []
    if bsi.get("date"):
        d = pd.Timestamp(bsi["date"])
        e = next((x for x in firmen._s(f, "b_cash").index.union(firmen._s(f, "b_" + firmen.DEBT_CUR).index) if abs((x - d).days) <= 5), d)
        st_ever = any(not firmen._s(f, "b_" + x).empty for x in (firmen.ST_BOR, firmen.ST_CP, firmen.DEBT_CUR))
        dv, _, dst, dg = firmen.debt_from_tags({x: firmen._at(f, "b_" + x, e) for x in firmen.BAL_TAGS}, st_ever)
        S, fin = bsi.get("sum"), firmen._at(f, "b_finlease", e) or 0.0
        # Gepruefter Wert = die Finanzschulden, die das Cockpit im heutigen EV verwendet (nach dem Abgleich mit der
        # Bilanz). Widersprechen sich SEC-Posten und Bilanz, zeigt das Cockpit keinen Wert ("unvollständig") - das ist
        # nicht pruefbar, keine Abweichung.
        ev = (_record(ticker).get("meta") or {}).get("ev_ebitda") or {}
        used = (ev.get("teile") or {}).get("Finanzschulden")
        if used is not None and ev.get("d") and abs((pd.Timestamp(ev["d"]) - d).days) <= 5:
            S0 = S or 0.0
            same = any(abs(S0 - x) <= 0.02 * abs(S0) + 1e6 for x in (used, used - fin, used + fin))
            out.append(dict(t=ticker, kz="Finanzschulden", gj=str(e.date()), wert=used, ergebnis="gleich" if same else "abweichend",
                            zeile="Summe Schuldenzeilen" if same else "",
                            kandidaten=[] if same else [(x["label"], x["v"]) for x in bsi.get("lines", [])][:6]))
        elif dst != "ok" or bsi.get("dup"):
            out.append(dict(t=ticker, kz="Finanzschulden", gj=str(e.date()), wert=dv, ergebnis=f"nicht prüfbar ({dst or 'Segmente'})"))
        else:
            out.append(dict(t=ticker, kz="Finanzschulden", gj=str(e.date()), wert=dv,
                            ergebnis=f"nicht prüfbar (heutiges EV ohne Wert zum Stichtag: {ev.get('st', '—')})"))
        cash = firmen._at(f, "b_cash", e)
        rows = (tb.get("bs") or {}).get("rows", [])
        d0 = (tb.get("bs") or {}).get("dates", [None])[0]
        # nur die Zeile "Kasse und Kassenaequivalente" (ohne gesperrte Mittel) ist dieselbe Groesse
        cand = [(r["label"], r["vals"][d0]) for r in rows if d0 in r["vals"] and r["vals"][d0] and
                re.search(r"_(CashAndCashEquivalentsAtCarryingValue|Cash|CashAndDueFromBanks)$", r["el"])]
        # Konzernwert als Summe mehrerer Zeilen: Kasse je Block (z. B. konsolidierte Fonds) bzw. bei Banken Kasse +
        # verzinsliche Guthaben bei anderen Banken
        if len(cand) > 1:
            cand.append(("Summe der Kassenzeilen", sum(x for _, x in cand)))
        due = [r["vals"][d0] for r in rows if d0 in r["vals"] and r["el"].endswith("_CashAndDueFromBanks")]
        ibd = [r["vals"][d0] for r in rows if d0 in r["vals"] and r["el"].endswith("_InterestBearingDepositsInBanks")]
        if due and ibd:
            cand.append(("Kasse + verzinsliche Bankguthaben", due[0] + ibd[0]))
        if cash is not None and not cand:
            out.append(dict(t=ticker, kz="Kasse", gj=str(e.date()), wert=cash, ergebnis="nicht prüfbar (Bilanz zeigt Kasse anders abgegrenzt)"))
        if cash is not None and cand:
            same = [lab for lab, x in cand if abs(x / cash - 1) <= 0.006]
            out.append(dict(t=ticker, kz="Kasse", gj=str(e.date()), wert=cash, ergebnis="gleich" if same else "abweichend",
                            zeile=same[0] if same else "", kandidaten=[] if same else cand[:6]))
    cover = tb.get("cover") or {}
    dei = firmen._s(f, "dei_shares")
    if cover.get("date") and len(cover.get("classes", [])) == 1 and not dei.empty:
        cd = pd.Timestamp(cover["date"])
        hit = dei[(dei.index >= cd - pd.Timedelta(days=3)) & (dei.index <= cd + pd.Timedelta(days=3))]
        x = cover["classes"][0]["shares"]
        if not hit.empty:
            v = float(hit["val0"].iloc[-1])
            same = abs(v / x - 1) <= 0.001
            out.append(dict(t=ticker, kz="Aktien Deckblatt", gj=str(cd.date()), wert=v, ergebnis="gleich" if same else "abweichend",
                            zeile="Deckblatt" if same else "", kandidaten=[] if same else [("Deckblatt", x)]))
    return out


def main(tickers: list[str] | None = None) -> int:
    sp = firmen.universe(False)[0]
    sp = sp[sp["form"] == "10-K"]   # nur Firmen mit US-Jahresbericht (IFRS-Firmen haben noch keine Kennzahlen)
    if tickers:
        sp = sp[sp["ticker"].isin(tickers)]
    res = []
    for i, r in enumerate(sp.itertuples()):
        try:
            res += check(r.ticker, int(r.cik))
            res += check_bilanz(r.ticker, int(r.cik))
        except Exception as e:
            res.append(dict(t=r.ticker, kz="-", gj="", wert=None, ergebnis=f"Fehler {type(e).__name__}"))
        if i % 100 == 0:
            print(f"  {i}/{len(sp)}", flush=True)
    df = pd.DataFrame(res)
    df.to_json(firmen.OUT.parent / "cache" / "pruefe_firmen.json", orient="records", force_ascii=False)
    g = df[df.ergebnis.isin(["gleich", "abweichend"])]
    summ = g.groupby("kz")["ergebnis"].agg(Werte="size", gleich=lambda x: (x == "gleich").sum(),
                                            abweichend=lambda x: (x == "abweichend").sum())
    print(summ.to_string())
    n_ab = int((g.ergebnis == "abweichend").sum())
    print(f"\nGESAMT: {len(g)} Werte, gleich {len(g) - n_ab}, abweichend {n_ab} "
          f"({n_ab / max(1, len(g)) * 100:.1f} %); nicht prüfbar: {int((~df.ergebnis.isin(['gleich', 'abweichend'])).sum())}")
    for row in g[g.ergebnis == "abweichend"].itertuples():
        print(f"  {row.t:6} {row.kz:22} {row.gj}  Cockpit {row.wert:,.0f}  Bericht: "
              f"{json.dumps(row.kandidaten, ensure_ascii=False)[:180]}")
    rc = 1 if n_ab > 0.02 * max(1, len(g)) else 0
    if not tickers:
        print()
        rc = max(rc, plausi_main())
    return rc


def us_main(stichprobe: int = 150) -> int:
    """Gegenprobe fuer die zusaetzlichen US-Firmen (output/firmen_us, alle_us.py), nur Bericht: Plausibilitaet aller
    Datensaetze und Abgleich einer Stichprobe (die groessten Firmen mit US-Jahresbericht) gegen die Tabellen des
    Jahresberichts. Rueckgabe 1 nur bei Fehlern der Plausibilitaet oder mehr als 2 % abweichenden Werten."""
    d = firmen.OUT / "firmen_us"
    firms = [r for p in sorted(d.glob("u*.json")) for r in json.loads(p.read_text())["firms"]]
    err, warn = plausibel([f for f in firms if f.get("now")])
    print(f"PLAUSIBILITÄT (zusätzliche US-Firmen): {len(firms)} Firmen, Fehler {len(err)}, auffällig {len(warn)}")
    for r in err[:60]:
        print(f"  FEHLER {r['t']:8} {r['gj']}  {r['regel']}: {r['text']}")
    meta = None
    fremd = set()
    for f in firms:
        if f.get("note", "").startswith(("Bericht in", "Kanadische")):
            fremd.add(f["t"])
    del meta
    uni = firmen.OUT.parent / "cache" / "alle_us" / "universum.json"
    u = pd.read_json(uni) if uni.exists() else pd.DataFrame(columns=["ticker", "cik"])
    ciks = dict(zip(u["ticker"], u["cik"]))
    top = sorted((f for f in firms if f.get("now") and f["t"] not in fremd and ciks.get(f["t"])),
                 key=lambda f: -(f.get("mcap") or 0))[:stichprobe]
    _IDX.update({f["t"]: f for f in firms})
    res = []
    for f in top:
        try:
            res += check(f["t"], int(ciks[f["t"]]))
            res += check_bilanz(f["t"], int(ciks[f["t"]]))
        except Exception as e:
            res.append(dict(t=f["t"], kz="-", gj="", wert=None, ergebnis=f"Fehler {type(e).__name__}"))
    df = pd.DataFrame(res)
    g = df[df.ergebnis.isin(["gleich", "abweichend"])] if len(df) else df
    n_ab = int((g.ergebnis == "abweichend").sum()) if len(g) else 0
    print(f"ABGLEICH MIT DEM JAHRESBERICHT (Stichprobe {len(top)} größte): {len(g)} Werte, gleich {len(g) - n_ab}, "
          f"abweichend {n_ab} ({n_ab / max(1, len(g)) * 100:.1f} %)")
    for row in (g[g.ergebnis == "abweichend"].itertuples() if len(g) else []):
        print(f"  {row.t:6} {row.kz:22} {row.gj}  Cockpit {row.wert:,.0f}  Bericht: "
              f"{json.dumps(row.kandidaten, ensure_ascii=False)[:180]}")
    # Fehler der Plausibilitaet sind fuer die zusaetzlichen Firmen erlaubt, wenn die Seite sie sichtbar kennzeichnet
    ohne = sorted({r["t"] for r in err} - {f["t"] for f in firms if "Plausibilitätsprüfung" in (f.get("hint") or "")})
    if ohne:
        print(f"  NICHT GEKENNZEICHNET: {', '.join(ohne[:30])}")
    print(f"  {len({r['t'] for r in err})} Firmen mit unplausiblen Werten, davon auf der Seite gekennzeichnet: "
          f"{len({r['t'] for r in err}) - len(ohne)}")
    return 1 if ohne or n_ab > 0.02 * max(1, len(g)) else 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--plausi"]:
        sys.exit(plausi_main())
    if sys.argv[1:2] == ["--us"]:
        sys.exit(us_main(int(sys.argv[2]) if len(sys.argv) > 2 else 150))
    sys.exit(main(sys.argv[1:] or None))
