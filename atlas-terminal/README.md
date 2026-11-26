# Atlas Terminal

Ein lokales Mini-Finanzterminal im Stil klassischer Profi-Terminals: schwarzer Hintergrund,
amberfarbene Monospace-Schrift, dichte Datenpanels, Befehlszeile und Funktionstasten.
Alle Zahlen stammen aus kostenlosen, öffentlich zugänglichen Quellen – ohne API-Key, ohne Account.
Es gibt keine Beispiel- oder Platzhalterzahlen: Fällt eine Quelle aus, steht im Panel
„Daten nicht verfügbar“ mit der Fehlermeldung.

> **Keine Anlageberatung. Daten verzögert und ohne Gewähr. Nur für den privaten Gebrauch.**

## Start

| System | Start |
|---|---|
| Windows | Doppelklick auf `start.bat` |
| macOS | `./start.sh` im Terminal (oder Doppelklick auf `start.command` im Finder) |
| Linux | `./start.sh` |

Voraussetzung ist nur **Python 3.10 oder neuer** (getestet mit 3.13). Das Startskript

1. legt beim ersten Mal eine virtuelle Umgebung `.venv` an,
2. installiert die Abhängigkeiten mit festen Versionen (`requirements.txt`, `requirements-torch.txt`;
   unter Windows/Linux kommt `torch` als kleine CPU-Version von `download.pytorch.org/whl/cpu`),
3. startet die App und öffnet <http://localhost:8000> im Browser.

Der erste Start dauert einige Minuten (Installation, dann Initial-Load aller Daten; das FinBERT-Modell
mit ca. 440 MB wird einmalig von Hugging Face geladen). Die Oberfläche zeigt währenddessen
den Fortschritt („Lade Kurse 5/22 …“). Spätere Starts sind schnell.
Beenden mit `Strg+C` bzw. durch Schließen des Fensters.

Optional: `start.sh --no-browser` startet ohne Browser.

## Bedienung

**Befehlszeile** (oben, Eingabe mit Enter; Tippen springt automatisch hinein):

| Befehl | Wirkung |
|---|---|
| `AAPL` | QUOTE für AAPL |
| `SAP.DE FA` | Fundamentaldaten für SAP |
| `AAPL NEWS` / `AAPL RISK` | Schlagzeilen bzw. Risiko des Titels |
| `MKTS`, `QUOTE`, `FA`, `RISK`, `NEWS`, `ECO` | Tab öffnen |
| `ADD NFLX` | Ticker bei Yahoo Finance prüfen, in `config.yaml` aufnehmen, sofort Daten laden |
| `WL TSLA` | Ticker zur Watchlist hinzufügen/entfernen |
| `HELP` | alle Befehle |

**Funktionstasten:** F1 MKTS · F2 QUOTE · F3 FA · F4 RISK · F5 NEWS · F6 ECO · ESC schließt die Hilfe.

### Tabs

- **MKTS** – SPY, QQQ, DAX, Euro Stoxx 50, MSCI World (URTH), VIX, EUR/USD; die Watchlist mit Kurs,
  Veränderung absolut/in % und Währung; Makro-Streifen (EZB-Zins, Fed-Zins, US 10J, Bund 10J,
  2s10s-Spread, Inflation USA und Eurozone ggü. Vorjahr). Unten wählt man die Watchlist aus dem
  Universum – sie wird im Browser (localStorage) gespeichert.
- **QUOTE** – Kurschart 1M/6M/1J/5J mit Volumen, GD50, GD200, 52-Wochen-Hoch/-Tief und
  „Performance vs. MSCI World (1J)“ mit klarer JA/NEIN-Anzeige.
- **FA** – letzte 8 Quartale: Umsatz, Nettogewinn, verwässertes EPS, Brutto- und Nettomarge.
  Berechnete Werte (Q4 = Geschäftsjahr − Q1…Q3, Bruttomarge aus Umsatzkosten) sind blau mit `*`
  markiert. Bei US-Titeln zusätzlich die neuesten 10-K/10-Q/8-K-Meldungen mit Link zur SEC.
- **RISK** – je Watchlist-Titel: Volatilität, Rendite, Sharpe, Beta gegen SPY und MSCI World,
  Max Drawdown, historischer VaR 95 % (1 Tag); dazu eine Korrelations-Heatmap.
- **NEWS** – je Ticker die 10 neuesten Schlagzeilen mit Verlag, Datum, Link, Quelle
  (Yahoo oder Google News) und FinBERT-Sentiment mit Konfidenz; Ø Sentiment je Ticker; Umschalter EN/DE.
- **ECO** – Leitzinsen Fed vs. EZB, Inflation USA vs. Eurozone, Arbeitslosigkeit USA vs. DE,
  aktuelle US-Zinskurve (3M, 2J, 10J), Bund 10J im Zeitverlauf, Status aller FRED-Serien.

Jedes Panel zeigt Quelle und Zeitpunkt der letzten Aktualisierung (Europe/Berlin). Zahlen im Format
1.234,56, Datumsangaben als TT.MM.JJJJ.

## Neue Ticker hinzufügen

