# Makro ML Cockpit – Projektstand und Übergabe

Stand: 28.11.2026 (Audit 3). Diese Datei ist für neue Sitzungen gedacht: zuerst lesen, dann weiterarbeiten.

**Wichtig seit 28.11.2026:** Die tägliche Aufgabe rechnet und veröffentlicht aus `/home/user/cockpit-live` mit dem eingefrorenen
Code-Stand e2f25c6, bis der Nutzer eine neue Veröffentlichung freigibt. Audit 2 (Unternehmensbewertung, 79a4c4b) und Audit 3
(Modellauswahl, Branch `audit3-umsetzung`, Registrierung 7e59694) sind noch nicht veröffentlicht.

## Wo liegt was

- **Cockpit (privat, angepinnt):** https://claude.ai/artifact/PKmB9UQBGRjhWc9U3tDCH2
- **Repo / Branch:** `r8c6pn8ymg-netizen/test-123`, Branch `claude/charming-dijkstra-useq92`, Ordner `makro_ml/`
- **Tägliche Aktualisierung:** geplante Aufgabe „Makro ML Cockpit aktualisieren“, Mo–Fr 07:47 (Europe/Berlin).
  Sie läuft in der **ursprünglichen Sitzung** (`session_01Wa5ThyMmVEhU7BLeXRc8r6`, Aufgabe `trig_01WSt8ry3x8iwnqhqJ5fcffR`)
  und veröffentlicht unter derselben URL. Diese Sitzung nicht löschen oder archivieren, sonst stoppt das Update.

| Datei | Zweck |
|---|---|
| `pipeline.py` | Makro-ML-Modelle (FRED- und ALFRED-Variante), Schlusstest, Statistik-Tests, CFTC, Zinseinpreisung |
| `factors.py` | Faktor-Portfolio Carry/Value/Momentum seit 1977, alle 7 Faktor-Auswahlen, Robustheit |
| `consensus.py` | Konsens-Test (Makro + Faktor + CFTC, gegen USD und relativ) – nur Forschung, nicht im Cockpit |
| `research/trend_volcarry.py` | Trendfolge + Carry mit Bremse, Test nach `research/VORAB_REGISTRIERUNG_trend_carry.md` – verworfen |
| `research/hoch_tief_52w.py` | 52-Wochen-Hoch/-Tief nach `research/VORAB_REGISTRIERUNG_52w.md`; läuft täglich in der Pipeline |
| `research/nachbau_stichprobe.py` | Unabhängiger Nachbau einer Stichprobe angezeigter Makro-Modelle (Vergleich DA und Roh-Ausgabe) |
| `research/nachbau_rest.py` | Unabhängiger Nachbau der übrigen Modell-Arten (Profi-Faktoren, Länder-Differenzen, ALFRED) |
| `research/turning_points.py` | Wendepunkt-Analyse mit TradingView-CSV-Exporten – nur Forschung |
| `termine.py` | Termine der Woche: US-Termine von Census, BEA, Fed (G.17) und FRED-Kalender (BLS), offizielle Uhrzeiten, ISM-PMI nach Regel, letzte Werte aus FRED; Zinsentscheide der 8 Notenbanken (Liste Stand 20.11.2026, bis Ende 2027) |
| `pruefe_termine.py` | Unabhängige Gegenprüfung: lädt die offiziellen Seiten selbst und vergleicht jeden Notenbank- und US-Termin (Exit-Code 1 bei Abweichung); läuft täglich nach der Pipeline |
| `pruefe_cockpit.js` | Öffnet die Seite in allen sieben Reitern (Desktop/Handy), meldet JavaScript-Fehler, prüft „Kein belastbares Signal“ und den Hinweis auf veraltete Daten; läuft täglich vor dem Veröffentlichen, bei Fehler wird nicht veröffentlicht |
| `auswahl.py` | Audit 3: Prüfregel der Vorab-Registrierung (Binomial- und McNemar-Test auf nicht überlappenden Fenstern, Benjamini-Yekutieli q = 0,10), Einfrieren (`--einfrieren`, einmalig), Nachtest-Urteil, Vorwärtsprotokoll mit Hash-Kette |
| `research/VORAB_REGISTRIERUNG_modellauswahl.md` | Audit 3: verbindliche Regeln (Commit 7e59694), dazu `QUELLENPRUEFUNG_audit3.md`, `PRUEFPROTOKOLL_abnahme_audit3.md` |
| `research/auswahl_eingefroren.json` | Audit 3: eingefrorene Liste der belastbaren Modelle (wird nie neu bestimmt) |
| `data_sources.py` | Abruf FRED, ALFRED (ohne Key), BIS, EZB, SIPRI, CFTC; Cache in `cache/` |
| `cockpit.html` | Oberfläche; lädt `data_fred.json`, `data_alfred.json`, `factors.json`, `termine.json` (4. Reiter „Termine“), 5. Reiter „Statistik“ lädt `stats_index.json`, `stats/<id>.json`, `strategie.js` |
| `returns_stats.py` | Reiter Statistik: 46 Instrumente (Aktien, Anleihen, Rohstoffe, Währungen, Krypto, VIX) über yfinance bzw. FRED; Verteilung, Tests, VaR/ES, Live-Rang, Walk-Forward-VaR mit Kupiec. Definitionen: `SPEC_STATISTIK.md` |
| `strategie.js` / `strategie_ref.py` | Strategie-Tester im Browser (Regeln frei wählbar) und unabhängige Python-Gegenrechnung für die Tests |
| `../tests/test_makro_ml.py` | Selbsttests (Lecks, Fristen, Euro ab 1999, Kosten, Phantom-Monat) |

