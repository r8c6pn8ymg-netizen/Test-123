"""Gegenpruefung der Unternehmensbewertung gegen die Jahresberichte: Steht jeder Basiswert, den das Cockpit zeigt,
genau so in den Abschluss-Tabellen des Jahresberichts (10-K) der Firma?

Je Firma der juengste Jahresbericht (berichte.py, Zwischenspeicher), je Basiswert der Wert des letzten Geschaeftsjahres
aus firmen.py (companyfacts bzw. Jahresbericht). Gleich = eine Zeile der passenden Tabelle hat den Wert (Abweichung bis
0,5 %, Rundung der Tabellen in Mio./Tsd.). Ausgabe: Zusammenfassung je Basiswert und alle Abweichungen mit den Zeilen
des Berichts. Exit-Code 1, wenn mehr als 2 % der Werte abweichen.

Zusaetzlich (Audit 2) zum juengsten Quartals-/Jahresbericht: die im heutigen EV verwendeten Finanzschulden gegen die
Schuldenzeilen der Bilanz, Kasse gegen die Kassenzeile(n) und die Aktienzahl laut SEC-Deckblattangabe (dei) gegen das
Deckblatt des Berichts. Zeigt das Cockpit zum Stichtag keinen EV-Wert (z. B. 'unvollständig'), ist das nicht pruefbar.

Aufruf aus makro_ml/:  python3 pruefe_firmen.py [TICKER ...]
"""
from __future__ import annotations

import json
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
    return 1 if n_ab > 0.02 * max(1, len(g)) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or None))
