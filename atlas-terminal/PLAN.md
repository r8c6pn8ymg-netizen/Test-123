# Atlas Terminal – Plan

- [x] Projektgerüst `atlas-terminal/`, requirements (fest), config.yaml mit Kommentaren
- [x] SQLite-Schicht (Schema, Upserts, Job-Status, Fehler, Fortschritt)
- [x] Kurse: yfinance-Batch (auto_adjust=True, 3 Versuche mit Backoff), Währungen, Marktzeiten
- [x] Makro: FRED-CSV (10 Serien), Fehler je Serie
- [x] Fundamentaldaten US: EDGAR (CIK-Zuordnung, companyfacts, submissions, 5 Req/s, UA aus config)
- [x] EDGAR-Parser: 90-Tage-Filter, Q4 = GJ − Q1..Q3 („berechnet“), Bruttomarge-Fallback
- [x] Fundamentaldaten DE: yfinance quarterly_income_stmt; ETF/Index → „nicht anwendbar“
- [x] News: yfinance (robust), Google News RSS EN (+DE für DE-Ticker), Dubletten, Suffix, 10 neueste
- [x] Sentiment: FinBERT CPU, nur EN, Cache je Schlagzeile, ehrliche Fehlermeldung
- [x] Risikokennzahlen (Log-Renditen, Vol, Rendite, Sharpe, Beta SPY/URTH, MDD, VaR, Korrelation)
- [x] Scheduler (15 min Kurse bei offener Börse, 30 min News, täglich FA/FRED) + Initial-Load mit Fortschritt
- [x] FastAPI-Endpunkte (nur DB-Lesen) + ADD
- [x] Frontend: Befehlszeile, F1–F6-Tabs, 6 Tabs, deutsches Zahlen-/Datumsformat, Watchlist in localStorage
- [x] start.sh / start.bat (venv, Installation, Start, Browser öffnen)
- [x] Tests: Kennzahlen (Handrechnung), EDGAR-Parser, Echtdatenabgleich AAPL/SAP.DE, Smoke-Test, Anti-Fake
- [x] README.md, DECISIONS.md
- [x] Verifikation: Install, Tests, App-Start, Initial-Load, alle Tabs per API + Headless-Browser (Konsole ohne Fehler)
