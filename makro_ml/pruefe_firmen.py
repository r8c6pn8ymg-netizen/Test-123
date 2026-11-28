"""Gegenpruefung der Unternehmensbewertung gegen die Jahresberichte: Steht jeder Basiswert, den das Cockpit zeigt,
genau so in den Abschluss-Tabellen des Jahresberichts (10-K) der Firma?

Je Firma der juengste Jahresbericht (berichte.py, Zwischenspeicher), je Basiswert der Wert des letzten Geschaeftsjahres
aus firmen.py (companyfacts bzw. Jahresbericht). Gleich = eine Zeile der passenden Tabelle hat den Wert (Abweichung bis
0,5 %, Rundung der Tabellen in Mio./Tsd.). Ausgabe: Zusammenfassung je Basiswert und alle Abweichungen mit den Zeilen
des Berichts. Exit-Code 1, wenn mehr als 2 % der Werte abweichen.

Aufruf aus makro_ml/:  python3 pruefe_firmen.py [TICKER ...]
"""
from __future__ import annotations

import json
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


def main(tickers: list[str] | None = None) -> int:
    sp = firmen.sp500(False)
    if tickers:
        sp = sp[sp["ticker"].isin(tickers)]
    res = []
    for i, r in enumerate(sp.itertuples()):
        try:
            res += check(r.ticker, int(r.cik))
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
