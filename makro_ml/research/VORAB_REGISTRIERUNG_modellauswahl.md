# Vorab-Registrierung: Auswahl und Bewertung der FX-Makro-Modelle (Audit 3)

**Status: FREIGEGEBEN am 28.11.2026 (zweite Freigabe des Nutzers) – Quellenprüfung abgeschlossen. Maßgeblich ist der Commit, mit dem diese Datei in `makro_ml/research/` aufgenommen wurde (Commit-ID siehe Git-Historie).**
Gültig erst mit Commit in `makro_ml/research/` nach ausdrücklicher Freigabe des Nutzers. Der Commit-Hash dieser
Datei wird in `data_alfred.json` (Feld `registrierung`) und im Cockpit angezeigt. Die Regel wird erst **nach** diesem
Commit auf Daten mit Ergebnis ab 01.01.2022 angewendet.

Festgelegte Entscheidungen des Nutzers (28.11.2026): BY q = 0,10 verbindlich (BH nur als Vergleich), nur ALFRED als
Entscheidungsgrundlage, Vorwärtstest als Append-only-Protokoll im veröffentlichten Artifact, Forschungsliste eingeklappt,
5 Bp Kosten im Ensemble, Startpunkt der Teilstichprobe fest 04.01.2008, Doppelbedingung 50 % **und** naive Regel.

## 1. Frage
Gibt es unter den Makro-Modellen des Cockpits (logistische Regression je Basis × Währung × Horizont) Modelle, deren
Richtungsprognose nach Korrektur für die gesamte getestete Modellfamilie belastbar besser ist als Zufall (50 %) **und**
als die naive Regel?

## 2. Was unverändert bleibt (wird nicht neu eingestellt)
- Modellrechnung: Features (Niveau, 3- und 12-Monats-Änderung), Veröffentlichungsfristen, ALFRED-Datenstände,
  L2-logistische Regression (λ = 2), Walk-Forward mit Refit alle 26 Wochen, mindestens 260 Wochen Training,
  Freitagsraster, Horizonte 10–100 Tage (5er-Schritte), 120, 150, 180, 240, 300 Tage (Kalendertage).
- Kandidaten: alle Basen und Währungen, die `pipeline.py` im Stand 79a4c4b rechnet. Keine Basis wird hinzugefügt
  oder entfernt. Zufallsbasen: 12 je Währung wie bisher.
- Kalibrierung: Verfahren wie bisher (p_kal = sigmoid(b · logit p), b ≥ 0, je Horizont-Gruppe).
- Etikett-Schwellen: Bullish ≥ 52 %, Bearish ≤ 48 % – künftig auf die **kalibrierte** Wahrscheinlichkeit.

## 3. Daten und Zeiträume
- **Entscheidungsgrundlage: nur die ALFRED-Variante.** FRED wird mit derselben Regel gerechnet und nur als
  „Gegenprüfung“ angezeigt; FRED-Modelle gehören nicht zur Testfamilie und entscheiden nichts.
- In der ALFRED-Variante nutzen nur 10 US-Reihen Echtzeit-Datenstände. Alle übrigen Basen (Länderreihen, Zinsen, CFTC,
  Kurse, BIS-Indizes) nutzen den **aktuellen Datenstand** und werden so gekennzeichnet (Feld `vintage` =
  „echtzeit“ bzw. „aktueller Datenstand“). Belegt (Quellenprüfung Q6): Arbeitsmarkt- und Handelsdaten der Länder werden
  nachträglich revidiert; Zinsreihen in der Stichprobe nicht.
- **Auswahlzeitraum:** Prognosen ab 04.01.2008, deren Ergebnis (Prognosetag + h Kalendertage) **vor dem 01.01.2022**
  feststand. Die Auswahlfunktion erhält ausschließlich diese Fälle.
- **Nachtest:** Prognosen mit Ergebnis ab 01.01.2022 bis zum Einfriertag. Bezeichnung zwingend: „Nachtest 2022–<Datum>
  (Zeitraum bereits früher eingesehen – nicht unabhängig)“. Er ändert die Auswahl nicht.
- **Vorwärtstest:** alle Prognosen ab dem Einfriertag (Datum des Commits dieser Registrierung). Einziger unabhängiger Test.

## 4. Prüfregel je Modell (Auswahlzeitraum)
1. **Nicht überlappende Teilstichprobe:** jede s-te Prognose mit s = ⌈h/7⌉ Wochen, beginnend fest mit der ersten
   Prognose des Auswahlzeitraums (04.01.2008 bzw. der ersten Prognose des Modells danach). Keine anderen Startwochen.
2. **Test A (besser als 50 %):** einseitiger Binomialtest der Treffer in der Teilstichprobe, p_A.
3. **Test B (besser als die naive Regel):** naive Regel exakt wie im Projekt (Mehrheitsrichtung der abgeschlossenen
   Trainingsfälle, alle 26 Wochen neu). Auf denselben Fenstern: b = nur Modell trifft, c = nur naive Regel trifft.
   p_B = einseitiger Binomialtest P(X ≥ b | n = b + c, 0,5) (exakter McNemar-Test, einseitig); b + c = 0 → p_B = 1.
