# Makro ML Cockpit

FX-Bias (DXY, EUR, JPY, GBP, CHF, CAD, AUD, NZD) aus Makrodaten über 10–300 Tage, dazu
Faktor-Portfolio (Carry, Value, Momentum), Termine der Woche und der Reiter **Statistik** (Rendite-Statistik,
Walk-Forward-VaR-Test und Strategie-Tester für 46 Instrumente). Ausführlicher Stand: `PROJEKT_STAND.md`,
Definitionen des Statistik-Reiters: `SPEC_STATISTIK.md`.

**Laden (Tagesrechnung):** Jede Datei wird je Lauf nur einmal geladen. Die Liste aller Abrufe (`cache/_abrufe.json`)
wird zu Laufbeginn parallel vorgeladen (6 gleichzeitig); Fehler dabei bleiben still, der normale Abruf versucht es dann
erneut. ALFRED-Stände, die es nie gab (HTTP 404, älter als der erste gespeicherte Stand), stehen in
`cache/alfred_<Reihe>.nie.json` und werden nicht mehr jeden Tag abgefragt. Die Ergebnisse bleiben gleich, nur das Laden wird schneller.
Firmen mit neuer Holding (BlackRock, Bunge, ExxonMobil) werden über `PREDECESSOR` in `firmen.py` mit der alten CIK verkettet.

```bash
python3 pipeline.py          # alles neu laden und rechnen (warmer Zwischenspeicher ca. 20–25 Min., mit kaltem SEC-Zwischenspeicher bis ca. 2 Std.), Exit-Code 1, wenn ein Teil fehlschlägt
python3 pipeline.py --cache  # dasselbe ohne Neudownload
python3 termine.py           # nur die Termine neu
python3 returns_stats.py     # Reiter Statistik: Kurse laden (yfinance/FRED), alle Kennzahlen rechnen (ca. 2 Min.)
python3 returns_stats.py --cache  # dasselbe ohne Neudownload
```

Ergebnis in `output/`: `data_fred.json`, `data_alfred.json`, `factors.json`, `termine.json`, `research_52w.json`, `makro.json`,
`status.json`, `vorwaerts_protokoll.json`, `vorwaerts_anker.json`, `vorwaerts_auswertung.json`, `stats_index.json` + `stats/`,
`firmen_index.json` + `firmen/`, `kurse_index.json` + `kurse/`. `cockpit.html` ist die Oberfläche und wird als Claude-Artifact
veröffentlicht; die Dateien liegen dort unter denselben Namen ohne `output/` neben der Seite (`files`: `data_fred.json` →
`output/data_fred.json` usw.). Wegen der Grenze von 64 MB je Veröffentlichung in zwei Aufrufen (Firmen und Kurse im zweiten);
das Veröffentlichungswerkzeug liest nur aus dem Scratchpad, darum werden die Dateien vorher unverändert dorthin kopiert.

Reiter **Statistik** zusätzlich: `strategie.js` (aus `makro_ml/`), `stats_index.json` und `stats/<id>.json`
(aus `output/`, 46 Dateien, zusammen ca. 50 MB). Tests: `python3 -m pytest tests/test_returns_stats.py tests/test_strategie.py -q`
(offline; der Strategie-Test vergleicht `strategie.js` per Node mit der Python-Gegenrechnung `strategie_ref.py`).

Reiter **Portfolio-Zusammensetzung**: keine eigene Datei in `output/`, nutzt `firmen_index.json`, `firmen/<Buchstabe>.json` und für Krypto und Rohstoffe (Index-Liste „Krypto“ bzw. „Rohstoffe“, Kürzel = Yahoo-Symbol, Monatsschluss aus den Tageskursen) `krypto/index.json` und `krypto/<id>.json`; diese zahlen nichts, λ* und Marktgewicht geben ihnen 0 %, eigener Block mit Konsens, Rendite, Schwankung, größtem Verlust;
der Unternehmensbewertung; Rechenkern `portfolio.js` (aus `makro_ml/`, beim Veröffentlichen mitgeben wie `strategie.js`).
Eigene Auswahl (bis 100 Aktien aus den 7 Indizes, auch mit „Ins Portfolio“ im Reiter Unternehmensbewertung; gespeichert im
Browser unter `mlc_pf`). Gezeigt werden erst nach der Auswahl: Prüfkarten (Streuung, Positionen, Sektoren, Länder, Fundamental,
Kontrazyklisch, Nähe zum Marktgewicht; Schwellen = eigene Faustregeln, so gekennzeichnet), Gewichte je Aktie (Ihre, Markt,
1/K, λ* Gewinn-Regel = Eigenkapitalrendite × Börsenwert nach Hens & Schenk-Hoppé 2026 S. 11, λ* Dividenden = heutige
Dividendensumme), Sektoren/Länder, Rendite-Risiko-Diagramm je Aktie (60 Monate, antippbar, Linie von 0 durch Ihr Portfolio) mit Häufigkeit der Monatsrenditen gegen die Normalverteilung, Reserve (Standard 20 % wie GPO) und Rebalancing, Simulation wie Abbildung 2 (EHSH-Modell
Gl. 16–25, 30 Läufe × 100 Jahre, Dividenden oder Gewinne zufällig aus den echten Jahreswerten der Firmen, Konsumrate 5 %)
und Rückblick (Monatskurse + Dividendenrendite/12, jährlich im Mai umgeschichtet, Jahreszahlen erst 4 Monate nach Stichtag,
Kosten 0,1 % je gehandeltem Betrag, Reserve 0 % Zins, mit Warnung Backtest-Illusion/Überlebende/Rückschau).
Tests: `python3 -m pytest tests/test_portfolio.py -q` (Node gegen die Python-Gegenrechnung `portfolio_ref.py`, Handrechnungen,
Marktidentität, Look-ahead-Kontrolle). Seitenprüfung einzelner Reiter beim Entwickeln: `NUR=portfolio,firmen node pruefe_cockpit.js`.

