# Entscheidungen

Hier steht alles, was die Vorgabe offen ließ und selbst entschieden wurde.

## Projekt und Installation

1. **Eigener Unterordner `atlas-terminal/`.** Im Repository liegen bereits Backtest-Skripte mit
   eigener `requirements.txt`, `pytest.ini` und `tests/` (dort wird u. a. Monte-Carlo mit
   Zufallszahlen genutzt). Damit sich beides nicht stört und der Anti-Fake-Check nur die App prüft,
   ist die App komplett eigenständig in `atlas-terminal/`.
2. **Python-Versionen.** Die neuesten Pakete verlangen teils Python ≥ 3.11/3.12 (numpy 2.5,
   pandas 3.1, FastAPI 0.165, transformers 5, torch 2.15). Damit Python 3.10+ trotzdem geht,
   enthält `requirements.txt` feste Versionen mit Umgebungsmarkern: aktueller Stand für neuere
   Pythons, ältere kompatible Stände für 3.10/3.11. Getestet wurde der aktuelle Block unter
   Python 3.13; der 3.10/3.11-Block ist nicht praktisch getestet.
3. **torch separat** in `requirements-torch.txt`: unter Windows/Linux mit
   `--index-url https://download.pytorch.org/whl/cpu` (CPU-Wheel, ca. 200 MB statt mehrerer GB mit CUDA),
   unter macOS von PyPI (dort gibt es ohnehin keine CUDA-Variante).
4. **Erneute Installation** nur, wenn sich die Requirements-Dateien ändern (Hash in `.venv/.atlas-installed`).
5. **macOS-Doppelklick:** `.sh`-Dateien öffnet der Finder im Texteditor, deshalb gibt es zusätzlich
   `start.command`, das `start.sh` aufruft.
6. **Chart.js 4.4.1** von jsDelivr mit fester Version und Subresource-Integrity-Hash. Ist das CDN nicht
   erreichbar, zeigen die Chart-Panels einen Hinweis; alle Tabellen funktionieren weiter.

## Konfiguration

7. **`ADD` hängt eine Zeile an `config.yaml` an**, statt die Datei neu zu schreiben, damit alle
   Kommentare erhalten bleiben. Deshalb muss `tickers` der letzte Abschnitt bleiben (steht als
   Hinweis in der Datei). Nach dem Anhängen wird die Datei zur Kontrolle neu geparst.
8. **Region/Typ bei `ADD`:** Währung EUR oder Endung `.DE`/`.F` → Region DE, sonst US.
   Yahoo-`quoteType` EQUITY → Aktie, ETF/MUTUALFUND → ETF, INDEX/CURRENCY/… → Index.
   Der Name kommt aus `shortName`; Rechtsformzusätze (Inc., AG, SE …) werden für die News-Suche gekürzt.
9. **EUR/USD** ist im Universum als Typ „Index“ geführt (die Vorgabe kennt nur Aktie/ETF/Index),
   Region US; **Euro Stoxx 50** als Region DE (Europa).
10. **Leere SEC-E-Mail:** Platzhalter `atlas-terminal-user@example.com`, Warnung im Log und ein
    Hinweis-Tag „SEC-Kontakt fehlt“ in der Kopfzeile.

## Daten

11. **Kurse:** Beim ersten Mal wird je Ticker 5 Jahre Historie geladen (für den 5J-Chart und GD200),
    danach bei jedem Lauf nur die letzten 5 Tage (Upsert), alles in einem `yf.download`-Batch.
    Der „letzte Kurs“ ist der letzte Tagesschluss bzw. während des Handels der laufende, verzögerte
    Tageswert von Yahoo. Die Veränderung bezieht sich auf den Vortagesschluss.
12. **Marktzeiten:** Xetra 9:00–17:30 (Berlin), US 9:30–16:00 (New York), Mo–Fr. Börsenfeiertage werden
    nicht berücksichtigt (ein Lauf an einem Feiertag lädt einfach unveränderte Daten).
    Beim App-Start werden die Kurse immer einmal geladen, auch bei geschlossener Börse.
