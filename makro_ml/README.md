# Makro ML Cockpit

FX-Bias (DXY, EUR, JPY, GBP, CHF, CAD, AUD, NZD) aus Makrodaten über 10–300 Tage, dazu
Faktor-Portfolio (Carry, Value, Momentum), Termine der Woche und der Reiter **Statistik** (Rendite-Statistik,
Walk-Forward-VaR-Test und Strategie-Tester für 46 Instrumente). Ausführlicher Stand: `PROJEKT_STAND.md`,
Definitionen des Statistik-Reiters: `SPEC_STATISTIK.md`.

```bash
python3 pipeline.py          # alles neu laden und rechnen (ca. 10 Min.), Exit-Code 1, wenn ein Teil fehlschlägt
python3 pipeline.py --cache  # dasselbe ohne Neudownload
python3 termine.py           # nur die Termine neu
python3 returns_stats.py     # Reiter Statistik: Kurse laden (yfinance/FRED), alle Kennzahlen rechnen (ca. 2 Min.)
python3 returns_stats.py --cache  # dasselbe ohne Neudownload
```

Ergebnis in `output/`: `data_fred.json`, `data_alfred.json`, `factors.json`, `termine.json`, `research_52w.json`.
`cockpit.html` ist die Oberfläche und wird als Claude-Artifact veröffentlicht. Die fünf JSON-Dateien
liegen dort unter genau diesen Namen neben der Seite (`files`: `data_fred.json` → `output/data_fred.json` usw.).

Reiter **Statistik** zusätzlich: `strategie.js` (aus `makro_ml/`), `stats_index.json` und `stats/<id>.json`
(aus `output/`, 46 Dateien, zusammen ca. 50 MB). Tests: `python3 -m pytest tests/test_returns_stats.py tests/test_strategie.py -q`
(offline; der Strategie-Test vergleicht `strategie.js` per Node mit der Python-Gegenrechnung `strategie_ref.py`).

Reiter **Makrodaten**: `makro_daten.py` (läuft in `pipeline.py` mit, einzeln ca. 30 Sek.) schreibt `output/makro.json`
(Inflation, Kerninflation, Leitzins, Realzins, Renditen 2/5/10/30 J, Zinsdifferenz zum USD, Zinskurve, Wachstum,
Arbeitslosenquote, Leistungsbilanz, Rohstoffpreise (18, IWF/FRED, Gold Yahoo), Staatsverschuldung je Währungsraum, ab 1914 je nach Land; Quellen BIS, FRED, EZB,
OECD, Finanzministerium Japan, Bank of England, SNB, Bank of Canada, RBA). Jede Grafik hat
ihre eigene Auswahl (Länder, Laufzeit, Zeitraum, Skala) und ein Fadenkreuz beim Antippen. Veröffentlicht als `makro.json` → `output/makro.json`. Nur Anzeige, keine Modelle.
Die Reiter „Makro ML · FRED/ALFRED“ heißen auf der Seite jetzt „Währungsdaten FRED/ALFRED“.