4. **Doppelbedingung (Intersection-Union):** p = max(p_A, p_B).
5. **Mehrfachtest-Korrektur, verbindlich:** **Benjamini-Yekutieli, q = 0,10**, über die gesamte Familie = alle echten
   ALFRED-Kandidaten aller 8 Währungen, die die Pipeline rechnet (Stand heute 6.528; die tatsächliche Zahl wird
   gespeichert). Je Modell genau ein p-Wert. **BH (q = 0,10)** wird nur zum Vergleich angezeigt.
6. **Belastbar** ist ein Modell genau dann, wenn es nach Schritt 5 verworfen wird (Nullhypothese „nicht besser als 50 %
   oder nicht besser als naiv“). Keine weiteren Bedingungen, keine Höchstzahl.
7. **Bezeichnung der Tests:** „Binomial- und McNemar-Test auf nicht überlappenden Fenstern – Fehlerquote durch
   Simulation und Placebo empirisch geprüft, nicht exakt.“ Unabhängigkeit der Treffer wird nicht behauptet.
8. Newey-West/HAC entscheidet nirgends (weder Auswahl noch Nachtest noch Vorwärtstest). Hansen-Hodrick
   (gleichgewichteter Kern, L = ⌈h/7⌉ − 1) und Newey-West des Ensembles nur als Zusatzinformation.

## 5. Zufallskontrolle
Dieselbe Regel (Schritte 1–5, BY q = 0,10) auf die Zufallsmodelle der ALFRED-Variante als eigene Familie.
Ergebnis wird berichtet. Besteht ein Zufallsmodell, erscheint eine Warnung; die Regel wird deswegen nicht geändert.

## 6. Einfrieren
- Die Liste der belastbaren Modelle (Basis, Währung, Horizont) wird am Einfriertag einmal bestimmt und dauerhaft in
  `makro_ml/research/auswahl_eingefroren.json` gespeichert (mit Registrierungs-Hash, Familiengröße, allen p-Werten
  der belastbaren Modelle, Datum). Diese Datei wird mit Freigabe committet.
- Der tägliche Lauf wählt **nie** neu aus. Er schätzt nur die Gewichte der eingefrorenen Modelle nach unveränderter
  Spezifikation neu und berechnet ihre heutige Prognose.
- Eine Änderung der Regel oder der Kandidaten braucht eine neue Registrierung; bis dahin gesehene Daten gelten dann
  als verbraucht.

## 7. Anzeige im Cockpit
- **Hauptanzeige** (Heatmap, Führungsanzeige, Paarvergleich, Streudiagramm, Bias-Verlauf): nur eingefrorene belastbare
  Modelle, Etikett aus kalibrierter Wahrscheinlichkeit. Ist die Liste leer: **„Kein belastbares Signal“** – das ist ein
  korrektes Ergebnis.
- **Forschungsliste** (eingeklappt): übrige Kandidaten mit Kennzeichen „nicht signifikant – keine Prognose“; Roh-Richtung
  nur dort, beschriftet „Roh-Richtung (unkalibriert)“. Keine Farbe/Hervorhebung als Signal.
- **Realitäts-Check:** Welch-t-Test (einseitig) echte gegen Zufallsbasen (je Basis ein Wert, gemittelt über Horizonte),
  nur Auswahlzeitraum; die 8 p-Werte (je Währung einer) werden mit Holm korrigiert. Die Fehlerquote dieses Tests unter
  der zeitlichen und gegenseitigen Abhängigkeit der Basen ist **nicht geprüft**. Er ist daher **kein statistischer
  Nachweis**: Bei Holm-p < 0,05 lautet die Anzeige „Hinweis: über Zufall (Testannahmen nicht geprüft – kein Nachweis)“,
  sonst „nicht von Zufall unterscheidbar“. Belastbare Prognosekraft wird ausschließlich über die Prüfregel aus
  Abschnitt 4 festgestellt. Verhältnis der Bestehensquoten nur als beschreibende Zahl.