13. **Initial-Load bei jedem Start:** Kurse immer; FRED und Fundamentaldaten nur, wenn älter als 20 h;
    News, wenn älter als 30 min; danach Sentiment für noch unbewertete Schlagzeilen.
    Danach übernimmt der Scheduler (täglicher Lauf um 06:30 Uhr Berlin, in `config.yaml` änderbar).
14. **Währung** je Ticker aus `yfinance.fast_info.currency`; nur wenn das scheitert, Ableitung aus
    Region/Symbol.
15. **FRED – User-Agent:** FRED beantwortet Anfragen mit browserähnlichem User-Agent
    (`Mozilla/5.0 …`) oder eigenem Namen in dieser Umgebung nicht (Timeout). Mit dem Standard-User-Agent
    von `requests` funktioniert es. Daher wird für FRED kein eigener User-Agent gesetzt.
    Beim letzten Test lieferten **alle 10 Serien** Daten. Fällt eine Serie aus, bleibt der zuletzt
    gespeicherte Stand erhalten (er wird nur bei Erfolg ersetzt), der Status wird aber als Fehler
    markiert und im Tab ECO als „Daten nicht verfügbar“ mit Ursache angezeigt.
16. **Inflation** = Vorjahresveränderung des Index (Monatswert / Wert desselben Monats im Vorjahr − 1).
    **2s10s** = DGS10 − DGS2 am letzten gemeinsamen Datum, angezeigt in Basispunkten.
17. **ECO-Charts** ab 2000, Tageswerte (DFF, ECBDFR) als Monatsendwerte verdichtet; Bund 10J mit
    der gesamten Historie.

## Fundamentaldaten

18. **„Etwa 90 Tage“** = Laufzeit 80–100 Tage; Geschäftsjahr = 350–380 Tage. Bei mehrfach gemeldeten
    Perioden gilt der zuletzt eingereichte Wert (z. B. Korrekturen).
19. **Q4 = Geschäftsjahr − Q1…Q3** nur, wenn genau drei Quartale im Geschäftsjahr liegen und Q4 nicht
    direkt gemeldet wurde. Gilt für Umsatz, Nettogewinn, EPS, Bruttogewinn und Umsatzkosten; alle
    so entstandenen Werte sind „berechnet“ markiert. **Hinweis:** Ein berechnetes Q4-EPS ist eine
    Näherung, weil sich die Aktienzahl über das Jahr ändert.
20. **Umsatz-Tags je Periode:** Für jedes Quartal wird der erste Tag aus
    RevenueFromContractWithCustomerExcludingAssessedTax → Revenues → SalesRevenueNet genommen,
    der einen Wert hat (Firmen wechseln die Tags über die Jahre).
21. **Bruttomarge:** GrossProfit / Umsatz; fehlt GrossProfit, (Umsatz − CostOfRevenue) / Umsatz,
    ersatzweise mit CostOfGoodsAndServicesSold. Bei Banken (JPM) gibt es beides nicht → „–“.
22. **Quartalsbezeichnung US:** „Qn GJyyyy“ nach dem Geschäftsjahr des Unternehmens (GJ benannt nach
    dem Kalenderjahr des GJ-Endes, z. B. Apple Q4 GJ2026 endet im September 2026).
    **DE:** „Qn KJyyyy“ nach Kalenderquartal des Periodenendes.
23. **SEC-Meldungen:** die 12 neuesten 10-K/10-Q/8-K; zusätzlich wird die neueste Meldung jedes der
    drei Formulare immer angezeigt, auch wenn sie älter ist.
24. **CIK-Zuordnung** über `company_tickers.json`; Klassen-Symbole mit Punkt werden auch mit
    Bindestrich gesucht (BRK.B → BRK-B).

