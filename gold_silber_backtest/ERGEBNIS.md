# Gold & Silber – Kombinations-Backtest (Stand 14.12.2026)

## Daten
- Gold/Silber: OANDA Woche (1988–2026), Monat (1971–2026), Tag OANDA (2019/2021–2026) + COMEX-Futures (Yahoo, 2000–2026)
- Makro (Yahoo): 10J-, 5J-, 3M-US-Rendite, Dollar-Index, S&P 500, VIX, Öl, Kupfer, TIP/IEF (Inflationserwartung); alle Makrowerte um 1 Tag verzögert (kein Look-ahead)
- Kosten: Gold 0,05 %, Silber 0,10 % pro Round-Trip

## Ablauf
1. ~350 Einzelbedingungen pro Zeiteinheit (EMA, EMA-Kreuzungen, RSI, Momentum-Rang, Hoch/Tief-Ausbrüche, Serien, IBS, Volatilität,
   Zinsänderungen, Zinskurve 10J–3M, Dollar, S&P, VIX, Öl, Kupfer/Gold, Gold/Silber-Ratio, Wochentag, Monat)
2. Alle Einzel- und Zweierkombinationen + Dreierkombinationen × 5–6 Haltedauern; > 3 Mio. Kombinationen, ~0,9 Mio. mit genug Trades
3. Auswahl NUR in-sample, Test in zwei getrennten Out-of-Sample-Perioden; danach Parameter-Sensitivität, Kostenstress
   und Forward-Test auf einer anderen Datenquelle (OANDA Spot)

| Zeiteinheit | In-Sample | OOS 1 | OOS 2 |
|---|---|---|---|
| Tag | 2000–2013 | 2014–2019 | 2020–2026 |
| Woche | 1988–2007 | 2008–2016 | 2017–2026 |
| Monat | 1971–1999 | 2000–2012 | 2013–2026 |

## Kernergebnisse
- Die in-sample besten Kombinationen sind out-of-sample im Schnitt wertlos bis negativ (Overfitting).
- Kurzfristig (1–20 Tage): IS→OOS-Rangkorrelation ≈ 0 → keine stabile Kurzfrist-Kante.
  - IBS<0.2 sah auf Futures gut aus, versagte aber auf OANDA-Spot → verworfen.
  - „10J-Rendite fällt über 2 Tage → 1 Tag Long“ hält auf beiden Datenquellen, aber mit doppelten Kosten ist die Kante weg → nur Beobachtung.
- Langfristig: **Long, solange 10J-US-Rendite tiefer als vor 26 Wochen** (stabil für 17–26 Wochen):

| 1988–2026 (Woche) | CAGR | Buy&Hold | Sharpe | B&H | MaxDD | B&H DD | Zeit im Markt |
|---|---|---|---|---|---|---|---|
| Gold | 5,9 % | 6,0 % | 0,56 | 0,44 | −32 % | −44 % | 53 % |
| Silber | 10,3 % | 5,4 % | 0,56 | 0,33 | −45 % | −74 % | 53 % |

Aktueller Stand: 10J 4,88 % vs. 4,49 % vor 26 Wochen → Regime AUS (kein Long).

## Pine v6
- `zins_regime_woche.pine` – Langfrist-Indikator/Strategie (Wochenchart)
- `zins_impuls_tag.pine` – Kurzfrist (Tageschart), schwach, nur zur Beobachtung

## Nachtest: Bollinger, MACD, Stochastik, 1J/2J/5J-Zinsen, Spread 10J-2J, Short-Seite
- 1J/2J-Zinsen aus 3M- und 5J-Rendite interpoliert (FRED nicht erreichbar).
- Bollinger, MACD, Stochastik (Woche/Monat): kein robustes Einzelsignal bei Gold; Silber Monat: nur Momentum-Spur (Stoch14>80 → 2–3 Monate halten).
- Zinslaufzeit für die Regime-Regel: 10J am stabilsten; 5J ähnlich, 2J/1J/3M schwankender; Spread 10J-2J wertlos.
- Short wenn nicht grün: Gold schlechter (Sharpe sinkt, MaxDD −52 %); Silber CAGR 11,6 % statt 10,3 %, aber MaxDD −76 % → kein Mehrwert.
- Filter (MACD, BB-Mitte, EMA) mit UND/ODER verknüpft: keine Verbesserung.
