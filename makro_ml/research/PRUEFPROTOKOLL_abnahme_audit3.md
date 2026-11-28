# Prüfprotokoll Abnahme Audit 3 (FX-Modellauswahl, Etiketten, Urteile, Kosten, Kennzeichnung, Cache-Rückgriffe)

**Status: FERTIGE VORLAGE (28.11.2026) – Abschnitt 0 teilweise ausgefüllt, Rest bei der Umsetzung.** Je Zeile: Ergebnis, Zahl/Beleg, bestanden ja/nein.
Bei einem nicht bestandenen Kriterium: anhalten, dem Nutzer berichten, nicht selbst weiter ändern.

## 0. Ausgangslage und Sicherung
| Nr. | Prüfung | Kriterium | Ergebnis |
|---|---|---|---|
| 0.1 | Git vor Beginn | Hauptverzeichnis `claude/charming-dijkstra-useq92` auf 79a4c4b, sauber; Arbeit nur in `/home/user/audit3`, Branch `audit3-umsetzung` | bestanden: Haupt `claude/charming-dijkstra-useq92` 79a4c4b sauber; `/home/user/audit3` Branch `audit3-umsetzung` auf 79a4c4b angelegt, sauber (28.11.2026) |
| 0.2 | Sicherung Vorher-Stand | alle Ausgaben (`data_*.json`, `macro_score_*.json`, `factors.json`, `research_52w.json`, `termine.json`, `makro.json`, `status.json`, `stats_index.json`, `stats/`, `firmen_index.json`, `firmen/`, `kurse_index.json`, `kurse/`) mit SHA-256-Liste im Scratchpad | bestanden: Scratchpad `audit3_vorher/` (Ausgaben Hauptverzeichnis, Audit-2-Abnahmeausgabe, Zwischenspeicher), 7.834 Dateien in `MANIFEST_sha256.txt`, 497 MB |
| 0.3 | Rohtabelle | alle Kandidaten beider Varianten: wöchentliche Walk-Forward-Wahrscheinlichkeit, Treffer, naive Prognose, Ergebnisdatum, heutige Rohprognose | bestanden: `audit3_vorher/rohtabelle_79a4c4b.pkl`, 2 × 8.832 Modelle (je Variante 6.528 echt + 2.304 Zufall), eingefrorene Eingaben (Netz gesperrt, Tag 28.11.2026); zwei getrennte Läufe bitgleich, SHA-256 52fc4f0da6b8544e5051236f856715d224b3c4c19d487b86d8a6d8f562616ba3. Naive Prognose je Woche ist nicht enthalten (gibt `run_model` nicht zurück) – sie wird bei der Umsetzung mit der neuen Funktion erzeugt und separat auf Gleichheit mit der bisherigen Regel geprüft |
| 0.4 | Audit-2-Referenzlauf | `firmen`-Ausgabe mit dem Code von 79a4c4b auf eingefrorenem Cache (Kopie) als Vergleichsbasis | bestanden: zwei Läufe des Codes 79a4c4b direkt nacheinander auf identischen Kopien des Zwischenspeichers (`ref_firmen_1/2`): 503 Firmen, gleiche 2 ohne Daten (HONA, VYLR); Jahreswerte 503/503 identisch; einziger Unterschied: erwartetes KGV bei 7 Firmen (Yahoo-Analystenschätzung live). Gegen die Audit-2-Abnahmeausgabe: ebenfalls nur erwartetes KGV (6 Firmen). Hinweis: am Wochenende identische Kurse; an Handelstagen können sich auch kursabhängige Werte zwischen Läufen ändern – Vergleich A2-4 daher Lauf-gegen-Lauf zur selben Zeit |
| 0.5 | Quellenprüfung | `QUELLENPRUEFUNG_audit3.md` vollständig; keine offene Abweichung, die eine Berechnung betrifft | bestanden: `QUELLENPRUEFUNG_audit3.md` ausgefüllt; keine Abweichung stellt eine Berechnung oder die Methodik infrage; Präzisierungen Q3 (nur Text) und Q6 (Wortlaut M4); ungeklärt Q4c, Q7 (Veröffentlichungstag), Q8 (Original), Originalartikel Q9–Q15 |
| 0.6 | Registrierung | Freigabe des Nutzers, Commit der Registrierung **vor** jeder Auswertung mit Ergebnis ab 2022; Hash notiert | freigegeben am 28.11.2026; Registrierung committet auf `audit3-umsetzung` vor jeder Auswertung mit Ergebnis ab 2022 – Commit-ID siehe Git-Historie, wird bei der Umsetzung hier und in `data_alfred.json` eingetragen |