Reiter **Unternehmensbewertung (Mikro)**: `firmen.py` (läuft in `pipeline.py` mit, ca. 10–15 Min., SEC-Daten 6 Tage zwischengespeichert)
schreibt `output/firmen_index.json` und `output/firmen/<Buchstabe>.json` für alle S&P-500-Firmen (Liste Wikipedia).
Jahreszahlen aus den 10-K-Berichten der SEC (XBRL), Kurse Yahoo (monatlich, split-bereinigt). 20 Kennzahlen (Umsatz, Margen,
Free Cashflow, ROE, Verschuldung, KGV, KUV, KBV, FCF-Rendite, Dividendenrendite …), je mit Zeitraum Max/10/5 J, Bandbreite
(Min/Median/Max) und Fadenkreuz. Bewertung über die Zeit nutzt nur die Erstveröffentlichung ab ihrem Einreichungsdatum
(kein Blick in die Zukunft); die Jahresgrafiken zeigen den zuletzt gemeldeten (ggf. korrigierten) Wert. Nur Anzeige, keine Modelle.
Darüber der Kurschart je Aktie: `kurse.py` (in `pipeline.py`, ca. 3 Min.) schreibt `output/kurse_index.json` (gemeinsame
Zeitachse je Zeiteinheit) und `output/kurse/<Buchstabe>.json` (Kurse in Cent-Differenzen, verlustfrei). Zeiteinheiten 1/5/15/30 Min,
1/2/4/12 Std, 1 Tag, 1 Woche, 1/3/6/12 Monate; Quelle Yahoo (reguläre Handelszeit, split-bereinigt). Stand = letzter
Tageslauf, kein Echtzeitkurs. Die Veröffentlichung ist größer als 64 MB je Vorgang und wird deshalb in zwei Schritten hochgeladen.
Fehlt im letzten SEC-Jahresbericht eine passende Aktienzahl (Meldung je Aktiengattung, z. B. Visa, Berkshire), nimmt
`firmen.py` die Gesamt-Aktienzahl von Yahoo (alle Gattungen umgerechnet, Historie ab ca. 2015), sonst die zuletzt gemeldete
SEC-Aktienzahl; die Seite nennt die Quelle im Hinweis.
Bewertung (KGV, KUV, KBV, FCF- und Dividendenrendite, EV/EBITDA) auf Basis der **letzten 12 Monate**: aus den SEC-Meldungen
der Quartals- (10-Q) und Jahresberichte (letztes Geschäftsjahr + laufendes Jahr bis zum Quartal − gleicher Zeitraum im Vorjahr),
Bilanz zum jüngsten Quartal, jeweils erst ab dem Einreichungstag; fehlt eine Quartalszahl, gilt der zuletzt bekannte Wert.
Abgleich mit Yahoo (80 Firmen): KGV, KUV, KBV im Median 1–2 % Abweichung. Erwartetes KGV: die 90 Tage vor Beginn der
Aufzeichnung stammen aus Yahoos Verlauf der Analystenschätzungen (vor 7/30/60/90 Tagen) mit dem damaligen Kurs.
Weitere Kennzahlen je Aktie: EBIT, EV/EBITDA (Börsenwert + Finanzschulden − Kasse ÷ EBIT + Abschreibungen), Shiller-KGV
(Kurs ÷ Mittel der 10 letzten Jahres-EPS, inflationsbereinigt mit CPI von FRED, ab 10 Jahren Historie), erwartetes KGV
(Kurs ÷ Analystenschätzung `forwardEps` von Yahoo; Verlauf wird ab 27.11.2026 täglich in `cache/forward_pe.json`
aufgezeichnet), Leerverkaufsquote und Tage zum Eindecken (FINRA, zweimal im Monat seit 12/2017, `api.finra.org`).
`berichte.py` liest die Abschluss-Tabellen direkt aus den Jahresberichten (10-K, SEC-Archiv, dauerhaft zwischengespeichert):
Investitionen, wo der Standardposten fehlt (nur wenn eindeutig), und der Umsatzposten der Gewinn- und Verlustrechnung.
`pruefe_firmen.py` prüft jeden Basiswert des letzten Geschäftsjahres gegen die Tabellen des Jahresberichts.
Makrodaten: Shiller-KGV des S&P 500 (Robert Shiller, shillerdata.com, `ie_data.xls`, ab 1881) mit Durchschnitt, Hoch 1929
und Rekord 12/1999 als Vergleichslinien.
**Ausfall einer Quelle (z. B. Yahoo):** Unternehmensbewertung, Kurscharts und Gold behalten den letzten Stand; `pipeline.py`
schreibt `output/status.json` (Feld `stale`), die Seite zeigt „Alt vom …“. Alle anderen Teile werden normal aktualisiert.