- **Nachtest-Fazit (Prognosen mit Ergebnis ab 01.01.2022 bis zum Einfriertag):**
  1. *Entscheidender Test:* dieselbe Doppelbedingung wie in Abschnitt 4 (Binomialtest gegen 50 % und McNemar-Test gegen
     die naive Regel auf nicht überlappenden Fenstern, p = max(p_A, p_B)), angewendet je eingefrorenem belastbarem
     Modell. Teilstichprobe: jede ⌈h/7⌉-te Prognose, fest beginnend mit der ersten Prognose, deren Ergebnis ab dem
     01.01.2022 feststeht. Bezeichnung „empirisch geprüft, nicht exakt“.
  2. *Ein p-Wert je Währung:* p_W = min(1, k_W · min_i p_i) über die k_W belastbaren Modelle der Währung
     (Bonferroni innerhalb der Währung).
  3. *Holm über die Währungen:* korrigiert werden genau diese p_W aller Währungen mit mindestens einem belastbaren Modell.
  4. *Urteil:* „im Nachtest signifikant (Zeitraum bereits eingesehen – nicht unabhängig)“ nur bei Holm-korrigiertem
     p_W < 0,05; sonst „**nicht statistisch nachgewiesen**“. Ohne belastbare Modelle: „kein Modell ausgewählt – kein Nachtest“.
  5. *Ensemble* (wie bisher: je Basis eine Stimme, Position ±1 bei |Score| ≥ 0,1, sonst 0, wöchentlich, **netto nach
     5 Bp je umgeschichteter Einheit**, Umschlag = |Δ Position|, Einstieg zählt; brutto 0 Bp zum Vergleich): Rendite,
     Sharpe Ratio, Drawdown und Newey-West-p nur **beschreibend**, beschriftet „kein Test – Fehlerquote nicht geprüft“.
     Das Ensemble entscheidet nicht über das Urteil.

## 8. Vorwärtstest (Append-only-Protokoll im Artifact)
- Datei `vorwaerts_protokoll.json` im veröffentlichten Artifact. Der tägliche Lauf liest die veröffentlichte Fassung,
  hängt **nur neue Einträge** an und veröffentlicht sie wieder. Bestehende Einträge werden nie verändert oder entfernt.
- Ein Eintrag je Freitagsprognose und Modell der eingefrorenen Liste: Datum, Modell, Roh- und kalibrierte
  Wahrscheinlichkeit, Etikett, naive Prognose, Kurs am Prognosetag; das Ergebnis wird als **eigener, späterer Eintrag**
  angehängt, sobald Prognosetag + h feststeht (kein Nachtragen in alte Einträge).
- Manipulationsschutz: jeder Eintrag enthält den SHA-256 des vorherigen Eintrags (Hash-Kette). Der Lauf prüft die
  Kette vor dem Anhängen; ist sie gebrochen oder fehlen veröffentlichte Einträge, wird nichts angehängt, nicht
  veröffentlicht und ein Fehler berichtet.
- Ist die eingefrorene Liste leer, wird je Freitag ein Eintrag „0 belastbare Modelle“ geschrieben.
- Auswertung je Modell mit derselben Doppelbedingung (Schritte 1–4) auf nicht überlappenden Fenstern ab dem
  Einfriertag, BY q = 0,10 innerhalb der eingefrorenen Liste; angezeigt erst ab 30 abgeschlossenen nicht überlappenden
  Fenstern, vorher „läuft – noch keine Aussage“.

## 9. Bewusst dokumentierte Einschränkungen (bleiben im Cockpit und im Bericht)
- Prognoserichtungen sind sehr träge (Median 97,7 % gleiche Richtung wie Vorwoche), Renditen haben Volatilitäts-
  cluster und fette Ränder; die Treffer nicht überlappender Fenster sind daher nicht unabhängig. Die Fehlerquote der
  Doppelbedingung wurde empirisch geprüft (Simulation ≤ 2,1 %, Placebo auf echten Reihen ≤ 1,9 %); der Test allein
  gegen 50 % hält sie **nicht** (bis 7,8 %) und wird nie allein als Beleg verwendet.
- Regimewechsel (z. B. andere Zinsphase nach 2022) wurden nicht simuliert; das Placebo deckt nur die Struktur 2008–2021 ab.
- Lange Horizonte haben wenige unabhängige Fenster (h = 300: ≈ 17) und können praktisch nicht bestehen.
- Der Zeitraum ab 2022 ist bereits eingesehen und kein unabhängiger Test.
- Länderdaten in der ALFRED-Variante sind der aktuelle Datenstand (Arbeitsmarkt und Handel nachweislich revidiert);
  Veröffentlichungsfristen sind 2018–2026 gemessen und rückwirkend angewendet.

## 10. Berichtspflicht
Ergebnisse werden unverändert berichtet, auch wenn kein Modell besteht. Keine Wiederaufnahme ausgeschlossener Modelle
wegen guter Einzelzeiträume. Keine Anpassung von Parametern nach Betrachtung von Nachtest- oder Vorwärtstest-Ergebnissen.

## 11. Quellen
Siehe `QUELLENPRUEFUNG_audit3.md` (abgeschlossen 28.11.2026). Keine Abweichung stellt eine Berechnung oder diese
Methodik infrage. Als **Annahmen** gelten (Quelle nicht erreichbar): Revisionspolitik der BIS-Wechselkursindizes (Q4c),
CFTC-Veröffentlichungstag (Q7), ICE-Originaldokument (Q8, numerisch konsistent). Die statistischen Verfahren sind über
statsmodels 0.15 / scipy 1.18 und Herleitung bestätigt; die Originalartikel wurden nicht eingesehen.