## 1. Nachweis „keine künstliche Verbesserung“
| Nr. | Prüfung | Kriterium | Ergebnis |
|---|---|---|---|
| T1 | Modellrechnung unverändert | Rohtabelle (0.3) nach Umsetzung bitgleich für alle Kandidaten beider Varianten | |
| T2 | Auswahl sieht 2022+ nicht | Ergebnisse ab 2022 in der Rohtabelle vertauscht/umgedreht → Auswahl identisch; Code-Prüfung: Auswahlfunktion erhält nur Fälle mit Ergebnis < 01.01.2022 | |
| T3 | Familie vollständig | gespeicherte Familiengröße = Zahl der tatsächlich gerechneten echten ALFRED-Kandidaten; keine FRED-Modelle in der Familie | |
| T4 | Zufallskontrolle | Regel auf Zufallsmodelle: Ergebnis berichtet; synthetisches Rauschen → „Kein belastbares Signal“ | |
| T5 | echtes Signal wird erkannt | synthetisches Signal bekannter Stärke wird ausgewählt | |
| T7 | Registrierung vor Auswertung | Hash in `data_alfred.json` = Commit der Registrierung; Commit-Zeit vor der ersten Auswertung mit Ergebnis ab 2022 | |
| T8 | Startpunkt fest | Teilstichprobe beginnt bei der ersten Prognose ab 04.01.2008; kein Code, der andere Startwochen probiert | |

## 2. Unabhängige Referenzprüfungen (`tests/ref_audit3.py`, ohne Projektimporte)
| Nr. | Prüfung | Referenz | Kriterium | Ergebnis |
|---|---|---|---|---|
| R-Import | Unabhängigkeit | Import-Analyse der Datei | kein Projektmodul importiert | |
| R-BY | BY-Korrektur | `statsmodels.multipletests(method="fdr_by")` + Handrechnung 6 p-Werte | gleiche Verwerfungen, angepasste p bis 1e-12 | |
| R-BH | BH (Vergleich) | `multipletests(method="fdr_bh")` + Handrechnung | identisch | |
| R-Holm | Holm | `multipletests(method="holm")` + Handrechnung 4 p-Werte | identisch | |
| R-Binom | Test A | `scipy.stats.binomtest` + Handrechnung kleiner Fall | bis 1e-12 | |
| R-McNemar | Test B | `statsmodels…mcnemar(exact=True)` (einseitig umgerechnet) + Handrechnung 10 Fenster | bis 1e-12 | |
| R-IU | Doppelbedingung | synthetisch: nur A erfüllt, nur B erfüllt, beide erfüllt | nur „beide“ wird ausgewählt | |
| R-Teilstichprobe | Schrittweite | s = ⌈h/7⌉, 7·s ≥ h, keine Überlappung; Handprüfung für h = 10, 35, 300 | | |
| R-Auswahl | Gesamtauswahl | Nachrechnung aus der Rohtabelle mit pandas/scipy/statsmodels | Liste identisch mit Cockpit | |
| R-Größe | Fehlerquote | Simulation (GARCH-t, Trend 0/3 %, Laufzeit 40/229 W, h 10/60/120/300) und Placebo auf echten Reihen, feste Startzahl | Doppelbedingung ≤ 5 % je Zeile; Test A allein wird dokumentiert | |
| R-HH | Hansen-Hodrick (Information) | statsmodels HAC `kernel="uniform"` + Handrechnung | bis 1e-9 | |
| R-NW | Ensemble Newey-West (nur beschreibend) | statsmodels HAC Bartlett, 4 Lags | bis 1e-9 | |
| R-Kosten | Ensemble 5 Bp | Handrechnung 4 Wochen | exakt; 0 Bp = bisheriger Bruttowert; netto ≤ brutto | |
| R-Etikett | F1 | aus `prob` neu mit 52/48 | 0 Abweichungen zu `pred` | |
| R-Heatmap | Anzeige | Zellen aus JSON neu gezählt, mit Playwright von der Seite gelesen | identisch | |
| R-Rückgriff | R1 | simulierter Ausfall einer Quelle in einer Kopie | Eintrag in `status.json`, Hinweis sichtbar, Werte unverändert | |
| R-Protokoll | Vorwärtstest | Hash-Kette: Anhängen ok; veränderter alter Eintrag → Abbruch ohne Veröffentlichung; fehlende Einträge → Abbruch | | |