Reiter **Makrodaten**: `makro_daten.py` (läuft in `pipeline.py` mit, einzeln ca. 30 Sek.) schreibt `output/makro.json`
(Inflation, Kerninflation, Leitzins, Realzins, Renditen 2/5/10/30 J, Zinsdifferenz zum USD, Zinskurve, Wachstum,
Arbeitslosenquote, Leistungsbilanz, Rohstoffpreise (18, IWF/FRED, Gold Yahoo), Staatsverschuldung je Währungsraum, ab 1914 je nach Land; Quellen BIS, FRED, EZB,
OECD, Finanzministerium Japan, Bank of England, SNB, Bank of Canada, RBA). Jede Grafik hat
ihre eigene Auswahl (Länder, Laufzeit, Zeitraum, Skala) und ein Fadenkreuz beim Antippen. Veröffentlicht als `makro.json` → `output/makro.json`. Nur Anzeige, keine Modelle.
Seit 17.12.2026 zusätzlich China (CNY) in allen Grafiken, soweit frei verfügbar (Renditen aus ChinaBond). Kerninflation,
Arbeitslosenquote und Industrieproduktion liest `nbs_monat.py` aus den monatlichen Pressemitteilungen des Statistikamts
NBS (chinesische Liste www.stats.gov.cn/sj/zxfb/, ab 12/2021; die Datenbank data.stats.gov.cn sperrt den Zugriff und wird
nicht umgangen). Gelesen werden nur wörtlich genannte Monatswerte; Quartals- und Mehrmonatsdurchschnitte (Kerninflation in
März, Juni, September, Dezember u. a.) bleiben leer, Januar/Februar meldet das NBS zusammen (Wert beim Februar). Gelesene
Mitteilungen stehen in `cache/nbs_monat.json`. Einzelhandel China fehlt bewusst: das NBS meldet ihn nur nominal, die
Grafik zeigt preisbereinigte Werte. Vor dem Shiller-KGV sechs Konjunktur-Grafiken je Land: Einzelhandelsumsätze real (OECD, USA FRED),
Stimmung Verbraucher/Unternehmen (OECD CCI/BCI, 100 = Durchschnitt; PMI und Sentix sind lizenziert, nur ihre Termine),
Industrie: Produktion/Auftragseingänge (OECD, USA FRED), Außenhandel Exporte/Importe (OECD), Kredite an Haushalte/Unternehmen
(BIS) und Kreditnachfrage laut Bankumfrage (Fed SLOOS, EZB BLS). Unter jeder Grafik stehen die nächsten Termine je Land
(Leitzins: Notenbank-Termine). Termine: `termine_welt.py` liest die offiziellen Kalender (Eurostat, ONS, Statistics Canada,
ABS, Zoll Japan, NBS, S&P-Global-PMI, Stats NZ (iCal), Destatis-Wochenvorschau, ZEW-Terminliste (PDF, `pypdf`),
sentix-Termine, BFS-Agenda Schweiz, SECO-Publikationskalender (BIP, Konsumentenstimmung, Arbeitsmarkt), KOF-Medienagenda
(Konjunkturbarometer), ifo (englische Seite), METI (IIP-Terminplan als PDF, Handelsstatistik), Fed Z.1, Volksbank-LPR nach Regel) und schreibt beim Lauf von `termine.py` zusätzlich
`output/termine_welt.json` (alle kommenden Termine, auch US aus `termine.py`); die Termine der nächsten zwei Wochen stehen
auch im Reiter Termine. Destatis zeigt nur die laufende Woche (freitags die Folgewoche); gesehene Termine werden in
`cache/termine_welt_destatis_gesehen.json` gemerkt; eine Woche ohne passende Termine ist keine Warnung. Für den
procure.ch-PMI nennt procure.ch keinen nächsten Termin (geprüft: PMI-Seiten de/en, Sitemap, Monatsartikel und PDF-Bericht) –
dieser Termin fehlt. Einzelne offensichtliche Fehlwerte der Quelle
(Sprung über 40 % und sofort zurück, z. B. Einzelhandel Neuseeland 1995) entfernt `drop_glitches`; die Grafik nennt sie.
Die Reiter „Makro ML · FRED/ALFRED“ heißen auf der Seite jetzt „Währungsdaten FRED/ALFRED“.

Reiter **Rohstoffe** (Gold und Silber): `rohstoffe.py` (läuft in `pipeline.py` als weicher Teil mit, einzeln ca. 1 Min.)
schreibt `output/rohstoffe.json` im Grafik-Format der Makrodaten, aber mit Tagesdatum (tägliche Reihen auf den letzten
Handelstag je Woche verdichtet, mit echtem Datum). 16 Grafiken: Preis (Wert/Index), Gold-Silber-Ratio, Realzins/Inflations-
erwartung/Nominalzins 10 J, DXY und breiter Dollar, 2-J-Zins minus Leitzins (erwartete Zinsrichtung), M2 und Fed-Bilanz
(ggü. Vorjahr), CFTC-Disaggregated (Managed Money netto und short, Produzenten + Swap-Händler netto, in % Open Interest),
ETF-Bestände GLD/SLV in Tonnen und ggü. Vorjahr (Quartalsstände aus den SEC-Berichten der Trusts: Marktwert ÷ Preis am
oder vor dem Stichtag), Minen ÷ Metall (GDX/GLD, SIL/SLV, Ersatz für Förderkosten), Abstand zum 200-Tage-Schnitt, Abstand
zum Hoch, Volatilitätsindex (GVZ, VXSLV), Kupfer/Gold. Unter jeder Grafik: neuester Wert und „höher als X % aller Werte
seit …“. Oben Auswahl Gold/Silber/Beide und Sprung in den Reiter Statistik (GC=F, SI=F, GLD, SLV). Nur Einordnung, kein
Signal: im Backtest 2006–2026 (nicht überlappende Fenster, BY q = 0,10) sagte kein Indikator die 3/6/12-Monats-Rendite
verlässlich voraus. Nicht frei abrufbar bzw. in dieser Umgebung nicht freigegeben: tägliche ETF-Bestände
(spdrgoldshares.com, ishares.com), Zentralbankkäufe (gold.org, IWF), Lagerbestände LBMA/COMEX, Silber-Defizit (Silver
Institute, nur Jahres-PDF), Förderkosten (AISC). Tests: `tests/test_rohstoffe.py`.

**Modellauswahl (Audit 3, Vorab-Registrierung `research/VORAB_REGISTRIERUNG_modellauswahl.md`, Commit 7e59694):** Ein Modell
gilt nur als belastbar, wenn es im Auswahlzeitraum (Prognosen ab 04.01.2008, Ergebnis vor 2022) auf nicht überlappenden
Fenstern (jede ⌈h/7⌉-te Woche, fester Start) sowohl im Binomialtest besser als 50 % als auch im McNemar-Test besser als die
naive Regel ist und der größere p-Wert die Korrektur nach Benjamini-Yekutieli (q = 0,10) über alle echten ALFRED-Kandidaten
übersteht („empirisch geprüft, nicht exakt“). Die Liste wird einmal eingefroren (`python3 auswahl.py --einfrieren`,
`research/auswahl_eingefroren.json`) und nie neu bestimmt. Heatmap, Rangliste, Paar-Rechner, Streudiagramm und Bias-Verlauf
zeigen nur diese Modelle, sonst „Kein belastbares Signal“; die übrigen Kandidaten stehen in einer eingeklappten
Forschungsliste ohne Prognose. Bullish/Bearish folgt der angezeigten, kalibrierten Wahrscheinlichkeit (≥ 52 % / ≤ 48 %).
Der Zeitraum ab 2022 ist ein Nachtest (bereits eingesehen, nicht unabhängig); Ensemble-Backtest netto nach 5 Bp, nur beschreibend.
Rückgriffe auf gespeicherte Stände (Quelle heute nicht erreichbar) stehen in `status.json` (`quelle:<Datei>`) und als Hinweis
auf der Seite.

