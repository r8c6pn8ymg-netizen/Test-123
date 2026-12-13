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
