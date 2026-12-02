"""Audit 3: Auswahl und Bewertung der FX-Makro-Modelle nach der Vorab-Registrierung
(`research/VORAB_REGISTRIERUNG_modellauswahl.md`, Commit 7e5969486617ce7022fc542b36de043a35d94af7).

Nichts hier wird nach Ergebnissen eingestellt. Alle Konstanten stammen aus der Registrierung.

* Teilstichprobe ohne Ueberlappung: jede s-te Prognose, s = ceil(h/7) Wochen, fest ab der ersten Prognose des Fensters.
* Test A: einseitiger Binomialtest der Treffer gegen 50 %.
* Test B: einseitiger exakter McNemar-Test gegen die naive Regel (b = nur Modell trifft, c = nur naive Regel trifft).
* Doppelbedingung: p = max(p_A, p_B) (Intersection-Union).
* Familie: alle echten ALFRED-Kandidaten; Benjamini-Yekutieli q = 0,10 entscheidet, Benjamini-Hochberg nur Vergleich.
* Bezeichnung: "empirisch geprueft, nicht exakt" - die Treffer sind wegen traeger Prognoserichtung nicht unabhaengig.

Aufruf (einmalig, Einfrieren): python3 auswahl.py --einfrieren
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binom, norm

HERE = Path(__file__).parent
REG_COMMIT = "7e5969486617ce7022fc542b36de043a35d94af7"
REG_DATEI = "makro_ml/research/VORAB_REGISTRIERUNG_modellauswahl.md"
AUSWAHL_START = np.datetime64("2008-01-04")
GRENZE = np.datetime64("2022-01-01")        # Ergebnis vor diesem Tag = Auswahlzeitraum
EINFRIERTAG = np.datetime64("2026-11-28")   # Tag des Registrierungs-Commits; Nachtest-Ergebnisse bis einschliesslich
Q = 0.10
ALPHA = 0.05
TESTNAME = "Binomial- und McNemar-Test auf nicht überlappenden Fenstern – empirisch geprüft, nicht exakt"
DATEI_EINGEFROREN = HERE / "research" / "auswahl_eingefroren.json"
# Familie 2 "Andere Modelle": eigene Registrierung (Pruefsumme statt Commit) und eigene eingefrorene Auswahl
REG_DATEI_ANDERE = HERE / "research" / "VORAB_REGISTRIERUNG_andere_modelle.md"
DATEI_EINGEFROREN_ANDERE = HERE / "research" / "auswahl_andere_eingefroren.json"


# ------------------------------------------------------------------ Einzeltests
def schritt(h: int) -> int:
    """Schrittweite in Wochen, damit sich die Zielfenster (t, t+h] nicht ueberlappen: 7 * s >= h."""
    return max(1, math.ceil(h / 7))


def p_binom_groesser(k: int, n: int) -> float:
    """P(X >= k) fuer X ~ Bin(n, 0,5); n = 0 -> 1."""
    if n <= 0:
        return 1.0
    return float(binom.sf(k - 1, n, 0.5))


def doppeltest(pred: np.ndarray, naive: np.ndarray, y: np.ndarray) -> dict:
    """Test A (gegen 50 %) und Test B (gegen die naive Regel) auf bereits ausgewaehlten, nicht ueberlappenden Fenstern."""
    hm = pred == y
    hn = naive == y
    n, k = int(len(y)), int(hm.sum())
    b = int((hm & ~hn).sum())
    c = int((~hm & hn).sum())
    p_a = p_binom_groesser(k, n)
    p_b = p_binom_groesser(b, b + c) if b + c else 1.0
    return dict(n=n, k=k, b=b, c=c, da=(k / n if n else None), da_naiv=(int(hn.sum()) / n if n else None),
                p_a=p_a, p_b=p_b, p=max(p_a, p_b))


def bewerte(d: np.ndarray, prob: np.ndarray, y: np.ndarray, naive: np.ndarray, h: int, fenster: str) -> dict:
    """Ein Modell in einem Fenster. d = Prognosetage (aufsteigend), prob = Walk-Forward-Wahrscheinlichkeit,
    y = 1 wenn gestiegen, naive = Prognose der naiven Regel (0/1). fenster: "auswahl" oder "nachtest".
    Die Funktion sieht nur die Faelle des Fensters (Auswahl: Ergebnis vor 2022 - nichts danach)."""
    d = np.asarray(d).astype("datetime64[D]")
    ziel = d + np.timedelta64(int(h), "D")
    if fenster == "auswahl":
        m = (d >= AUSWAHL_START) & (ziel < GRENZE)
    elif fenster == "nachtest":
        m = (ziel >= GRENZE) & (ziel <= EINFRIERTAG)
    else:
        raise ValueError(fenster)
    m &= ~np.isnan(np.asarray(naive, dtype=float))
    idx = np.flatnonzero(m)
    pred = (np.asarray(prob)[idx] > 0.5).astype(float)
    yy, nn = np.asarray(y, dtype=float)[idx], np.asarray(naive, dtype=float)[idx]
    alle = dict(n=int(len(idx)), da=float((pred == yy).mean()) if len(idx) else None)
    hh_t, hh_p = hansen_hodrick((pred == yy).astype(float), h)   # nur Zusatzinformation
    s = schritt(h)
    sub = np.arange(0, len(idx), s)          # fest ab der ersten Prognose des Fensters
    r = doppeltest(pred[sub], nn[sub], yy[sub])
    r.update(alle_n=alle["n"], alle_da=alle["da"], schritt=s, hh_t=hh_t, hh_p=hh_p,
             start=str(d[idx[0]]) if len(idx) else None)
    return r


def hansen_hodrick(hit: np.ndarray, h: int) -> tuple[float | None, float | None]:
    """NUR ZUSATZINFORMATION (Registrierung Abschnitt 4, Punkt 8) - entscheidet nichts. Einseitiger t-Test der
    Trefferquote gegen 50 % auf ALLEN woechentlichen Prognosen mit gleichgewichtetem Kern (Hansen-Hodrick),
    L = ceil(h/7) - 1 = Zahl der nachfolgenden Prognosen mit ueberlappendem Zielfenster. Kann bei langen Horizonten
    zu oft anschlagen (Lag-Analyse). Varianz <= 0 (moeglich beim gleichgewichteten Kern) -> kein Wert."""
    x = np.asarray(hit, dtype=float)
    n = len(x)
    if n < 2:
        return None, None
    c = x - x.mean()
    lag = schritt(h) - 1
    v = c @ c / n + 2 * sum(c[k:] @ c[:-k] / n for k in range(1, min(lag, n - 1) + 1))
    if not v > 0:
        return None, None
    t = float((x.mean() - 0.5) / math.sqrt(v / n))
    return t, float(norm.sf(t))


# ------------------------------------------------------------------ Mehrfachtests
def by(p: np.ndarray, q: float = Q) -> tuple[np.ndarray, np.ndarray]:
    """Benjamini-Yekutieli: angepasste p-Werte und Verwerfung bei p_adj <= q (gilt bei beliebiger Abhaengigkeit)."""
    return _stepup(p, q, sum(1.0 / i for i in range(1, len(p) + 1)))


def bh(p: np.ndarray, q: float = Q) -> tuple[np.ndarray, np.ndarray]:
    """Benjamini-Hochberg (nur Vergleich)."""
    return _stepup(p, q, 1.0)


def _stepup(p, q, c):
    p = np.asarray(p, dtype=float)
    m = len(p)
    if m == 0:
        return np.zeros(0, bool), np.zeros(0)
    o = np.argsort(p)
    adj_sorted = np.minimum.accumulate((p[o] * m * c / np.arange(1, m + 1))[::-1])[::-1]
    adj = np.empty(m)
    adj[o] = np.minimum(adj_sorted, 1.0)
    return adj <= q, adj


def holm(p) -> np.ndarray:
    """Holm: angepasste p-Werte (absteigende Schrittregel, monoton)."""
    p = np.asarray(p, dtype=float)
    m = len(p)
    if m == 0:
        return np.zeros(0)
    o = np.argsort(p)
    adj_sorted = np.maximum.accumulate(np.minimum((m - np.arange(m)) * p[o], 1.0))
    adj = np.empty(m)
    adj[o] = adj_sorted
    return adj


# ------------------------------------------------------------------ Auswahl und Einfrieren
def auswahl(kandidaten: list[dict]) -> dict:
    """kandidaten: [{asset, basis, h, p, ...}] = die GESAMTE Familie. Liefert BY- und BH-Ergebnis."""
    p = np.array([k["p"] for k in kandidaten], dtype=float)
    rej, adj = by(p)
    rej_bh, adj_bh = bh(p)
    sel = [dict(asset=k["asset"], basis=k["basis"], h=int(k["h"]), p=k["p"], p_by=float(a), p_a=k["p_a"],
                p_b=k["p_b"], n=k["n"], k=k["k"], b=k["b"], c=k["c"], da=k["da"], da_naiv=k["da_naiv"])
           for k, r, a in zip(kandidaten, rej, adj) if r]
    return dict(familie=len(kandidaten), belastbar=sel, n_bh=int(rej_bh.sum()), p_by=adj, p_bh=adj_bh)


def lade_eingefroren(pfad: Path = DATEI_EINGEFROREN) -> dict | None:
    try:
        return json.loads(Path(pfad).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def schluessel(m: dict) -> tuple:
    return (m["asset"], m["basis"], int(m["h"]))


# ------------------------------------------------------------------ Nachtest
def nachtest_urteil(je_waehrung: dict[str, list[float]]) -> dict:
    """je_waehrung: {Waehrung: [p der belastbaren Modelle im Nachtest]}. p_W = min(1, k * min p) (Bonferroni),
    Holm ueber die Waehrungen mit mindestens einem Modell. Urteil nur bei korrigiertem p_W < 0,05."""
    cur = [c for c, ps in je_waehrung.items() if ps]
    pw = [min(1.0, len(je_waehrung[c]) * min(je_waehrung[c])) for c in cur]
    adj = holm(pw)
    out = {}
    for c, p_, a in zip(cur, pw, adj):
        out[c] = dict(k=len(je_waehrung[c]), p_w=p_, p_holm=float(a),
                      urteil=("im Nachtest signifikant (Zeitraum bereits eingesehen – nicht unabhängig)"
                              if a < ALPHA else "nicht statistisch nachgewiesen"))
    return out


# ------------------------------------------------------------------ Vorwaertstest: Append-only mit Hash-Kette
def _h(eintrag: dict) -> str:
    rein = {k: v for k, v in eintrag.items() if k != "hash"}
    return hashlib.sha256(json.dumps(rein, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def kette_pruefen(log: list[dict]) -> tuple[bool, str]:
    vor = None
    for i, e in enumerate(log):
        if e.get("vorher") != vor:
            return False, f"Eintrag {i}: Verweis auf den vorherigen Eintrag passt nicht"
        if e.get("hash") != _h(e):
            return False, f"Eintrag {i}: Inhalt verändert (Prüfsumme passt nicht)"
        vor = e["hash"]
    return True, "ok"


def anker(log: list[dict]) -> dict:
    """Merkposten zum letzten bekannten Stand: Zahl der Eintraege und Pruefsumme des letzten."""
    return dict(n=len(log), hash=log[-1]["hash"] if log else None)


def anhaengen(log: list[dict], neue: list[dict], anker_alt: dict | None = None) -> list[dict]:
    """Nur anhaengen. Bricht ab (ValueError), wenn die bestehende Kette nicht stimmt oder - mit anker_alt - Eintraege
    fehlen, die beim letzten Lauf schon vorhanden waren (abgeschnittenes Protokoll)."""
    ok, msg = kette_pruefen(log)
    if not ok:
        raise ValueError("Vorwärtsprotokoll beschädigt: " + msg)
    if anker_alt and anker_alt.get("n"):
        n = int(anker_alt["n"])
        if len(log) < n or log[n - 1]["hash"] != anker_alt["hash"]:
            raise ValueError(f"Vorwärtsprotokoll unvollständig: {n} Einträge waren schon veröffentlicht, vorhanden {len(log)}")
    out = list(log)
    vor = out[-1]["hash"] if out else None
    for e in neue:
        e = dict(e, vorher=vor)
        e["hash"] = _h(e)
        out.append(e)
        vor = e["hash"]
    return out


def vorwaerts_neue(log: list[dict], heute: pd.Timestamp, prognosen: list[dict], kurse: dict[str, pd.Series],
                   start: bool = False) -> list[dict]:
    """Neue Eintraege fuer heute. prognosen: [{asset, basis, h, prob_raw, prob, pred, naive, d, px}] der eingefrorenen
    Modelle (nur an Freitagen). Ergebnisse werden als eigene Eintraege angehaengt, sobald Prognosetag + h feststeht."""
    neu = []
    tag = str(pd.Timestamp(heute).date())
    if start and not log:
        neu.append(dict(art="start", tag=tag, registrierung=REG_COMMIT))
    if pd.Timestamp(heute).weekday() == 4 and not any(e.get("art") in ("prognose", "keine") and e.get("tag") == tag
                                                       for e in log):
        if prognosen:
            for p in prognosen:
                neu.append(dict(art="prognose", tag=tag, **p))
        else:
            neu.append(dict(art="keine", tag=tag, text="0 belastbare Modelle"))
    erledigt = {(e["ref"]) for e in log if e.get("art") == "ergebnis"}
    for e in log:
        if e.get("art") != "prognose" or e["hash"] in erledigt:
            continue
        ziel = pd.Timestamp(e["d"]) + pd.Timedelta(days=int(e["h"]))
        s = kurse.get(e["asset"])
        if ziel > pd.Timestamp(heute) or s is None or s.dropna().index[-1] < ziel:
            continue                                   # Ergebnis steht erst fest, wenn das Ziel erreicht ist
        px_z = float(s.reindex([ziel], method="ffill").iloc[0])
        y = float(px_z > e["px"])
        neu.append(dict(art="ergebnis", tag=tag, ref=e["hash"], ziel=str(ziel.date()), px_ziel=px_z, y=y,
                        treffer=float((e["prob"] > 0.5) == (y == 1)), treffer_naiv=float(e["naive"] == y)))
    return neu


VORWAERTS_MIN = 30   # Vorab-Registrierung Abschnitt 8: Aussage erst ab 30 abgeschlossenen nicht ueberlappenden Fenstern


def vorwaerts_auswertung(log: list[dict]) -> dict:
    """Je Modell: Doppelbedingung auf nicht ueberlappenden Fenstern ab dem Einfriertag; erst ab 30 Fenstern."""
    erg = {e["ref"]: e for e in log if e.get("art") == "ergebnis"}
    je = {}
    for e in log:
        if e.get("art") == "prognose" and e["hash"] in erg:
            je.setdefault((e["asset"], e["basis"], int(e["h"])), []).append((e["d"], e, erg[e["hash"]]))
    out = []
    for key, rows in je.items():
        rows.sort(key=lambda x: x[0])
        sub = rows[::schritt(key[2])]             # Prognosen sind woechentlich (freitags) -> jede s-te
        if len(sub) < VORWAERTS_MIN:
            out.append(dict(asset=key[0], basis=key[1], h=key[2], fenster=len(sub), status="läuft – noch keine Aussage"))
            continue
        pred = np.array([float(x[1]["prob"] > 0.5) for x in sub])
        y = np.array([x[2]["y"] for x in sub])
        nv = np.array([float(x[1]["naive"]) for x in sub])
        out.append(dict(asset=key[0], basis=key[1], h=key[2], fenster=len(sub), **doppeltest(pred, nv, y)))
    bewertbar = [o for o in out if "p" in o]
    if bewertbar:
        rej, adj = by(np.array([o["p"] for o in bewertbar]))
        for o, r, a in zip(bewertbar, rej, adj):
            o["p_by"], o["status"] = float(a), ("belastbar" if r else "nicht statistisch nachgewiesen")
    ok, msg = kette_pruefen(log)
    start = next((e for e in log if e.get("art") == "start"), {})
    letzte = [dict(art=e.get("art"), tag=e.get("tag"), **{k: e[k] for k in ("asset", "basis", "h", "pred", "text", "ziel", "treffer")
                                                          if k in e}) for e in log[-8:]]
    return dict(modelle=out, test=TESTNAME, mindestfenster=VORWAERTS_MIN, eintraege=len(log),
                prognosen=sum(e.get("art") == "prognose" for e in log), ergebnisse=len(erg),
                freitage=len({e["tag"] for e in log if e.get("art") in ("prognose", "keine")}),
                kette="ok" if ok else msg, start=start.get("tag"), registrierung=start.get("registrierung"),
                letzter_hash=log[-1]["hash"] if log else None, letzte=letzte)


def einfrieren_andere(cache: bool) -> int:
    """Einmalig: belastbare Modelle der Familie 2 einfrieren (Regel identisch, eigene Familie)."""
    import hashlib
    if DATEI_EINGEFROREN_ANDERE.exists():
        print(f"Bereits eingefroren ({DATEI_EINGEFROREN_ANDERE}) – es wird nie neu ausgewählt.")
        return 1
    import pipeline as P
    from datetime import datetime, timezone
    heute = pd.Timestamp(datetime.now(timezone.utc).date())
    _, _, fam = P.run_mode("andere", not cache, heute, familie_zurueck=True)
    a, z = auswahl(fam["real"]), auswahl(fam["zufall"])
    sha = hashlib.sha256(REG_DATEI_ANDERE.read_bytes()).hexdigest()
    inhalt = dict(registrierung="sha256:" + sha, registrierung_datei="makro_ml/research/" + REG_DATEI_ANDERE.name,
                  eingefroren_am=str(heute.date()), variante="andere", test=TESTNAME, korrektur="Benjamini-Yekutieli",
                  q=Q, auswahlzeitraum=f"Prognosen ab {AUSWAHL_START}, Ergebnis vor {GRENZE}",
                  familie=a["familie"], belastbar=a["belastbar"], n_bh_vergleich=a["n_bh"],
                  zufallskontrolle=dict(familie=z["familie"], belastbar=len(z["belastbar"])))
    DATEI_EINGEFROREN_ANDERE.write_text(json.dumps(inhalt, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Eingefroren (Andere Modelle): Familie {a['familie']}, belastbar {len(a['belastbar'])} "
          f"(BH-Vergleich {a['n_bh']}), Zufallskontrolle {len(z['belastbar'])} von {z['familie']}")
    return 0


if __name__ == "__main__":
    if "--einfrieren-andere" in sys.argv:
        sys.exit(einfrieren_andere("--cache" in sys.argv))
    if "--einfrieren" not in sys.argv:
        print(__doc__)
        sys.exit(0)
    if DATEI_EINGEFROREN.exists():
        print(f"Auswahl ist bereits eingefroren ({DATEI_EINGEFROREN}) – es wird nie neu ausgewählt.")
        sys.exit(1)
    import pipeline as P
    from datetime import datetime, timezone
    heute = pd.Timestamp(datetime.now(timezone.utc).date())
    _, _, fam = P.run_mode("alfred", "--cache" not in sys.argv, heute, familie_zurueck=True)
    a = auswahl(fam["real"])
    z = auswahl(fam["zufall"])
    inhalt = dict(registrierung=REG_COMMIT, registrierung_datei=REG_DATEI, eingefroren_am=str(heute.date()),
                  variante="alfred", test=TESTNAME, korrektur="Benjamini-Yekutieli", q=Q,
                  auswahlzeitraum=f"Prognosen ab {AUSWAHL_START}, Ergebnis vor {GRENZE}",
                  familie=a["familie"], belastbar=a["belastbar"], n_bh_vergleich=a["n_bh"],
                  zufallskontrolle=dict(familie=z["familie"], belastbar=len(z["belastbar"])))
    DATEI_EINGEFROREN.write_text(json.dumps(inhalt, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Eingefroren: Familie {a['familie']}, belastbar {len(a['belastbar'])} (BH-Vergleich {a['n_bh']}), "
          f"Zufallskontrolle {len(z['belastbar'])} von {z['familie']}")