**Vorwärtstest** (Vorab-Registrierung Abschnitt 8, `auswahl.vorwaerts_*`): Append-only-Protokoll mit SHA-256-Prüfsummenkette,
seit 28.11.2026 an die tägliche Aufgabe angebunden. Der tägliche Lauf liest zuerst die veröffentlichten Dateien
`vorwaerts_protokoll.json` und `vorwaerts_anker.json` aus dem Artifact nach `output/`, `pipeline.py` prüft Kette und Anker und
hängt nur neue Einträge an (freitags je eingefrorenem Modell eine Prognose bzw. „0 belastbare Modelle“, Ergebnisse als eigene
spätere Einträge), schreibt `vorwaerts_auswertung.json` und veröffentlicht alle drei Dateien wieder. Gebrochene Kette oder
fehlende Einträge → Exit-Code 1, keine Veröffentlichung. `--vorwaerts-start` nur beim einmaligen Anlegen (erledigt).
Anzeige im FX-Reiter (Feld „Vorwärtstest“): Einträge, Freitage, Prognosen, Ergebnisse, Status der Prüfsummenkette und je Modell
die Doppelbedingung mit BY-Korrektur – erst ab 30 abgeschlossenen nicht überlappenden Fenstern, vorher „läuft – noch keine Aussage“.

Ansicht **Andere Modelle** im Umschalter der Reiter FRED und ALFRED (Familie 2, `pipeline.andere_bases`, `andere_main` → `output/data_andere.json`): Konsum, Kredit,
Immobilien, Geldmenge und Frühindikatoren – US-Konsumkredite (revolvierend = v. a. Kreditkarten, nicht revolvierend),
reale Konsumausgaben, Sparquote, real verfügbares Einkommen, Baubeginne/-genehmigungen, Geldmenge M2, Hauspreise,
Kreditkarten-Ausfallquote, OECD-Frühindikator; je Land Einzelhandelsvolumen, Verbrauchervertrauen und Frühindikator
minus USA (OECD-SDMX). Eigene Vorab-Registrierung (`research/VORAB_REGISTRIERUNG_andere_modelle.md`, Prüfsumme in
`research/auswahl_andere_eingefroren.json`), dieselbe Prüfregel wie Audit 3, eigene Familie (BY über diese Familie;
Gegenprüfung über beide Familien nur zur Information). Eingefroren am 02.12.2026: 2.544 Kandidaten, 0 belastbar,
Zufallskontrolle 0 von 2.304. Anzeige wie „Alle Kandidaten“ (kalibrierte Prognosen, Hinweiskasten „nicht belastbar“). Noch kein Vorwärtstest
(erst, wenn ein Modell besteht, und nur nach Freigabe). Fällt der Teil aus, bleibt der letzte Stand (status.json „andere“).
Einmaliges Einfrieren: `python3 auswahl.py --einfrieren-andere`.

