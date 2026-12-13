# Sentiment-Cockpit – Übergabe

Diese Datei beschreibt, wie das Sentiment-Cockpit und der zugehörige TradingView-Indikator gebaut sind, damit eine andere Sitzung es nachbauen oder erweitern kann.

- **Branch:** `claude/elegant-albattani-ufio8v` im Repository `r8c6pn8ymg-netizen/test-123`
- **Live-Cockpit (claude.ai Artifact, Typ „Data“/Dashboard):** https://claude.ai/artifact/SvouzpHv5rwu4QrMVKyy8h
- **Wöchentliche Aktualisierung:** geplante Aufgabe „Sentiment-Cockpit wöchentlich aktualisieren“, freitags 11:23 Uhr (Europe/Berlin)

## Was das Cockpit zeigt

Stimmung am US-Aktienmarkt (S&P 500, Wochenbasis) als Score 0–100.

```
Score = (2 × Kurs-Oszillator + AAII + CNN Fear & Greed) / 4
```

| Baustein | Berechnung | Daten |
|---|---|---|
| Kurs-Oszillator | Mittel aus RSI(9), Lage in 13-Wochen-Spanne (Hoch/Tief), Z-Score 20 Wochen (50 + 20·z, auf 0–100 begrenzt) | S&P-500-Wochenkurse |
| AAII | Bullen − Bären, 4-Wochen-Schnitt der echten Umfragewerte, −30…+30 → 0…100 | aaii.com, seit 1987 |
| CNN Fear & Greed | Wochenwert 0–100 | CNN, seit Juli 2020 |
| BofA Fund Manager Survey | nur Anzeige, fließt NICHT ein (im Backtest kein Kontra-Vorteil) | hedgefundtips.com (monatlich, aus Screenshots abgelesen) |

Zonen (Kontra-Lesart): ≤ 20 extreme Angst, ≤ 25 Angst (grün = Kaufchance) · ≥ 75 Gier, ≥ 80 extreme Gier (rot = Vorsicht).

## Aufbau der Seite (research/dashboard/index.html)

Untereinander, deutsch, Dashboard-Typ von claude.ai mit d3:

1. Kopfzeile mit Satz „Stimmung … Gesamt-Score X von 100, das ist <Zone>“
2. Kacheln: Gesamt-Score (mit Zonen-Pille), Kurs-Oszillator, AAII (Wert + 4W-Schnitt), CNN, BofA (Sentiment + Cash %)
3. Chart „S&P 500 mit Sentiment-Zonen“: Log-Kurslinie, farbige Wochenstreifen nach Zone, Zeitraum-Buttons 3 J / 5 J / 10 J / Alle, Tooltip mit Fadenkreuz (auch per Finger)
4. Chart „Gesamt-Score und Einzelquellen“: Score, AAII skaliert, CNN; Bänder 0–20 und 80–100
5. Tabelle „Was hat im Backtest funktioniert?“ (backtest.csv)
6. TradingView-Code mit Button „Code kopieren“ und Vorschau
7. Aufklappbereich „So entsteht der Score und was er nicht kann“

Datenquellen des Artifacts: `weekly` (sentiment_weekly.csv), `backtest` (backtest.csv, fest), `pinecode` (tradingview_code.txt), Calc `latest` (letzte Zeile).

## Dateien

| Datei | Zweck |
|---|---|
| `research/update_data.py` | lädt AAII (xls) und CNN (JSON), baut `research/dashboard/sentiment_weekly.csv` und ruft `make_pine.py` auf |
| `research/make_pine.py` | erzeugt `sentiment_fear_greed.pine` mit fest eingebetteten AAII-, CNN- und BofA-Daten |
| `research/data/*.csv` | Rohdaten: aaii, cnn, bofa_sent, bofa_cash, spx_weekly |
| `research/dashboard/index.html` | die Cockpit-Seite |
| `research/backtest_full.py`, `research/backtest_v3_summary.csv` | Backtest über S&P, Nasdaq, Dow, Gold, Silber, Dollar-Index |
| `sentiment_fear_greed.pine` | TradingView-Indikator v3 (Pine v6) |

Netzwerk-Freigaben der Umgebung: www.aaii.com, production.dataviz.cnn.io, edition.cnn.com, www.hedgefundtips.com. Yahoo Finance und stooq sind von Cloud-Servern aus gesperrt.

## Backtest-Ergebnis (Kurzfassung)

