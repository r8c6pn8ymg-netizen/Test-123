"""Depots bekannter Investoren aus ihren 13F-Meldungen bei der SEC - wie Dataroma, aber direkt aus der Quelle.

13F: Vermoegensverwalter mit mehr als 100 Mio. $ in US-Aktien melden je Quartal ihre Positionen (Long-Positionen in
US-Aktien, ADRs, Optionen; keine Leerverkaeufe, keine Barmittel, keine Auslandsaktien). Meldung bis 45 Tage nach
Quartalsende - die Positionen sind also bis zu 4,5 Monate alt, wenn sie bekannt werden.

Quellen (nur SEC, Absender firmen.SEC_UA, hoechstens 3 gleichzeitige Abrufe):
  * data.sec.gov/submissions/CIK<nr>.json: Liste der 13F-Meldungen je Verwalter
  * www.sec.gov/Archives/edgar/data/<nr>/<meldung>.txt: vollstaendige Meldung mit Positionstabelle (XML, ab 2013)
  Jede gelesene Meldung wird als cache/13f/<meldung>.json gespeichert (Meldungen aendern sich nie).

Regeln:
  * Wert in Dollar: Meldungen vor dem 3.1.2023 in Tausend Dollar, danach in Dollar (Vorgabe der SEC).
  * je Quartal die Erstmeldung; eine Aenderungsmeldung "RESTATEMENT" ersetzt sie, "NEW HOLDINGS" ergaenzt sie
    (z. B. Berkshire meldet vertraulich behandelte Kaeufe spaeter nach).
  * Gewicht im Depot nur ueber Aktien (SH) ohne Optionen; Optionen (Put/Call) werden getrennt gezeigt.
  * Zuordnung CUSIP -> Ticker der Unternehmensbewertung: gleiche Namensanfaenge UND Kurs laut Meldung (Wert / Aktien)
    passt zum Monatsschlusskurs (Abweichung hoechstens 5 %, bei unscharfem Namen in mindestens 2 Quartalen).
    Nicht zugeordnete Positionen bleiben mit dem Namen aus der Meldung sichtbar.
"""
from __future__ import annotations

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import data_sources as ds
import firmen

DIR = ds.CACHE / "13f"
OUT = Path(__file__).resolve().parent / "output"
WORKER = 3
AB = "2013-07-01"            # Positionstabellen als XML erst seit 2. Quartal 2013
WERT_IN_DOLLAR_AB = "2023-01-03"