Reiter **Unternehmensbewertung (Mikro)**: `firmen.py` (läuft in `pipeline.py` mit; warm ca. 4 Min. (gemessen 3 Min. 48 s, vorher 17 Min. 13 s bei byte-gleichen Ergebnissen), an Tagen mit abgelaufenem SEC-Zwischenspeicher – 6 Tage – oder nach einer Änderung von `CACHE_VERSION` ca. 12–17 s je Firma, also ca. 100–140 Min., begrenzt durch die SEC-Abfragegrenze)
schreibt `output/firmen_index.json` und `output/firmen/<Buchstabe>.json` für alle Firmen aus S&P 500, Nasdaq 100 und
Dow Jones (Listen Wikipedia: S&P-Tabelle, Nasdaq-100-Tabelle, Dow-Navigationsleiste; Firmen in mehreren Indizes nur einmal
berechnet, Feld `x` = Indizes; Auswahlliste „Index“ im Reiter). Nasdaq-Firmen außerhalb des S&P 500: CIK aus
`company_tickers.json` der SEC, Formular aus den SEC-Einreichungen. Ausländische Firmen (20-F/40-F, auch IFRS) bekommen
dieselben Kennzahlen: IFRS-Posten werden auf die US-GAAP-Namen abgebildet, Beträge je Bericht in der Hauptwährung mit
FRED-Kursen in Dollar umgerechnet (Bilanz: Stichtagskurs, Umsatz/Gewinn: Durchschnitt des Zeitraums; ohne Kurs kein Wert),
ADS-Verhältnis berücksichtigt (PDD 1 ADS = 4 Aktien); nur Jahreszahlen, keine Quartale (Hinweis im Kopf der Firma).
Analystenschätzungen von Yahoo in fremder Berichtswährung werden mit dem letzten FRED-Kurs (höchstens 14 Tage alt) in Dollar
umgerechnet, sonst entfallen sie. Ohne Jahreszahlen bei der SEC (neue Abspaltungen, z. B. HONA, VYLR; SPCX ohne
Jahresbericht) bleibt die Firma leer.
DAX (Liste: Wikipedia-Tabelle „constituents“, 38–40 Werte nötig, sonst Hinweis): Firmen mit eigenen SEC-Berichten
(SAP, Fresenius Medical Care, Qiagen; Tabelle `DAX_SEC`) laufen über die SEC wie oben; alle übrigen über Yahoo
(Gewinn- und Verlustrechnung, Bilanz, Cashflow; Zwischenspeicher `cache/yahoo_fin/`, 6 Tage, Formular „YAHOO“).
Euro Stoxx 50 (Wikipedia „constituents“, 48–50 Werte), Nikkei 225 (Wikipedia-Abschnitt „Components“, je Branche
„Name (TYO: Kode)“ → `7203.T`, 220–225 Werte, Branche über `N225_GICS`) und Hang Seng (Wikipedia „constituents“,
„SEHK: 5“ → `0005.HK`, 70–100 Werte; Teilindex „Commerce & Industry“ → Sektor laut Yahoo, `cache/yahoo_sector.json`)
laufen genauso über Yahoo; eine Firma in mehreren Indizes (z. B. SIE.DE in DAX und Euro Stoxx 50) erscheint einmal.
Beträge in Berichtswährung (EUR, JPY, CNY, HKD, USD) mit FRED-Kursen in Dollar; Kurse in Heimatwährung
(`EXCH_CUR`), für die Kennzahlen mit Yahoo-Devisenkursen in Dollar. Kurscharts: eigene Zeitachse je Börsengruppe
(US, Europa, Tokio, Hongkong; `kurse.GROUPS`, Feld „g“ je Firma, `kurse_index.json` „groups“). Historie bei Yahoo:
4–5 Geschäftsjahre.
Stichprobe gegen die geprüften 20-F-Berichte (dieselben Abschlüsse wie auf den IR-Seiten): SAP und FME 2023–2025 auf
den Euro gleich, Deutsche Bank Bilanzsumme innerhalb 0,3 % (Rundung); daher keine regelmäßige Abfrage der IR-Seiten.
Yahoo liefert nur ca. 5 Jahre; als Einreichungsdatum gilt die gesetzliche Frist (Jahr 120, Quartal 90 Tage, höchstens
Abrufdatum); Beträge in Dollar umgerechnet wie oben, Kurschart in Euro (Heimatbörse), kein FINRA-Leerverkauf.
Der Leerverkaufs-Median im Reiter Sentiment zählt weiter nur S&P-500-Firmen.
Jahreszahlen aus den 10-K-Berichten der SEC (XBRL), Kurse Yahoo (monatlich, split-bereinigt). 20 Kennzahlen (Umsatz, Margen,
Free Cashflow, ROE, Verschuldung, KGV, KUV, KBV, FCF-Rendite, Dividendenrendite …), je mit Zeitraum Max/10/5 J, Bandbreite
(Min/Median/Max) und Fadenkreuz. Bewertung über die Zeit nutzt nur die Erstveröffentlichung ab ihrem Einreichungsdatum
(kein Blick in die Zukunft); die Jahresgrafiken zeigen den zuletzt gemeldeten (ggf. korrigierten) Wert. Nur Anzeige, keine Modelle.
Darüber der Kurschart je Aktie: `kurse.py` (in `pipeline.py`, ca. 3 Min.) schreibt `output/kurse_index.json` (gemeinsame
Zeitachse je Zeiteinheit) und `output/kurse/<Buchstabe>.json` (Kurse in Cent-Differenzen, verlustfrei). Zeiteinheiten 1/5/15/30 Min,
1/2/4/12 Std, 1 Tag, 1 Woche, 1/3/6/12 Monate; Quelle Yahoo (reguläre Handelszeit, split-bereinigt). Stand = letzter
Tageslauf, kein Echtzeitkurs. Die Veröffentlichung ist größer als 64 MB je Vorgang und wird deshalb in zwei Schritten hochgeladen.
**Aktienzahl heute** (Audit 2): ausstehende Aktien laut Deckblatt des jüngsten Quartals-/Jahresberichts, Splits danach
umgerechnet, gültig höchstens 135 Tage; weicht Yahoos aktuelle Zahl um mehr als 10 % ab, gilt sie als veraltet (Yahoo nur
Auslöser, nie Wert); widerspricht dann auch Gewinn ÷ Gewinn je Aktie des jüngsten Berichts der Deckblatt-Zahl um mehr als
5 % (z. B. ausgegebene statt umlaufende Aktien), ist sie „nicht verfügbar“. Mehrere Aktiengattungen: Varianten aus dem Deckblatt (nur gehandelte Gattung, alle 1:1, Gewinnanteil
je Gattung laut Gewinn je Aktie der Gattungen im Jahresbericht, kuratiertes Verhältnis BRK 1:1.500); gezeigt wird nur die
Variante, die Gewinn der Muttergesellschaft ÷ Gewinn je Aktie auf 15 % bestätigt – sonst „nicht verfügbar“. Melden Firmen
den Gewinn je Aktie nur je Gattung (z. B. Visa, Hershey, Berkshire), stammt er aus der GuV-Tabelle des Jahresberichts.
Bewertung (KGV, KUV, KBV, FCF- und Dividendenrendite, EV/EBITDA) auf Basis der **letzten 12 Monate**: aus den SEC-Meldungen
der Quartals- (10-Q) und Jahresberichte (letztes Geschäftsjahr + laufendes Jahr bis zum Quartal − gleicher Zeitraum im Vorjahr),
Bilanz zum jüngsten Quartal, jeweils erst ab dem Einreichungstag. Alle Bestandteile einer Kennzahl stammen vom selben
Stichtag; fehlt einer, wird nichts aufgefüllt: die Kennzahl nimmt den jüngsten vollständigen Stichtag („veraltet“, wenn mehr
als 190 Tage hinter der jüngsten Meldung, „nicht verfügbar“ ab 2 Jahren). Jede heutige Kennzahl hat einen Status
(`meta` je Firma: ok / veraltet / Näherung / nicht verfügbar / nicht vergleichbar, mit Grund); die Seite zeigt „aktuell“
nur bei Status ok.
**Finanzschulden** je Stichtag aus festen Regeln über die SEC-Posten (Gesamtposten nie neben seinen Teilen, DebtCurrent nie
neben seinen Teilen, Commercial Paper ist Teil der kurzfristigen Kredite; mehrdeutige Posten oder Überschneidungen →
„unvollständig“), zum Stichtag der jüngsten Bilanz gegen deren Schuldenzeilen abgeglichen (`berichte.bs_items`, auch Segmentblöcke unterhalb der Bilanz). Schulden = 0 nur, wenn weder SEC-Posten
noch irgendein Schuldenposten in der Bilanz vorkommen; sonst „unvollständig“.
EV = Börsenwert + Finanzschulden + Minderheitsanteile + Vorzugsaktien − Kasse − kurzfristige Wertpapiere (operatives
Leasing nicht enthalten, aber genannt). Konzerne mit Finanzierungssparte (dieselben Schuldenposten in getrennten Blöcken,
z. B. GM Financial, Ford Credit): EV/EBITDA „nicht vergleichbar“. KGV mit dem Gewinn der Muttergesellschaft (ohne Anteil
Dritter); der Gesamtgewinn (ProfitLoss) gilt nur in Jahren ohne gemeldeten Gewinnanteil Dritter und ohne
Minderheitsanteil in der Bilanz als solcher – oder wenn ihn Gewinn je Aktie × gewichtete Aktienzahl derselben Basis
(verwässert × verwässert bzw. unverwässert × unverwässert), desselben Zeitraums und derselben SEC-Einreichung
auf 1 % bestätigt (spätere Neudarstellungen mit den Angaben ihres eigenen Berichts); 12-Monats-Werte nur aus
bestätigten Teilzeiträumen; sonst „nicht verfügbar“.
Abgleich mit Yahoo (80 Firmen): KGV, KUV, KBV im Median 1–2 % Abweichung. Erwartetes KGV: die 90 Tage vor Beginn der
Aufzeichnung stammen aus Yahoos Verlauf der Analystenschätzungen (vor 7/30/60/90 Tagen) mit dem damaligen Kurs.
Weitere Kennzahlen je Aktie: EBIT, EV/EBITDA (EV wie oben ÷ EBIT + Abschreibungen), Shiller-KGV
(Kurs ÷ Mittel der 10 letzten Jahres-EPS, inflationsbereinigt mit CPI von FRED, ab 10 Jahren Historie), erwartetes KGV
(Kurs ÷ Analystenschätzung für das nächste Geschäftsjahr aus Yahoos Schätzungstabelle `earnings_estimate`, Zeile `+1y`; das Feld `forwardEps` nur als Ersatz, weil es teils veraltet ist – TPL nach dem Split 3:1 vom 23.12.2025: 73,12 $ statt 10,71 $; Verlauf wird ab 27.11.2026 täglich in `cache/forward_pe.json`
aufgezeichnet), Leerverkaufsquote und Tage zum Eindecken (FINRA, zweimal im Monat seit 12/2017, `api.finra.org`; Nenner =
Aktien der gehandelten Gattung laut jüngstem Deckblatt vor dem Stichtag, höchstens 135 Tage alt, kein Wert bei > 10 %
Änderung bis zum nächsten Deckblatt).
`berichte.py` liest die Abschluss-Tabellen direkt aus den Jahresberichten (10-K, SEC-Archiv, dauerhaft zwischengespeichert):
Investitionen, wo der Standardposten fehlt (nur wenn eindeutig), und der Umsatzposten der Gewinn- und Verlustrechnung.
`berichte.py` liest außerdem je jüngstem Bericht Deckblatt (Aktien je Gattung) und Bilanz (Schuldenzeilen, Segmentblöcke).
Das Börsenkürzel gehört zu der Gattung, deren Name dem Titel des Wertpapiers entspricht (A. O. Smith: „Common Stock“,
nicht „Class A“; Nike: „Class B“); das gilt auch für zwischengespeicherte Deckblätter (`fix_symbol_class`).
**Fairer Wert** (oben im Reiter: Übersicht aller Firmen, sortierbar, und je Firma Kurs gegen fairen Wert mit Zonen
±10 % / ±30 %, grün darunter, rot darüber; `fair_value`, `fair_now` in `firmen.py`, Felder `fv`, `fvn`, `fvi` je Firma,
`px`/`fv` im Index). Vier Methoden: **KGV × erwarteter Gewinn** = Gewinn je Aktie nächstes Geschäftsjahr (Yahoo-Schätzungstabelle
`+1y`, Ersatz `forwardEps`) × Median des eigenen KGV der letzten 10 Jahre (mind. 36 Monatswerte mit
positivem KGV, ohne Obergrenze; Ziel-KGV über 60 bekommt einen Hinweis, weil die Firma dann früher oft einen Gewinn nahe null hatte, z. B. Insulet bis 33.690; die Schätzung liegt im Median rund 24 % über dem Gewinn 12 Monate, daher höheres Ziel); **KGV × Gewinn
12 Monate** = gemeldeter Gewinn 12 Monate × dasselbe Median-KGV; **Graham-Formel** = EPS 12 Monate × (8,5 + 2g) × 4,4 ÷ Y, g = Wachstum des Jahres-EPS über 5 Geschäftsjahre
(beide positiv, begrenzt 0–15 %), Y = Moody's AAA-Rendite (FRED `AAA`); **Graham-Zahl** = √(22,5 × EPS × Buchwert je Aktie).
Der Verlauf nutzt je Monat nur damals eingereichte Zahlen (EPS 12 Monate statt Schätzung, da es keine Schätzhistorie gibt).
**Piotroski F-Score** (`piotroski`, `pio_inputs` in `firmen.py`, Feld `fs` je Firma, im Index `[Punkte, beantwortete
Fragen, Quartal]`, Reihe `fscore` je Quartal als Diagramm, Kennzahlenfeld im Kopf der Firma und Tabelle der 9 Fragen):
gerechnet wie GuruFocus – Gewinn, operativer Cashflow, Umsatz, Bruttogewinn der letzten 12 Monate, Bilanz zum
Quartalsende, Vergleich mit dem gleichen Quartal ein Jahr zuvor: ROA (Gewinn ÷ Bilanzsumme vor einem Jahr) > 0,
Cashflow > 0, ROA gestiegen, Cashflow > Gewinn, (langfristige Schulden + langfristiges Leasing) ÷ Mittel der Bilanzsumme
der 5 Quartalsenden nicht gestiegen, Current Ratio gestiegen, verwässerte Aktienzahl des Quartals nicht gestiegen,
Bruttomarge gestiegen, Umsatz ÷ Bilanzsumme vor einem Jahr gestiegen. Abgleich NVIDIA (Quartal bis 25.10.2026): alle
Einzelwerte und 6 Punkte wie bei GuruFocus. Nicht gemeldete Posten zählen nicht (Zahl der beantworteten Fragen steht
dabei); Schuldenposten fehlt -> 0 nur bei schuldenfreien Firmen. 
**Altman Z-Score** (`altman_z`, `altman`, `az_inputs` in `firmen.py`, Feld `az` je Firma, im Index `[Z, Quartal]`, Reihe
`zscore` je Quartal als Diagramm, Abschnitt unter dem F-Score und Feld im Kopf der Firma): wie GuruFocus
Z = 1,2 X1 + 1,4 X2 + 3,3 X3 + 0,6 X4 + 1,0 X5 mit X1 = (Umlaufvermögen − kurzfristige Verbindlichkeiten) ÷ Bilanzsumme,
X2 = Gewinnrücklagen ÷ Bilanzsumme, X3 = (Gewinn vor Steuern + Zinsaufwand, 12 Monate) ÷ Bilanzsumme, X4 = Börsenwert ÷
Verbindlichkeiten (sonst Passiva − Eigenkapital inkl. Dritter), X5 = Umsatz 12 Monate ÷ Bilanzsumme. Heute mit dem heutigen
Börsenwert, im Verlauf mit Monatsschlusskurs × verwässerter Aktienzahl des Quartals. Zonen: ab 2,99 sicher, bis 1,81
Gefahr. Zinsaufwand: gemeldeter Aufwand (auch unter mehreren Namen zusammengelegt), sonst negativer Zinssaldo (Vermerk „Zinssaldo“), sonst 0 mit Vermerk. Fehlt ein anderer Posten oder ist X4/X5 null: kein Wert; Finanzfirmen bekommen einen
Hinweis. Abgleich NVIDIA (25.10.2026): mit GuruFocus' Börsenwert genau 22,36; mit der neueren Aktienzahl (09.12.2026) 22,29.
SEC-Zwischenspeicher Version 20 (Gewinnrücklagen, Verbindlichkeiten, Gewinn vor Steuern, Zinsaufwand).
**Beneish M-Score** (`beneish_m`, `beneish`, `ms_inputs` in `firmen.py`, Feld `ms` je Firma, im Index `[M, Quartal]`, Reihe
`mscore` je Quartal als Diagramm, Abschnitt unter dem Z-Score und Feld im Kopf der Firma): wie GuruFocus
M = −4,84 + 0,92 DSRI + 0,528 GMI + 0,404 AQI + 0,892 SGI + 0,115 DEPI − 0,172 SGAI + 4,679 TATA − 0,327 LVGI, jüngste 12 Monate bzw.
Bilanz zum Quartalsende gegen dasselbe Quartal ein Jahr zuvor. Sachanlagen = PropertyPlantAndEquipmentNet + Nutzungsrechte
aus operativem Leasing, Schulden = langfristige Schulden inkl. Leasing wie im F-Score, TATA = (Gewinn − nicht-operatives
Ergebnis (NonoperatingIncomeExpense, sonst Gewinn vor Steuern − operatives Ergebnis) − operativer Cashflow) ÷ Bilanzsumme;
Umsatz wie im Z-Score (auch regulierter Umsatz der Versorger). Über −1,78 = wahrscheinlich Manipulation.
Pflicht: Umsatz, Bilanzsumme, Umlaufvermögen, kurzfristige Verbindlichkeiten (beide Zeitpunkte), Gewinn und Cashflow;
fehlt ein anderer Posten, zählt die Kennzahl neutral 1 (nicht-operatives Ergebnis 0) mit Vermerk `neutral`.
Abgleich NVIDIA (25.10.2026): alle Kennzahlen außer TATA wie GuruFocus; GuruFocus nimmt als nicht-operatives Ergebnis
24.953 Mio. $, die SEC meldet 31.735 Mio. $ (kein SEC-Posten und keine Kombination ergibt 24.953) – daher −0,69 statt −0,61;
mit dem GuruFocus-Wert genau −0,61 (Test). SEC-Zwischenspeicher Version 21.
Ohne geprüfte Aktienzahl (mehrere Gattungen, Gewinn je Aktie nur je Gattung gemeldet: ABNB, KKR, STZ, ARES, ERIE) kein Wert, mit Grund.
Heutiger Wert nur, wenn Gewinn, Buchwert und Aktienzahl für den aktuellen Kursmonat vollständig vorliegen (sonst `fvi.alt`).
Abstand = Kurs ÷ fairer Wert − 1 (Farben/Bänder), Kurspotenzial = fairer Wert ÷ Kurs − 1 (Weg bis zum fairen Wert). Der Verlauf im Chart ist über 12 Monate geglättet (nur Vergangenheit).
Nur Einordnung, kein Signal: ob der Abstand künftige Renditen vorhersagt, ist nicht getestet.
`pruefe_firmen.py` prüft jeden Basiswert des letzten Geschäftsjahres gegen die Tabellen des Jahresberichts, dazu zum jüngsten
Bericht Finanzschulden (Regel gegen Bilanzzeilen), Kasse und Deckblatt-Aktienzahl.
Makrodaten: Shiller-KGV des S&P 500 (Robert Shiller, shillerdata.com, `ie_data.xls`, ab 1881) mit Durchschnitt, Hoch 1929
und Rekord 12/1999 als Vergleichslinien.
Seit 17.12.2026 danach der Buffett-Indikator USA: Marktwert der Aktien nichtfinanzieller US-Unternehmen (Fed Z.1,
FRED `NCBEILQ027S`) ÷ nominales BIP (FRED `GDP`) × 100, vierteljährlich ab 1947, mit Durchschnitt, Dotcom-Hoch und Rekord;
nächster Termin aus der Z.1-Seite der Fed.
**Ausfall einer Quelle (z. B. Yahoo):** Unternehmensbewertung, Kurscharts und Gold behalten den letzten Stand; `pipeline.py`
schreibt `output/status.json` (Feld `stale`), die Seite zeigt „Alt vom …“. Alle anderen Teile werden normal aktualisiert.