Neu rechnen: `cd makro_ml && python3 -W ignore pipeline.py` (warm ca. 20–25 Min., mit kaltem SEC-Zwischenspeicher bis ca. 2 Std., Exit-Code 1 = ein Teil ist fehlgeschlagen und zeigt den alten Stand).
Danach `cockpit.html` veröffentlichen mit `files` = {`data_fred.json`, `data_alfred.json`, `factors.json`, `termine.json`, `research_52w.json`} jeweils aus `output/`.
Reiter Statistik (seit 21.11. live und Teil der täglichen Aufgabe): nach der Pipeline `python3 returns_stats.py`, dann zusätzlich `strategie.js`, `stats_index.json`, `stats/<id>.json` veröffentlichen (ca. 50 MB, Grenze je Veröffentlichung 64 MB). Das Artifact hat die Fähigkeit `downloads` (HTML-Bericht); sie bleibt bei jeder Veröffentlichung ohne `capabilities` erhalten.
Tests: `python3 -m pytest tests/test_makro_ml.py -q` – erst **nach** einem Pipeline-Lauf, sonst werden sie mangels Cache übersprungen („skipped“ heißt nicht bestanden).

## Ergebnisse (nach allen Korrekturen)

- **Audit 3 – Modellauswahl nach Vorab-Registrierung (28.11.2026, Registrierung 7e59694):** Von 6.528 echten
  ALFRED-Kandidaten besteht **kein** Modell die Prüfregel (Binomial- und McNemar-Test auf nicht überlappenden Fenstern,
  Auswahlzeitraum 2008–2021, Benjamini-Yekutieli q = 0,10; BH-Vergleich ebenfalls 0; Zufallskontrolle 0 von 2.304).
  Kleinster p-Wert der Doppelbedingung 0,0039 (EUR CPI-Diff, 45 Tage) gegen eine BY-Schwelle von 1,6·10⁻⁶; unkorrigiert
  liegen nur 1,2 % der Kandidaten unter 0,05. FRED-Gegenprüfung: ebenfalls 0. Die eingefrorene Liste
  (`research/auswahl_eingefroren.json`) ist leer → Hauptanzeige „Kein belastbares Signal“, kein Nachtest, kein
  Ensemble-Backtest. Realitäts-Check (Welch, Holm): nur NZD „Hinweis: über Zufall“ (p Holm 0,018), ausdrücklich kein Nachweis.
  Die Abschnitte unten (Stand 20.11.) beschreiben die frühere Auswahl (beste 50 je Währung, Stufen A/B), die damit ersetzt ist.

- **Makro ML (Stand 20.11., ALFRED):** Ø Trefferquote aller Kandidaten ≈ 50 %. **Auswahl-Effekt:** Nach der Auswahl der besten
  erreichen echte Modelle Ø 57,1 %, reine Zufallsmodelle aber auch 54,9 %; im Schlusstest 2022+ bleiben 53,5 % (Zufall 49,5 %).
  Die DA in der Tabelle ist also geschönt, das steht jetzt im Cockpit. Signifikant im Schlusstest nur **AUD** (t-Test p ≈ 0,004,
  nach Bonferroni für 8 Währungen ≈ 0,03). Ensemble JPY nicht mehr signifikant (p ≈ 0,11, vorher 0,04). Nach FDR kein Einzelmodell.