# (Schluessel, Person, Fonds, SEC-Nummern in zeitlicher Reihenfolge) - geprueft am 25.12.2026 gegen den Namen bei der SEC
MANAGER = [
    ("berkshire", "Warren Buffett", "Berkshire Hathaway", [1067983]),
    ("pershing", "Bill Ackman", "Pershing Square Capital Management", [1336528]),
    ("baupost", "Seth Klarman", "Baupost Group", [1061768]),
    ("himalaya", "Li Lu", "Himalaya Capital Management", [1709323]),
    ("scion", "Michael Burry", "Scion Asset Management", [1649339]),
    ("appaloosa", "David Tepper", "Appaloosa", [1656456]),
    ("icahn", "Carl Icahn", "Icahn Capital", [921669]),
    ("greenlight", "David Einhorn", "Greenlight Capital / DME Capital", [1079114, 1489933]),
    ("pabrai", "Mohnish Pabrai", "Dalal Street", [1549575]),
    ("oakmark", "Bill Nygren", "Harris Associates (Oakmark)", [813917]),
    ("akre", "Chuck Akre", "Akre Capital Management", [1112520]),
    ("fundsmith", "Terry Smith", "Fundsmith", [1569205]),
    ("russo", "Thomas Russo", "Gardner Russo & Quinn", [860643]),
    ("greenberg", "Glenn Greenberg", "Brave Warrior Advisors", [1553733]),
    ("valleyforge", "Dev Kantesaria", "Valley Forge Capital Management", [1697868]),
    ("semper", "Christopher Bloomstran", "Semper Augustus", [1115373]),
    ("miller", "Bill Miller", "Miller Value Partners", [1135778]),
    ("southeastern", "Mason Hawkins", "Southeastern Asset Management", [807985]),
    ("fairfax", "Prem Watsa", "Fairfax Financial", [915191]),
    ("duquesne", "Stanley Druckenmiller", "Duquesne Family Office", [1536411]),
    ("oaktree", "Howard Marks", "Oaktree Capital Management", [949509]),
    ("thirdpoint", "Dan Loeb", "Third Point", [1040273]),
    ("trian", "Nelson Peltz", "Trian Fund Management", [1345471]),
    ("weitz", "Wallace Weitz", "Weitz Investment Management", [883965]),
    ("markel", "Thomas Gayner", "Markel Group", [1096343]),
    ("tiger", "Chase Coleman", "Tiger Global Management", [1167483]),
    ("bridgewater", "Ray Dalio", "Bridgewater Associates", [1350694]),
    ("soros", "George Soros", "Soros Fund Management", [1029160]),
    ("gotham", "Joel Greenblatt", "Gotham Asset Management", [1510387]),
    ("fairholme", "Bruce Berkowitz", "Fairholme Capital Management", [1056831]),
    ("tci", "Chris Hohn", "TCI Fund Management", [1647251]),
    ("dorsey", "Pat Dorsey", "Dorsey Asset Management", [1671657]),
    ("abrams", "David Abrams", "Abrams Capital Management", [1358706]),
    ("polen", "Polen Capital", "Polen Capital Management", [1034524]),
    ("tweedy", "Tweedy, Browne", "Tweedy, Browne Co", [732905]),
    ("firsteagle", "First Eagle", "First Eagle Investment Management", [1325447]),
    ("yacktman", "Donald Yacktman", "Yacktman Asset Management", [905567]),
    ("lindsell", "Nick Train", "Lindsell Train", [1484150]),
    ("turtlecreek", "Andrew Brenton", "Turtle Creek Asset Management", [1484148]),
    ("ruane", "Ruane, Cunniff & Goldfarb", "Sequoia Fund", [728014, 1720792]),
    ("maverick", "Lee Ainslie", "Maverick Capital", [934639]),
    ("lonepine", "Stephen Mandel", "Lone Pine Capital", [1061165]),
    ("gates", "Bill & Melinda Gates Foundation", "Gates Foundation Trust", [1166559]),
    ("cooperman", "Leon Cooperman", "Omega Advisors", [898382]),
    ("chou", "Francis Chou", "Chou Associates", [1389403]),
    ("rvcapital", "Robert Vinall", "RV Capital", [1766596]),
    ("punchcard", "Norbert Lou", "Punch Card Management", [1631664]),
    ("ako", "Nicolai Tangen", "AKO Capital", [1376879]),
]


def _get(url: str) -> bytes:
    return firmen._get(url, firmen.SEC_UA, timeout=120)