## Ratings und Terminprüfung

- Ratings: eingebaute Liste `RATINGS` in `makro_daten.py`; liegt `output/ratings.json` (`{"asof": …, "rows": […]}`, gleiches Format) vor, gilt diese Datei. Die tägliche Automatik trägt montags gefundene Rating-Änderungen dort ein, veröffentlicht sie mit und meldet sie oben im Morgenbericht.
- `pruefe_termine.py`: Ist eine einzelne Seite nicht erreichbar (z. B. HTTP 403 der Bank of Canada), wird nur diese Notenbank bzw. Quelle übersprungen und unter „NICHT ERREICHBAR“ gemeldet; alle anderen werden geprüft. Exit-Code 1 nur bei echter Abweichung. Sperrt die Bank of Canada ihre Seite, prüft das Skript ihre Zinstermine ersatzweise über ihren offiziellen RSS-Feed „Upcoming Events“ (bankofcanada.ca, seitenweise, nur bis zum letzten Eintrag im Feed) und meldet das als „ERSATZQUELLE“.

## Makrodaten: Marktstimmung USA (`stimmung.py` → `output/stimmung.json`)

Nur Einordnung, kein Signal. Grafiken mit „höher als X % aller Werte seit …“:
- Margin Debt: FINRA Margin Statistics (monatlich ab 1997, `www.finra.org`) und zum langen Vergleich US-Notenbank Z.1 (FRED `BOGZ1FL663067003Q`, Quartal ab 1945, enger abgegrenzt); in % des BIP, zum Vorjahr und abzüglich freier Guthaben.
- Short Interest aller US-Aktien je Börse (NYSE Group, Nasdaq) in Mrd. Stück: FINRA-Schnittstelle `consolidatedShortInterest`, je Stichtag summiert, Zwischenspeicher `cache/finra_gesamt/` (erster Lauf ca. 10 Min.).
- Short Interest der S&P-500-Aktien: Median je FINRA-Stichtag aus `output/firmen` (ab 12/2017, mindestens 300 Firmen).
- CFTC Traders in Financial Futures (E-Mini S&P 500, E-Mini Nasdaq-100): Long-Short-Verhältnis und Netto-Position der Hedgefonds (Leveraged Funds), Netto-Position der Vermögensverwalter.
Läuft in `pipeline.py` nach „Unternehmen“ als weicher Teil (Schlüssel `stimmung`).