- **Kalibrierung (20.11.):** Roh-Wahrscheinlichkeiten waren stark überzeichnet (bei „20 %“ stieg die Währung in ~50 von 100
  Fällen, bei „81 %“ in ~53). Jetzt p_kal = sigmoid(b·logit(p)) je Horizont-Gruppe, **b ≥ 0** (nie Richtungsumkehr).
  Prüfung 1: b nur aus Fällen mit Ergebnis vor 2016, Test ab 2016: Brier roh 0,256 → kalibriert 0,250 = Durchschnitt.
  Prüfung 2: ausgewählte Modelle (Auswahl 2008–2021) im Schlusstest ab 2022: roh 0,255 → kalibriert 0,250, Durchschnitt 0,249,
  Richtung 52,9 %. Also auch für die besten Modelle steckt in der Prozentzahl kein Wissen, nur in der Richtung ein wenig.
- **ALFRED vs. FRED:** PAYEMS und Handelsbilanz sahen mit korrigierten Daten geschönt aus; Kernaussagen gleich. Standardansicht = ALFRED.
- **Faktor-Portfolio 1977–2026 (nach 5 Bp Kosten, Gleichstände geteilt):** Kombi Sharpe 0,53 (p < 0,001), Carry 0,51, Value 0,18,
  Momentum 0,10. Vor 2000 Kombi 0,83, seit 2000 0,25, ab 2022 −0,39. Seit 2015: Kombi −0,14, Carry +0,17.
  Realistische Erwartung: Median aller Einstellungen seit 2000 ≈ 0,19.
  Ab ~20 Bp Kosten ist der Vorteil seit 2000 weg. Walk-Forward-Umgewichtung („Adaptiv“) ist schlechter als fest.
- **CFTC:** als Gegensignal nicht belegt (1990–2014 Verlust), nur als Warnhinweis bei Extremen.
- **Konsens/Ampel:** bringt keinen belastbaren Zusatznutzen (wenige Trades, nach Mehrfachtest-Korrektur nicht signifikant) → bewusst **nicht** gebaut.
- **Ergänzt 20.11. (Abgleich Zinscapital-Bericht):** Leitzinsen im Faktor-Ranking tagesaktuell (BIS). Neue Makro-Kandidaten:
  Kern-PCE (Ø DA 51,5 %, ähnlich gut wie Kern-CPI und weitgehend dieselbe Information), realer Einzelhandel und Erzeugerpreise
  (≈ 49 %, kein Vorteil, werden vom Filter fast nie ausgewählt). Gesamtbild unverändert, nach FDR weiterhin kein Einzelmodell.
  PMIs und Konsensprognosen sind kostenpflichtig; TradingView-/Investing-Kalender haben keine offene Schnittstelle.
- **Aktuelle Kurse (20.11.):** Fed-Kurse (H.10) kommen mit ~1 Woche Verzug. Für den aktuellen Stand (Faktor-Rangliste,
  52-Wochen-Status) werden sie mit den täglichen EZB-Referenzkursen verlängert (`data_sources.live_prices`): nur die Veränderung
  seit dem letzten Fed-Tag wird übernommen (Verkettung), die Fed-Historie bleibt unverändert. Faktor-Backtest und 52-Wochen-Historie
  nutzen nur Fed-Kurse; **Makro-ML (FRED/ALFRED) und der Statistik-Reiter nutzen für die letzten Tage ebenfalls die verketteten
  EZB-Kurse** (Korrektur Audit 3, F3 – die frühere Aussage „nur Fed-Kurse“ war falsch). EODHD geprüft, aber verworfen (Key müsste offen in der URL stehen).
- **Unabhängiger Nachbau Makro ML (20.11., `research/nachbau_stichprobe.py`):** 24 angezeigte Modelle (je Währung 3, FRED,
  US-Reihen + CPI-Diff, Horizonte 30–240 Tage) mit eigenem Code und scikit-learn nachgebaut: Trefferquote und heutige
  Roh-Ausgabe bei allen 24 identisch. Ergänzung `research/nachbau_rest.py`: Profi-Faktoren (CFTC, REER, Momentum, VIX),
  alle übrigen Länder-Differenzen und die ALFRED-Variante, 44 Modelle, ebenfalls alle identisch (insgesamt 68 von 68).
  Nicht in der Stichprobe, weil zurzeit kein Modell angezeigt wird: Rohstoffe, EXPORTS, ALFRED-PPIACO/OPHNFB.