## 3. Je Korrektur
| Nr. | Kriterium | Ergebnis |
|---|---|---|
| F1 | Etikett aus kalibrierter Wahrscheinlichkeit (52/48); Roh-Richtung nur in der Forschungsliste, beschriftet | |
| F2 | Realitäts-Check-Urteil aus dem Backend (Welch, Auswahlzeitraum, Holm über 8 p-Werte); bei korrigiertem p < 0,05 nur „Hinweis … kein Nachweis“, sonst „nicht von Zufall unterscheidbar“; nie als Nachweis bezeichnet; keine Bewertungslogik mehr in `drawRC` | |
| M1 | Hauptanzeige nur eingefrorene belastbare Modelle; leer → „Kein belastbares Signal“; Bezeichnung „empirisch geprüft, nicht exakt“; Nachtest als „bereits eingesehen – nicht unabhängig“ | |
| M2 | Urteil aus Doppelbedingung je belastbarem Modell (Nachtest-Teilstichprobe), p_W = Bonferroni je Währung, Holm über die Währungen; „im Nachtest signifikant (nicht unabhängig)“ nur bei korrigiertem p_W < 0,05, sonst „nicht statistisch nachgewiesen“; Ensemble nur beschreibend; ohne Modelle „kein Nachtest“; keine Bewertungslogik mehr in `drawVal` | |
| M3 | Ensemble netto 5 Bp als Hauptwert, brutto zum Vergleich, beschriftet | |
| M4 | jede Basis mit `vintage`; 10 US-Reihen „echtzeit“, alle übrigen „aktueller Datenstand“, sichtbar gekennzeichnet; Hinweis auf belegte Revisionen (Arbeitsmarkt, Handel; Q6) | |
| R1 | Rückgriffe in `status.json` (`quelle:<Datei>`), Hinweis in Währungsdaten-, Faktor-, Termin- und Makrodaten-Reiter; Rückgriff-Logik selbst unverändert | |
| F3 | `PROJEKT_STAND.md` korrigiert (Live-Kurse, 7 Reiter, Audit 2, Einfrieren, Registrierung); Ergebniszahlen erst nach Neuberechnung | |
| Q3 | Kommentar `data_sources.py` Z. 136 „14:15 Uhr“ → „ca. 14:10 Uhr MEZ (Konzertation), veröffentlicht ca. 16 Uhr“ (nur Text); Z. 117 und Tooltip bleiben (zutreffend) | |

## 4. Unternehmensbewertung (Audit 2) – vollständig erhalten
| Nr. | Prüfung | Kriterium | Ergebnis |
|---|---|---|---|
| A2-1 | Dateien unberührt | `git diff 79a4c4b` zeigt keine Änderung an `firmen.py`, `berichte.py`, `pruefe_firmen.py`, `kurse.py` | |
| A2-2 | Frontend unberührt | keine Änderung in `cockpit.html` zwischen `window.renderFirmen` und `window.renderMakrodaten` (heute Z. 1559–1888) | |
| A2-3 | Tests unberührt (Ausgangswert 79a4c4b mit Referenzausgabe: 31/31 Audit-2-Tests bestanden, Referenztest lief; gesamt 244 bestanden, 7 xfail, Ruff ohne Befund) | die 31 Audit-2-Tests (`test_firmen_*`, `test_berichte_*`) inhaltlich unverändert (Diff leer) und bestanden; der Referenztest `test_firmen_referenzen_aus_dem_stand` läuft (nicht übersprungen) auf einer Audit-2-Ausgabe | |
| A2-4 | Ausgabe identisch | `firmen_index.json`, `firmen/*.json`, `kurse_index.json`, `kurse/*.json` aus dem neuen Code = Referenzlauf 0.4 (gleicher Cache), abgesehen von Zeitstempeln | |
| A2-5 | SEC-Abgleich (Ausgangswert 79a4c4b, Referenzlauf 28.11.2026: 6.111 Werte, gleich 6.000, abweichend 111, Finanzschulden 270/270, Deckblatt-Aktien 412/412, Exit 0) | `pruefe_firmen.py` vollständig: Exit 0, gleiche Gesamtzeile wie beim Abschluss von Audit 2 (6.111 Werte, 111 abweichend, Finanzschulden 270/270, Deckblatt-Aktien 412/412) – Abweichungen nur mit Ursache (z. B. neue SEC-Meldungen) | |
| A2-6 | `data_sources`-Änderung (R1) | firmen/kurse/berichte-Ausgaben bitgleich mit und ohne simulierten Rückgriff-Protokolleintrag | |

## 5. Gesamt
| Nr. | Prüfung | Kriterium | Ergebnis |
|---|---|---|---|
| G1 | pytest gesamt | 0 fehlgeschlagen; die 7 erwarteten Fehlschläge unverändert; Zahl der bestandenen Tests genannt | |
| G2 | Ruff | ohne Befund | |
| G3 | `pruefe_cockpit.js` | alle Reiter Desktop und Handy OK; zusätzlich „Kein belastbares Signal“ bei leerer Liste, Hinweis auf veraltete Daten | |
| G4 | `pruefe_termine.py` | ALLES OK | |
| G5 | Unbeteiligte Module | `factors.json`, `research_52w.json`, `termine.json`, `makro.json`, `stats/` = Vorher-Stand bei gleichem Cache (ohne Zeitstempel) | |
| G6 | Vorher/Nachher | jede geänderte Kennzahl mit Ursache; Ergebnisse unverändert berichtet, auch „0 belastbare Modelle“ | |
| G7 | Git danach | Diff nur in freigegebenen Dateien; kein Commit/Push ohne Freigabe; Hauptverzeichnis weiter 79a4c4b bis zur Übernahme | |
| G8 | Automatik | weiter eingefroren auf e2f25c6 bis zur gesonderten Freigabe der Veröffentlichung | |