## Reiter Sentiment Overall (`sentiment.py` → `output/sentiment.json`)

Wöchentlicher Gesamtwert 0–100 (Freitag) aus 6 Quellen, jede als gleitendes Perzentil ihrer letzten 5 Jahre (nur
Vergangenheit, mindestens 2 Jahre): Kurs-Momentum S&P 500 (`output/stats/GSPC.json`), AAII Bullen − Bären (4 Wochen),
VIX (FRED `VIXCLS`, umgedreht), Margin Debt zum Vorjahr (FINRA, ab 20 Tage nach Monatsende), Netto-Position der
Vermögensverwalter im E-Mini S&P 500 (CFTC TFF, ab Freitag der Folgewoche), Stocktwits SPY (Monatswert ab Monatsende).
Nur angezeigt (zu wenig Historie für den Test ab 2006): Google Trends (SerpApi, nur mit `SERPAPI_KEY`) und die
Kassenquote der BofA Global Fund Manager Survey (umgedreht; Monatswerte ab 01/2020 aus Presseberichten, je Monat mit
Quelle in `daten_sentiment/bofa_cash.csv`, verwendet ab dem 21. des Umfragemonats). Richtung (Kontra) und Zonen (≤ 35 Kaufzone,
≥ 65 keine Kaufzone, Einzelquelle ≤ 10 / ≥ 90) sind vorab festgelegt; Backtest Lernzeitraum 2006–2016,
Testzeitraum ab 2017, Horizonte 4/13/26 Wochen.