- **Gesamtprüfung 20.11.:** Unabhängige Nachrechnung Carry (eigener Code): Sharpe 0,51 vs. Cockpit 0,51, seit 2000 0,32 vs. 0,33; Newey-West mit
  statsmodels t = 3,71 vs. 3,71. Gefunden: Bei gleichen Werten an der Grenze entschied die Spaltenreihenfolge zufällig
  (z. B. Mai 2016 CAD statt GBP vor dem Brexit); jetzt teilen sich gleichauf liegende Währungen den Platz. Behoben: Absturz am Monatsletzten (ALFRED-Datenstand doppelt), laufender Monat zählte im Faktor-Backtest als voller
  Monat (jetzt 598 statt 599 Monate, Ergebnis unverändert), NaN in JSON, heutige US-Termine morgens als „fehlt“ markiert.
- **Prüfung 20.11. (Termine + Zinscapital-Abgleich):** FRED-Kalender hat teils Einstellzeiten und Doppel-Einträge
  (Industrieproduktion/Baubeginne 24./25.11.), deshalb offizielle Kalender. Marktwerte gegen PDF: US-Renditen, VIX, SOFR, HY-OAS
  identisch; Öl (er: Futures, FRED: Spot) und EUR/USD (andere Fixing-Uhrzeit) weichen leicht ab. Leitzinsen identisch.
- **Trendfolge & Carry mit Bremse (20.11., vorab registriert, `research/`):** Trendfolge 1977– Sharpe 0,55 (hoch signifikant),
  aber seit 2000 0,21 und Forward-Test 2022+ −0,10 → nach Regel nicht übernommen. Carry mit Volatilitäts-Bremse schlechter als
  Carry (Alpha negativ, Hebel bis 10,7×) → verworfen. Nicht erneut mit anderen Einstellungen versuchen (wäre Überoptimierung).
- **52-Wochen-Hoch/-Tief (20.11., vorab registriert):** Nach einem 52W-Tief fällt die Währung kurzfristig eher weiter
  (1 Woche Ø 0,22 %, 56 % statt 50 %; nahe Tief 1 Monat Ø 0,28 %), Holm-korrigiert signifikant, alle Zeiträume gleiche
  Richtung – aber seit 2015 fast null. Hochs: nichts belegt. Als Hinweis im Faktor-Reiter (`research_52w.json`, täglich).
- **Wendepunkte:** mit keinem Signal vorhersagbar (Vorhersage 49–52 %). Gute Treffer an Wenden (CFTC, umgedrehtes Momentum) sind Rückblick-Effekte.
  Optimieren auf einen Wendepunkt: 100 % dort, 51 % anderswo → Überoptimierung.

- **Reiter Statistik (21.11.):** SPY Weekly seit 1993 passt zum Vorbild-Screenshot (Sigma 2,36 %, Vola 17,0 %,
  beste/schlechteste Woche 28.11.08 / 10.10.08, Schiefe −0,58, Kurtosis 6,5). Walk-Forward-VaR (156/52 Wochen, rollierend):
  95 %-VaR 102 Verletzungen statt 80 erwartet, 99 % 38 statt 16 (Kupiec p 0,017 / < 0,001) → die Normal-/Historien-VaR
  unterschätzt das Risiko. Unabhängige Gegenrechnung des Strategie-Testers (JS vs. Python) in 9 Regel-Kombinationen identisch.

## Grundsätze, an die wir uns halten

1. Keine Daten vor ihrer Veröffentlichung (Fristen gegen ALFRED gemessen, Quartalswerte erst ab Quartalsende).
2. Regeln vorab festlegen, nicht nach Ergebnis auswählen; Zweier-Faktor-Kombinationen sind als „eigene Filterung“ markiert.
3. Jede Neuerung: Schlusstest, Zufalls-/Placebo-Vergleich, Mehrfachtest-Korrektur, Kosten, Selbstprüfung.
4. Ergebnisse ehrlich berichten, auch wenn sie schlechter werden.

## Offen / mögliche nächste Schritte

- **Notenbank-Termine** in `termine.py` sind abgeschrieben und reichen bis Ende 2027; die Pipeline warnt 60 Tage vorher. RBNZ-Seite blockt Abrufe (403).
- **Kalender mit Prognosen:** kostenlos und erlaubt gibt es keinen. Günstigste saubere Option: financecalendar.com Starter (9,99 $/Jahr, Prognosen 10 Länder, US-Konsens 12 Reihen). High Yield bewusst weggelassen (FRED nur 3 Jahre).

- Optionsdaten (Risk Reversals) und Konsensprognosen (Überraschungs-Indizes) wären die nächsten Datenquellen, sind aber kostenpflichtig.
- OECD-Revisionsdatenbank für Länderdaten vor 2018 (optional, geringer Nutzen erwartet).