- Aktienindizes 2017–2026: Angst-Zone danach +7 bis +8 Prozentpunkte über dem Durchschnitt (13 Wochen), Gier-Zone −2,5 bis −4.
- Vor 2017 deutlich schwächerer Vorteil.
- Gold, Silber, Dollar: kein verlässlicher Vorteil → dort im Indikator AAII/CNN automatisch aus.

## Nachbauen in einer anderen Sitzung

1. Branch auschecken, `pip install pandas xlrd openpyxl`.
2. `cd research && python3 update_data.py` (braucht die Netzwerk-Freigaben oben).
3. Für ein neues Cockpit: Artifact vom Typ „Data“ anlegen, die drei Dateien aus `research/dashboard/` als Assets hochladen, Datasets `weekly`, `backtest`, `pinecode` anlegen und `index.html` als Seite schreiben.
4. Das bestehende Cockpit nicht doppelt anlegen, sondern über seine URL aktualisieren.

## Seite „Sentiment Overall“ (Reiter im Cockpit)

- Daten: `research/dashboard/sentiment_overall.csv` (gebaut von `build_overall()` in `research/update_data.py`), Dataset `overall`; Backtest `overall_backtest.csv`, Dataset `overallbt`.
- Quellen je 0–100: Kurs-Momentum, AAII (4W), CNN, BofA (×10), Stocktwits SPY (`research/data/stocktwits_spy.csv`, über das Stocktwits-Tool `get_sentiment_history`).
- Zonen: Angst ≤ 30 = Kaufbereich, Gier ≥ 70 = Vorsicht. Konsens: Kaufbereich bei ≥ 2 Quellen in Angst, Vorsicht bei ≥ 2 in Gier (Kontra-Lesart; „gute Stimmung = kaufen“ hat im Backtest beim S&P 500 versagt).
- Aufbau: Konsens-Chart (S&P eingefärbt) + Ring-Diagramm, Balkendiagramm je Quelle, 5 Einzelcharts mit S&P, Backtest-Tabelle.

## Google Trends über SerpApi (nur Anzeige)

- Abruf: SerpApi `engine=google_trends`, `data_type=TIMESERIES`, `geo=US`, `date="today 5-y"`, Schlüssel aus `SERPAPI_KEY` als Query-Parameter `api_key` (nie in Dateien oder Commits). Je Begriff ein Abruf, also 3 Abfragen pro Aktualisierung. Direkter Abruf bei trends.google.com wird gesperrt (429).
- Begriffe: „stock market crash“, „recession“ (Angst, invertiert), „buy stocks“ (Gier). Wochenwerte in `research/data/google_trends.csv` (Spalte `partial` = unvollständige laufende Woche, wird verworfen).
- Aufbereitung (`load_gtrends()` in `research/update_data.py`): je Begriff gleitendes Perzentil nur aus der Vergangenheit (mind. 26 Wochen; rangbasiert, daher unempfindlich gegen Googles Skalierung auf das Fenster-Maximum), Angst-Begriffe 100 − Perzentil, Mittel = Gier-Index 0–100. Die Google-Woche So–Sa gilt erst ab dem Montag danach (+8 Tage), Einstieg zum Freitagsschluss dieser Woche.
- In `build_overall()` als Spalten `gtrends`, `gtrends_pct`, `gtrends_sig`; Signal wie die anderen Kontra-Quellen (Perzentil ≤ 10 Kaufen, ≥ 90 Verkaufen).
- Backtest (`overall_backtest.csv`, Zeilen „Google Trends IS 2022–2023“ / „OOS 2024–2026“): Verkaufen in beiden Zeiträumen unter dem Schnitt (13 Wo.: −0,9 % vs. 5,7 %; 1,8 % vs. 3,9 %), Kaufen darüber, aber nur 7 bzw. 5 Kaufwochen; Spearman(Perzentil, 13-Wochen-Rendite) −0,31 / −0,25 bei stark überlappenden Renditen. Im Gesamtsignal 2023–2026 kein klarer Zusatznutzen. → `GTRENDS_IN_CONSENSUS = False`: nur Anzeige im Cockpit (Panel „Google Trends (USA) · nur Anzeige“ mit Hinweis).
- Free-Tarif SerpApi (Stand 13.12.2026: 250 Abfragen/Monat laut account.json). Neu bewerten, wenn mehr Historie vorliegt.