Daten ohne freie Schnittstelle: Startbestand in `daten_sentiment/` (aaii.csv, stocktwits_spy.csv, google_trends.csv, bofa_cash.csv),
laufende Ergänzungen der täglichen Automatik in `output/sentiment_daten/` (gleiches Format, wird veröffentlicht und
zurückgelesen; bei gleichem Datum gilt der laufende Bestand). Nicht enthalten: CNN Fear & Greed (sperrt automatische
Abrufe). Läuft in `pipeline.py` nach „Marktstimmung“ als
weicher Teil (Schlüssel `sentiment`); nach `returns_stats.py` noch einmal `python3 sentiment.py --cache`, damit der
neueste Wochenschluss drin ist. Tests: `tests/test_sentiment.py`.

## Krypto-Konsens (Bitcoin und 9 weitere Kryptos)

`krypto.py` rechnet Bitcoin, Ethereum, Solana, XRP, BNB, Dogecoin, Cardano, Chainlink, Litecoin und Avalanche (Liste
`ASSETS`) mit denselben Formeln und schreibt `output/krypto/<id>.json` plus `index.json`; Auswahl im Cockpit-Reiter
**Krypto** (Feld „Krypto“), eigene Seite `krypto.html` liest `bitcoin.json` (= `btc.json`). Je Krypto: Kurs Yahoo,
Funding des Deribit-Perpetuals (BTC/ETH seit 2019, übrige `_USDC-PERPETUAL` seit 2022, BNB seit 2025), Google-Suchwort,
On-Chain von Coin Metrics (nicht für Solana und Avalanche), CFTC nur für Bitcoin, Ether, Solana und XRP (CME).
Crypto Fear & Greed gilt für den ganzen Markt. Fehlt eine Quelle, rechnet der Indikator mit den übrigen Teilen;
Backtest-Zeiträume unter 250 Tagen bleiben leer (Solana und Avalanche erst ab 2023). Google Trends wird je Krypto
höchstens wöchentlich (Wochenreihe) bzw. monatlich (Monatsreihe seit 2004) neu geladen.
Eigene Nachbildung der sechs Indikatoren eines Video-Vorbilds (Formeln dort nicht veröffentlicht), Skala 0–100, Schwelle 50:
Sentiment (Crypto Fear & Greed von alternative.me, Google-Suche „bitcoin“ über SerpApi, Volumen), Momentum (Kursmomentum
zur Hälfte, Sentiment zur Hälfte), Crash-Warnung (Volatilität, Spitzen, schwaches Momentum, Funding-Raten von Deribit,
Angst; über 50 = bärisch), HMM (2 Zustände, jährlich nur mit Vergangenheit geschätzt, Vorwärtsfilter), ATR Flux,
MS-AR (Markov-Switching-AR(1) mit Regime-Varianz, gemittelt mit ATR Flux). Konsens: 4–6 bullisch grün, 0–2 rot, 3 gelb.
Kein Blick in die Zukunft: Perzentile über 365 Tage, Trends erst nach Ablauf der Woche bzw. des Monats, unfertige
Tageskerze verworfen, Backtest ab dem Folgetag mit 0,1 % je Wechsel (Tests `tests/test_krypto.py`). Fällt eine Quelle
aus, bleibt ihr letzter Stand (`stale`, auf der Seite „Alt vom …“). Zwischenspeicher `cache/krypto/`, Laufzeit ca. 3–5 Min. (erster Lauf 15 Min., Funding-Historie).
Unten im Reiter nur zur Anzeige (nicht im Konsens, eigener Zeitraum 1 M bis Max): Google-Suche (Wochenwerte 5 Jahre und Monatswerte seit 2004), CFTC-Positionierung in den
CME-Bitcoin-Futures (Hedgefonds und Vermögensverwalter netto, Code 133741), MVRV und aktive Adressen (Coin Metrics
Community-API). ETF-Zuflüsse fehlen: Farside sperrt automatische Abrufe (Cloudflare), eine freie Quelle mit Historie gibt es nicht.
Befund 14.12.2026 Bitcoin: 2016–2021 signifikant (p = 0,004, aber nicht echt außerhalb der Stichprobe), ab 2022 nicht (p = 0,20).
Andere Kryptos ab 2022: nur BNB p = 0,03 (bei 10 getesteten Kryptos Zufall zu erwarten), alle übrigen nicht signifikant.

**Rohstoffe** (seit 15.12.2026, Reiter heißt jetzt **Krypto / Rohstoffe**, Umschalter „Bereich“): 23 Rohstoffe (Liste
`ROHSTOFFE`): Edelmetalle Gold, Silber, Platin, Palladium; Industriemetalle Kupfer, Aluminium, Stahl (HRC), Zink; Energie
Rohöl WTI, Rohöl Brent, Erdgas, Heizöl, Benzin; Agrar Weizen, Mais, Sojabohnen, Kaffee, Kakao, Zucker, Baumwolle,
Lebendrind, Orangensaft; Holz (Lumber). Kurs = vorderster Future bei Yahoo (`GC=F` usw., Rollsprünge möglich; Getreide und
Softs in US-Cent). Gleiche sechs Indikatoren und Konsens; es fehlen die kryptospezifischen Quellen (Fear & Greed,
Funding, On-Chain), die Indikatoren rechnen mit den übrigen Teilen. Rohstoffe handeln nur an etwa 252 Tagen im Jahr:
alle Fenster sind Kalendertage und werden mit `skala()` auf Handelstage umgerechnet (bei Krypto Faktor 1, Ergebnisse
unverändert; Vorher-Nachher-Abgleich aller 11 Krypto-Dateien gleich). Volumen nur, wenn Yahoo es in den letzten
500 Tagen an mindestens 80 % der Tage meldet (sonst fehlt es: Platin, Palladium, Aluminium); Tage mit Kurs ≤ 0
(WTI 20.04.2020) ausgelassen; über 10 % unveränderte Schlusskurse = Hinweis „dünn gehandelt“ (Stahl, Aluminium).
Zink (Yahoo `ZNC=F` an 73 % der Tage unverändert, kaum Umsatz, kein CFTC) und Holz (`LBR=F`, erst ab 08/2022, Mindesthistorie
500 statt 1500 Tage, kein In-Sample-Zeitraum) auf Wunsch des Nutzers trotzdem dabei, mit festem Hinweis auf der Seite. Zusatzdaten: Google-Suche
(englisches Suchwort, z. B. „gold price“) und CFTC Disaggregated (Spekulanten = Managed Money netto, Produzenten und
Händler + Swap-Händler netto, je in % des offenen Interesses; Aluminium und Zink ohne CFTC). `--nur=krypto|rohstoffe` rechnet
nur eine Gruppe. SerpApi: rund 100 Abrufe im Monat zusätzlich (Free Plan 250).