## News und Sentiment

25. **Sprachen getrennt:** Je Ticker werden die 10 neuesten englischen **und** (bei DE-Tickern) die 10
    neuesten deutschen Schlagzeilen gespeichert, damit der EN/DE-Umschalter jeweils 10 Einträge zeigt.
    Yahoo-Schlagzeilen gelten als Englisch. Für US-Ticker gibt es keine deutsche Abfrage; der DE-Modus
    sagt das ausdrücklich.
26. **Dubletten** werden über den normalisierten Titel (Kleinbuchstaben, nur Buchstaben/Ziffern) erkannt,
    quellenübergreifend; bei Gleichstand bleibt die neueste.
27. **Suffix:** „ - Verlag“ wird anhand des `<source>`-Elements entfernt; fehlt es, wird ein letztes
    „ - …“ (≤ 60 Zeichen) abgeschnitten.
28. **Sentiment-Cache** ist an den normalisierten Titel gebunden (nicht an den Ticker), damit dieselbe
    Schlagzeile nie zweimal bewertet wird – auch nicht, wenn sie später wieder auftaucht.
29. **Ø Sentiment** = Mittelwert von P(positiv) − P(negativ) über die bewerteten Schlagzeilen (−1 … +1).
    Konfidenz = Wahrscheinlichkeit des vergebenen Labels.

## Risiko und Quote

30. **Fenster:** Die eigenen Kennzahlen nutzen die letzten 253 Kurse (= 252 Renditen) des Titels.
    Für **Beta und Korrelation** werden die Kursreihen zuerst per Inner Join angeglichen, danach die
    letzten 253 gemeinsamen Kurse genommen und erst dann Renditen gebildet.
31. **VaR** = 5-%-Quantil mit linearer Interpolation (numpy-Standard), als negative Log-Rendite.
32. **Risikoloser Zins** für andere Währungen als USD/EUR (z. B. nach `ADD` eines GBP-Titels):
    ersatzweise DGS3MO, in der Tabelle gekennzeichnet.
33. **Performance vs. MSCI World (1J):** Kursveränderung (adjustiert, inkl. Dividenden-Anpassung durch
    `auto_adjust`) vom letzten Kurs vor genau 365 Tagen bis heute, Titel und URTH jeweils in ihrer
    Handelswährung. Bei EUR-Titeln wird der Währungseffekt **nicht** bereinigt; das steht im Panel.
34. **52-Wochen-Hoch/-Tief** aus den Tageshochs/-tiefs der letzten 365 Tage (adjustiert).

## Netzwerk dieser Entwicklungsumgebung

35. In der Cloud-Umgebung, in der die App gebaut wurde, waren SEC, Google News, Hugging Face,
    pytorch.org, jsDelivr und einige Yahoo-Hosts (fc/guce.yahoo.com, nexus-finance-prod.media.yahoo.com)
    zunächst durch die Netzwerk-Richtlinie gesperrt und wurden für die Tests freigeschaltet. Auf einem
    normalen PC ist nichts davon nötig.

## Nachträge aus den Tests

36. **FinBERT-Download per HTTP statt Xet:** `HF_HUB_DISABLE_XET=1` wird gesetzt, weil der neue
    Xet-Download von Hugging Face hinter Proxys/Firewalls hängen bleiben kann. Der klassische
    HTTP-Download ist robuster. Lädt das Modell nicht, steht „Sentiment nicht verfügbar“ mit der
    gekürzten Fehlermeldung im Tab NEWS; beim nächsten News-Lauf (30 min) wird es erneut versucht.
37. **Sentiment blockiert den Scheduler nicht:** Der Initial-Load gibt die regulären Jobs frei, bevor
    das (beim ersten Mal ~440 MB große) Modell geladen wird.
38. **Datenbank `atlas.db` und `atlas.log`** liegen im App-Ordner und werden nicht versioniert.