# ------------------------------------------------------------------ Meldungen
def meldungen(cik: int, refresh: bool = True) -> list[dict]:
    """Alle 13F-HR(/A) eines Verwalters ab 2013: [{acc, form, filed, period}]."""
    DIR.mkdir(parents=True, exist_ok=True)
    p = DIR / f"liste_{cik}.json"
    if refresh or not p.exists() or time.time() - p.stat().st_mtime > 20 * 3600:
        s = json.loads(_get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json"))
        teile = [s["filings"]["recent"]]
        if teile[0]["filingDate"] and min(teile[0]["filingDate"]) > AB:   # aeltere Meldungen in Zusatzdateien
            for f in s["filings"].get("files", []):
                if f.get("filingTo", "9") >= AB:
                    teile.append(json.loads(_get("https://data.sec.gov/submissions/" + f["name"])))
        rows = []
        for t in teile:
            for acc, form, filed, per in zip(t["accessionNumber"], t["form"], t["filingDate"], t["reportDate"]):
                if form in ("13F-HR", "13F-HR/A") and filed >= AB:
                    rows.append({"acc": acc, "form": form, "filed": filed, "period": per})
        p.write_text(json.dumps(sorted(rows, key=lambda r: (r["period"], r["filed"]))))
    return json.loads(p.read_text())


def _txt(e, name: str) -> str | None:
    for x in e.iter():
        if x.tag.split("}")[-1] == name:
            return (x.text or "").strip() or None
    return None


def positionen_lesen(txt: str, filed: str) -> dict:
    """Vollstaendige 13F-Meldung (.txt) -> {"typ": Aenderungsart, "pos": [[cusip, name, klasse, wert_usd, stueck, art, put_call]]}."""
    import xml.etree.ElementTree as ET
    xmls = re.findall(r"<XML>\s*(.*?)\s*</XML>", txt, re.S)
    typ, pos = None, []
    faktor = 1.0 if filed >= WERT_IN_DOLLAR_AB else 1000.0
    for x in xmls:
        try:
            root = ET.fromstring(x.strip())
        except ET.ParseError:
            continue
        tag = root.tag.split("}")[-1]
        if tag == "edgarSubmission":
            typ = _txt(root, "amendmentType") or typ
            if (_txt(root, "isAmendment") or "").lower() not in ("true", "y", "1"):
                typ = None
        elif tag == "informationTable":
            for it in root:
                if it.tag.split("}")[-1] != "infoTable":
                    continue
                g = {c.tag.split("}")[-1]: c for c in it}
                sh = {c.tag.split("}")[-1]: (c.text or "").strip() for c in g.get("shrsOrPrnAmt", [])}
                try:
                    wert = float(_txt(it, "value") or 0) * faktor
                    stk = float(sh.get("sshPrnamt") or 0)
                except ValueError:
                    continue
                pos.append([(_txt(it, "cusip") or "").upper(), _txt(it, "nameOfIssuer") or "", _txt(it, "titleOfClass") or "",
                            wert, stk, sh.get("sshPrnamtType") or "SH", (_txt(it, "putCall") or "").title() or None])
    return {"typ": typ, "pos": pos}


def meldung(cik: int, acc: str, filed: str) -> dict:
    p = DIR / f"m_{acc}.json"
    if p.exists():
        return json.loads(p.read_text())
    txt = _get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{acc}.txt").decode("utf-8", "ignore")
    out = positionen_lesen(txt, filed)
    p.write_text(json.dumps(out))
    return out


def quartale(mgr: tuple, refresh: bool = True) -> dict[str, dict]:
    """{Stichtag: {"filed": Erstmeldung, "nach": spaeteste Ergaenzung, "pos": {(cusip, put_call): [name, klasse, wert, stueck, art]}}}."""
    liste = [(cik, r) for cik in mgr[3] for r in meldungen(cik, refresh)]
    with ThreadPoolExecutor(WORKER) as ex:
        inhalt = list(ex.map(lambda x: meldung(x[0], x[1]["acc"], x[1]["filed"]), liste))
    q: dict[str, dict] = {}
    for (_cik, r), m in sorted(zip(liste, inhalt), key=lambda z: (z[0][1]["period"], z[0][1]["filed"])):
        per = r["period"]
        ersatz = r["form"] == "13F-HR/A" and (m["typ"] or "").upper().startswith("RESTATEMENT")
        if not m["pos"]:
            continue                       # Meldung ohne Positionstabelle (z. B. nur Deckblatt geaendert)
        if per not in q:
            q[per] = {"filed": r["filed"], "nach": r["filed"], "pos": {}}
        elif r["form"] == "13F-HR":
            continue                       # zweite Erstmeldung desselben Stichtags (Nummernwechsel): erste gilt
        elif ersatz:
            q[per] = {"filed": q[per]["filed"], "nach": r["filed"], "pos": {}}   # Neufassung ersetzt alle Positionen
        else:
            q[per]["nach"] = r["filed"]    # NEW HOLDINGS: ergaenzt (z. B. zunaechst vertraulich behandelte Kaeufe)
        for cus, name, kl, wert, stk, art, pc in m["pos"]:
            a = q[per]["pos"].setdefault((cus, pc), [name, kl, 0.0, 0.0, art])
            a[2] += wert
            a[3] += stk
    return q


# ------------------------------------------------------------------ Zuordnung CUSIP -> Ticker
def _norm(n: str) -> str:
    import anleihen
    return anleihen._norm((n or "").replace("'", "").replace("\u2019", ""))   # "Moody's" -> "moodys" wie in der Meldung


ALLGEMEIN = {"international", "american", "global", "group", "financial", "technologies", "technology", "systems", "industries",
             "corporation", "holdings", "energy", "capital", "partners", "services", "first", "united", "national", "general",
             "health", "pharmaceuticals", "resources", "brands", "trust", "realty", "properties", "communications", "new", "del"}


def _woerter(n: str) -> set[str]:
    return {w for w in _norm(re.sub(r"\(.*?\)", "", n)).split() if len(w) >= 4 and w not in ALLGEMEIN}


def _klasse(s: str) -> str | None:
    m = re.search(r"\b(?:CL|CLASS|SER|SERIES)\s*([A-C])\b", (s or "").upper())
    return m.group(1) if m else None


def zuordnung(alle_q: dict[str, dict[str, dict]], firmen_px: dict[str, pd.Series], namen: dict[str, str]) -> dict[str, str]:
    """CUSIP -> Ticker ueber Namensanfang und Kurs (siehe Kopf)."""
    import collections
    beob = collections.defaultdict(list)   # cusip -> [(stichtag, preis, name, klasse)]
    for q in alle_q.values():
        for per, x in q.items():
            for (cus, pc), (name, kl, wert, stk, art) in x["pos"].items():
                if pc is None and art == "SH" and stk > 0 and wert > 0 and cus:
                    beob[cus].append((per, wert / stk, name, kl))
    wort = collections.defaultdict(set)
    voll = {}
    for t, n in namen.items():
        voll[t] = _norm(re.sub(r"\(.*?\)", "", n))
        for w in _woerter(n) | ({voll[t].split()[0]} if voll[t] else set()):
            wort[w].add(t)
    out = {}
    for cus, obs in beob.items():
        varianten = {_norm(o[2]) for o in obs} - {""}   # Namensschreibweisen aller Verwalter fuer diese CUSIP
        if not varianten:
            continue
        kand = set().union(*[wort.get(w, set()) for o in obs for w in _woerter(o[2])])
        kand |= {t for t, v in voll.items() if v and any(nm == v or nm.startswith(v + " ") for nm in varianten)}
        obs.sort(key=lambda o: o[0])
        juengste = list({o[0]: o[1] for o in obs}.items())[-8:]
        kl = next((k for k in (_klasse(o[3]) for o in reversed(obs)) if k), None)
        gut = []
        for t in kand:
            tk = _klasse(namen[t].replace("(", " ").replace(")", " "))
            if kl and tk and kl != tk:
                continue
            px = firmen_px.get(t)
            if px is None or px.empty:
                continue
            treffer = 0
            for per, preis in juengste:   # Monatskurse sind dividendenbereinigt: nur die letzten Stichtage vergleichen
                v = px.get(pd.Period(per, "M"))
                if v is not None and v > 0 and abs(preis / v - 1) <= 0.05:
                    treffer += 1
            # gleicher Name bzw. Name der Firma als Wortanfang (mind. 2 Woerter, z. B. "capital one" in "capital one finl")
            exakt = any(nm == voll[t] or (len(voll[t].split()) >= 2 and nm.startswith(voll[t] + " ")) for nm in varianten)
            if treffer >= (1 if exakt else 2):
                gut.append((treffer + (5 if exakt else 0), t))
        if gut:
            gut.sort(reverse=True)
            if len(gut) == 1 or gut[0][0] > gut[1][0]:
                out[cus] = gut[0][1]
    return out


def einheit_pruefen(q: dict[str, dict], c2t: dict[str, str], firmen_px: dict[str, pd.Series]) -> list[str]:
    """Manche Verwalter melden den Wert entgegen der Vorgabe in Dollar statt Tausend (oder umgekehrt). Kurs laut
    Meldung (Wert / Stueck) der zugeordneten Positionen gegen den Monatsschlusskurs: liegt der Median beim
    1000-Fachen bzw. Tausendstel, wird die Meldung umgerechnet. Rueckgabe: korrigierte Stichtage."""
    import numpy as np
    neu = []
    for per, x in q.items():
        m = pd.Period(per, "M")
        r = []
        for (cus, pc), (_n, _k, wert, stk, art) in x["pos"].items():
            t = c2t.get(cus)
            px = firmen_px.get(t) if t else None
            if pc is None and art == "SH" and stk > 0 and px is not None and m in px.index and px[m] > 0:
                r.append(wert / stk / px[m])
        if len(r) < 3:
            continue
        med = float(np.median(r))
        f = 1 / 1000 if 300 <= med <= 3000 else 1000 if 1 / 3000 <= med <= 1 / 300 else None
        if f:
            for a in x["pos"].values():
                a[2] *= f
            neu.append(per)
    return neu


# ------------------------------------------------------------------ Auswertung
def depot(x: dict, c2t: dict[str, str]) -> tuple[list, list, float]:
    """Aktienpositionen (ohne Optionen) zusammengefasst je Ticker bzw. CUSIP: [[schluessel, ticker, name, klasse, wert, stueck]],
    Optionen getrennt, Gesamtwert der Aktien."""
    akt, opt = {}, []
    for (cus, pc), (name, kl, wert, stk, art) in x["pos"].items():
        if art != "SH":
            continue
        t = c2t.get(cus)
        if pc:
            opt.append([t, name, pc, round(wert), round(stk)])
            continue
        k = t or cus
        a = akt.setdefault(k, [k, t, name, kl, 0.0, 0.0])
        a[4] += wert
        a[5] += stk
    ges = sum(a[4] for a in akt.values())
    return sorted(akt.values(), key=lambda a: -a[4]), sorted(opt, key=lambda o: -o[3]), ges


def vergleich(jetzt: list, vorher: list | None) -> dict[str, tuple[str, float | None]]:
    """Aenderung je Position gegen das Vorquartal: neu, aufgestockt (+x %), reduziert (-x %), unveraendert."""
    v = {a[0]: a for a in (vorher or [])}
    out = {}
    for a in jetzt:
        b = v.get(a[0])
        if vorher is None:
            out[a[0]] = ("?", None)
        elif b is None or b[5] <= 0:
            out[a[0]] = ("neu", None)
        else:
            d = (a[5] / b[5] - 1) * 100
            out[a[0]] = ("+" if d > 0.5 else "-" if d < -0.5 else "=", round(d, 1))
    return out


def main(out: Path = OUT, refresh: bool = True) -> int:
    t0 = time.time()
    import aktien_signal as asg
    fi = json.loads((out / "firmen_index.json").read_text())
    namen = {f["t"]: f.get("n") or f["t"] for f in fi["firms"] if asg.us_firma(f)}
    firmen_px = {}
    for p in sorted((out / "firmen").glob("*.json")):
        for x in json.loads(p.read_text())["firms"]:
            if x["t"] in namen:
                firmen_px[x["t"]] = asg._monatsreihe((x.get("fv") or {}).get("px"))
    alle_q, fehler = {}, []
    for mgr in MANAGER:
        try:
            alle_q[mgr[0]] = quartale(mgr, refresh)
        except Exception as e:
            fehler.append(f"{mgr[1]}: {type(e).__name__} {str(e)[:80]}")
    c2t = zuordnung(alle_q, firmen_px, namen)
    umgerechnet = {}
    for key, q in alle_q.items():
        k = einheit_pruefen(q, c2t, firmen_px)
        if k:
            umgerechnet[key] = k
    if umgerechnet:   # Zuordnung erneut: Kursvergleich jetzt mit richtiger Einheit
        c2t = zuordnung(alle_q, firmen_px, namen)
    mgr_out, hist = [], {}
    for key, person, fonds, ciks in MANAGER:
        q = alle_q.get(key)
        if not q:
            continue
        pers = sorted(q)
        dep = {per: depot(q[per], c2t) for per in pers}
        hist[key] = {per: {"filed": q[per]["filed"], "nach": q[per]["nach"],
                           "t": {a[1]: round(a[4] / dep[per][2] * 100, 3) for a in dep[per][0] if a[1] and dep[per][2] > 0}}
                     for per in pers}
        per = pers[-1]
        akt, opt, ges = dep[per]
        vor = dep[pers[-2]][0] if len(pers) > 1 else None
        ae = vergleich(akt, vor)
        weg = [[b[1], b[2], round(b[4] / dep[pers[-2]][2] * 100, 2)] for b in (vor or [])
               if b[0] not in {a[0] for a in akt} and dep[pers[-2]][2] > 0]
        mgr_out.append({
            "id": key, "person": person, "fonds": fonds, "ciks": ciks, "stand": per, "eingereicht": q[per]["filed"],
            "ergaenzt": q[per]["nach"] if q[per]["nach"] != q[per]["filed"] else None, "wert": round(ges), "n": len(akt),
            "quartale": len(pers), "erstes": pers[0],
            "pos": [[a[1], a[2], a[3], round(a[4] / ges * 100, 2) if ges else None, round(a[4]), round(a[5]),
                     ae[a[0]][0], ae[a[0]][1]] for a in akt],
            "verkauft": sorted(weg, key=lambda w: -w[2]), "optionen": opt[:30]})
    # Quartalsuebersicht wie Dataroma: juengster Stichtag, den die meisten gemeldet haben
    per_neu = pd.Series([m["stand"] for m in mgr_out]).mode().iloc[0] if mgr_out else None
    kauf, verk, gehalten = {}, {}, {}
    for m in mgr_out:
        if m["stand"] != per_neu:
            continue
        for t, _name, _kl, pct, _w, _s, art, d in m["pos"]:
            if not t:
                continue
            g = gehalten.setdefault(t, {"n": 0, "pct": 0.0, "wer": []})
            g["n"] += 1
            g["pct"] += pct or 0
            g["wer"].append([m["id"], pct])
            if art == "neu" or (art == "+" and d is not None):
                zu = (pct or 0) if art == "neu" else (pct or 0) * d / (100 + d)
                k = kauf.setdefault(t, {"n": 0, "pct": 0.0, "wer": []})
                k["n"] += 1
                k["pct"] += zu
                k["wer"].append([m["id"], art, d, pct])
            elif art == "-" and d is not None:
                ab = (pct or 0) * -d / (100 + d) if d > -100 else 0
                v = verk.setdefault(t, {"n": 0, "pct": 0.0, "wer": []})
                v["n"] += 1
                v["pct"] += ab
                v["wer"].append([m["id"], art, d, pct])
        for t, _name, pct in m["verkauft"]:
            if t:
                v = verk.setdefault(t, {"n": 0, "pct": 0.0, "wer": []})
                v["n"] += 1
                v["pct"] += pct
                v["wer"].append([m["id"], "weg", -100.0, 0])

    def rang(dct, n=25):
        return [[t, x["n"], round(x["pct"], 2), x["wer"]] for t, x in sorted(dct.items(), key=lambda z: (-z[1]["n"], -z[1]["pct"]))[:n]]
    (out / "superinvestoren.json").write_text(ds.to_json({
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "quartal": per_neu,
        "quelle": "SEC 13F-HR (Positionstabellen der Meldungen)", "manager": mgr_out,
        "kaeufe": rang(kauf), "verkaeufe": rang(verk), "meist": rang(gehalten, 40),
        "zuordnung_n": len(c2t), "fehler": fehler, "umgerechnet": umgerechnet,
        "spalten": ["Ticker", "Name", "Gattung", "Anteil %", "Wert $", "Stück", "Änderung", "Änderung %"]}), encoding="utf-8")
    hist_path = DIR / "verlauf.json"
    hist_path.write_text(json.dumps(hist))
    print(f"Superinvestoren: {len(mgr_out)} von {len(MANAGER)} Verwaltern, Quartal {per_neu}, {len(c2t)} Wertpapiere zugeordnet"
          + (f", Fehler: {'; '.join(fehler)}" if fehler else "") + f" · {time.time() - t0:.0f} s", flush=True)
    return 1 if len(mgr_out) < len(MANAGER) // 2 else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT))