- In der Befehlszeile `ADD <TICKER>` eingeben (Yahoo-Finance-Symbol, z. B. `ADD NFLX`, `ADD BMW.DE`).
  Der Ticker wird per yfinance geprüft, mit Name/Region/Typ ans Ende von `config.yaml` angehängt
  und sofort geladen (Kurse, Fundamentaldaten, News).
- Oder `config.yaml` von Hand bearbeiten (Abschnitt `tickers`, je Eintrag `symbol`, `name`,
  `region` US/DE, `type` Aktie/ETF/Index) und neu starten.

In `config.yaml` bitte außerdem **`sec_contact_email`** eintragen. Die SEC verlangt einen
User-Agent mit Kontaktadresse; ist das Feld leer, wird ein generischer Platzhalter genutzt und im
Log (`atlas.log`) sowie in der Kopfzeile darauf hingewiesen.

## Datenquellen und Grenzen

| Bereich | Quelle | Grenzen |
|---|---|---|
| Kurse | Yahoo Finance über die Bibliothek `yfinance` (Batch-Download, `auto_adjust=True`, 3 Versuche mit Backoff) | **verzögert**, inoffizielle Schnittstelle, kann sich jederzeit ändern; Aktualisierung alle 15 min nur während Xetra (9:00–17:30) oder US-Handel (9:30–16:00 New York), Mo–Fr; Feiertage werden nicht berücksichtigt |
| News | yfinance `Ticker.news` + Google News RSS (EN, für DE-Titel zusätzlich DE) | Schlagzeilen ohne Volltext; Google-Suche über den Firmennamen kann auch Unpassendes finden |
| Sentiment | FinBERT (`ProsusAI/finbert`, Hugging Face) lokal auf der CPU | **versteht nur Englisch** – deutsche Schlagzeilen erhalten „kein Score“; Modell-Download ca. 440 MB beim ersten Start |
| Fundamentaldaten US | SEC EDGAR (`company_tickers.json`, `companyfacts`, `submissions`), max. 5 Requests/s | XBRL-Tags unterscheiden sich je Unternehmen; Q4 wird aus Geschäftsjahr minus Q1–Q3 berechnet; Banken (z. B. JPM) melden keine Bruttomarge |
| Fundamentaldaten DE | yfinance `quarterly_income_stmt` (Yahoo Finance) | **deutlich dünner**: meist nur 4–6 Quartale, einzelne Felder fehlen – es wird nur angezeigt, was vorhanden ist |
| Makro | FRED-CSV (St. Louis Fed): DFF, DGS3MO, DGS2, DGS10, CPIAUCSL, UNRATE, ECBDFR, IRLTLT01DEM156N, CP0000EZ19M086NEST, LRHUTTTTDEM156S | Monatsdaten erscheinen mit Verzögerung; Bund 10J nur monatlich |
| Charts | Chart.js 4.4.1 vom CDN jsDelivr | ohne Internet keine Charts (Tabellen funktionieren weiter) |

**Wichtig:** Daten von Yahoo Finance dürfen laut deren Nutzungsbedingungen **nur privat** genutzt
werden. Die App ist ausschließlich für den persönlichen Gebrauch gedacht.

## Technik

- Backend: Python, FastAPI, APScheduler (im selben Prozess), SQLite (`atlas.db`, eine Datei).
- Frontend: statisches HTML/CSS/Vanilla-JS, kein Build. Liest ausschließlich die eigenen
  API-Endpunkte (`/api/status`, `/api/universe`, `/api/markets`, `/api/quote/{ticker}`, `/api/fa/{ticker}`,
  `/api/risk`, `/api/news`, `/api/eco`, `/api/help`, `POST /api/add`).
- Zeitpläne: Kurse alle 15 min (bei offener Börse), News + Sentiment alle 30 min,
  Fundamentaldaten + FRED täglich um 06:30 Uhr (Europe/Berlin). Beim Start läuft ein Initial-Load.
- Logs: `atlas.log`.

## Risikokennzahlen

Tagesdaten, letzte 252 Handelstage, Log-Renditen r_t = ln(P_t / P_{t-1}) auf adjustierten Schlusskursen.
Volatilität = std(r, ddof=1)·√252 · Rendite = mean(r)·252 · Sharpe = (Rendite − risikoloser Zins)/Volatilität
(USD: DGS3MO/100, EUR: ECBDFR/100) · Beta = cov/var gegen SPY und URTH nach Inner Join der Datumsreihen ·
Max Drawdown = größter Rückgang Hoch→Tief · VaR 95 % = 5-%-Quantil von r · Korrelation auf gemeinsamen Handelstagen.

## Tests

```
.venv/bin/python -m pytest          # Windows: .venv\Scripts\python -m pytest
```

Enthalten: Kennzahlen mit Handrechnung, EDGAR-Parser (Quartalsfilter, Q4), News-Parser,
Abgleich AAPL/SAP.DE mit frischen yfinance-Daten (Toleranz 0,5 %, braucht Internet),
Smoke-Test aller Endpunkte, Anti-Fake-Check (kein `random`/`faker` im App-Code).