## Kurzinfos (`firmenprofil.py` → `output/profile.json`)

Unter dem Namen jeder Firma der Unternehmensbewertung steht eine Kurzinfo: Sektor, Branche (deutsch), Gründungsjahr,
Sitz, Mitarbeiter und eine deutsche Kurzbeschreibung (übersetzter erster Satz der Yahoo-Beschreibung, gekennzeichnet
als übersetzt; der englische Originaltext ist aufklappbar). Die Übersetzungen stehen in `firmen_de.json` zusammen mit
dem englischen Originalsatz; ändert Yahoo diesen Satz, zeigt das Cockpit wieder den englischen Text und die Firma
steht in `profile.json` unter `de_veraltet` (dann den Eintrag in `firmen_de.json` neu übersetzen). Das
Gründungsjahr wird nur übernommen, wenn die Beschreibung es ausdrücklich nennt („was founded in …“); „was
incorporated in …“ wird getrennt als „Eingetragen“ gezeigt, weil das oft das Jahr der heutigen Rechtsform ist (z. B.
Holding) und nicht der Beginn des Geschäfts. Fehlt eine Angabe, bleibt sie leer. Zwischenspeicher je Firma 30 Tage
(`cache/yahoo_profil.json`). Für Kryptos, Rohstoffe und Anleihen stehen kurze, von Hand geschriebene Erklärungen in
`info_texte.json` (was es ist, wie es funktioniert, wer ausgibt); `tests/test_firmenprofil.py` prüft, dass jede Krypto,
jeder Rohstoff und jede Anleihe einen Text hat.

Aufruf: `python3 -W ignore firmenprofil.py` (ca. 4 Min. beim ersten Mal, danach nur Firmen mit altem Stand).

## Anleihen (`anleihen.py` → `output/anleihen/index.json` und `output/anleihen/<id>.json`)

Im Reiter **Unternehmensbewertung** oben der Umschalter **Art: Unternehmen | Anleihen** (gespeichert im Browser unter
`mlc_fi_art`). Drei Bereiche: **Staatsanleihen** (USA, Japan, Euroraum AAA und alle Staaten, Großbritannien, Kanada,
Australien, Schweiz, China in mehreren Laufzeiten; 11 Euro-Länder mit 10 Jahren), **Unternehmensanleihen** (ICE-BofA-Indizes
Investment Grade AAA bis BBB, High Yield BB/B/CCC, Europa High Yield, Schwellenländer, Moody's Aaa/Baa) und
**Anleihe-ETFs** (17 iShares-ETFs inkl. Kommunen `MUB`, High Yield `HYG`/`USHY`, Schwellenländer, sowie `CBON` für China).
Quellen: FRED (Fed H.15, ICE BofA, Moody's), japanisches Finanzministerium, EZB (Zinskurven und Monatsrenditen der Länder),
Bank of England (über `makro_daten`), Bank of Canada (Valet), RBA, SNB, ChinaBond (gesamte offizielle Kurve), iShares
(Kennzahlen der ETFs: effektive Duration `modelOad_effectiveDuration` wie auf der Produktseite, Rendite bis Fälligkeit,
Yield to Worst, OAS, SEC-Rendite, Ausschüttung, TER, Volumen, Ø Restlaufzeit, Ø Kupon, Positionen), Kurse Yahoo (bereinigt
= Gesamtertrag). Je Anleihe: Rendite, Änderung 1 Monat/1 Jahr in Basispunkten, 52-Wochen-Spanne, Perzentil 10 Jahre (bei
kürzerer Historie „seit …“; FRED liefert ICE-BofA nur rund 3 Jahre), Risikoaufschlag mit Perzentil, Abstand zur Bundesanleihe
(nur gleicher Monat), Verlauf (wöchentlich), Zinskurve heute und vor einem Jahr. Duration, Konvexität, DV01 und ±1
Prozentpunkt sind **Rechenwerte** für eine Modell-Anleihe zum Kurs 100 (Kupon = Rendite, jährliche Zahlung; unter 1 Jahr
Nullkupon), beschriftet auf der Seite; Test `tests/test_anleihen.py` gegen die geschlossene Formel und numerische Ableitungen.
Anleihe-ETFs sind im Reiter Portfolio auswählbar (Liste „Anleihe-ETFs“, Kürzel = Yahoo-Symbol): λ* und Marktgewicht 0 %
(Regel des Papers gilt für Aktien), Rendite und Duration in den Kennzahlen. Lauf: `python3 -W ignore anleihen.py` (ca. 8 Min.,
Zwischenspeicher 20 Stunden, fällt eine Quelle aus, bleibt ihr letzter Stand und `fehler` in `index.json` nennt sie;
`--cache` nur aus dem Zwischenspeicher).
**Einzelne Anleihen mit Emittent:** Für LQD, HYG, USHY, EMB und MUB die jüngste Pflichtmeldung **N-PORT** bei der SEC
(`nport()`; Serien-IDs aus `company_tickers_mf.json`, Liste `NPORT`; vierteljährlich öffentlich, rund 2 Monate verzögert, Stand
steht auf der Seite): jede Anleihe mit Emittent, CUSIP, Kupon, Fälligkeit, Anteil, Land und Ausfall-Vermerk; die 30 größten
Emittenten (zusammengefasst über die LEI) und eine Suche über alle Positionen. Verknüpfung zur Unternehmensbewertung nur bei
exakt gleichem Namen ohne Rechtsform (`_norm`, keine unscharfe Suche). FINRA (kostenloser API-Zugang, Basic-Secret für
`ews.fip.finra.org`) liefert nur Marktzusammenfassungen ohne Einzelanleihen, Stand 14.12.2023 – nicht verwendet.
iShares-Positionsdateien sind nur nach Anmeldung abrufbar – nicht verwendet.

**Dividenden** (15.12.2026): zusätzlich das SEC-Feld `PaymentsOfOrdinaryDividends` (z. B. Johnson & Johnson, Pfizer, GE,
Colgate, EOG, Zoetis, Essex, Simon Property); übrige Firmen unverändert (Abgleich aller Geschäftsjahre vorher/nachher).
