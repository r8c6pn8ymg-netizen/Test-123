# Vorab-Registrierung: „Andere Modelle“ – Familie 2 (Konsum, Kredit, Frühindikatoren)

**Geschrieben am 02.12.2026, bevor ein einziges Modell dieser Familie gerechnet wurde.** Auftrag des Nutzers vom
02.12.2026: frei verfügbare Konsumdaten (US-Konsumkredite, reale Konsumausgaben, Sparquote, Einzelhandelsumsätze je Land)
und weitere offizielle, bisher nicht genutzte Daten als eigene Modellfamilie „Andere Modelle“ testen und täglich
aktualisieren – mit derselben Prüfregel wie die bestehenden Währungsmodelle (Audit 3). Die SHA-256-Prüfsumme dieser Datei
wird beim Einfrieren in `research/auswahl_andere_eingefroren.json` gespeichert; jede spätere Änderung der Datei ist damit
erkennbar.

## 1. Frage
Gibt es unter Modellen auf Basis von Konsum-, Kredit-, Immobilien-, Geldmengen- und Frühindikator-Daten Modelle, deren
Richtungsprognose für eine der 8 Währungen nach Korrektur für **diese** Familie belastbar besser ist als 50 % **und** als
die naive Regel?

## 2. Abgrenzung zur bestehenden Familie
- Eigene Familie, eigener Reiter „Andere Modelle“, eigene eingefrorene Auswahl. Die bestehende Familie (6.528 Kandidaten,
  eingefroren am 28.11.2026) und ihr Vorwärtstest bleiben unverändert und werden durch diese Familie nicht berührt.
- Keine Basis der bestehenden Familie wird hier wiederholt (z. B. RRSFS, UMCSENT bleiben dort).
- Weil jetzt zwei Familien getestet werden, wird zusätzlich als **Gegenprüfung** (entscheidet nichts) berichtet, wie viele
  Modelle die Regel bestehen, wenn BY über beide Familien gemeinsam angewendet wird.

## 3. Basen (vollständige Liste, nichts wird nachträglich hinzugefügt oder entfernt)
Transformation YoY = Veränderung zum Vorjahresmonat in %. Frist = Tage nach **Ende** des Beobachtungsmonats (wie im
bestehenden Code: Monatsende + Frist), ab denen der Wert als bekannt gilt – vorsichtig gewählt, eher zu spät als zu früh.
Vierteljährliche Reihen werden auf die drei Monate des Quartals verteilt; die Frist gilt ab Ende des ersten Quartalsmonats
und liegt damit für alle drei Monate nach der tatsächlichen Veröffentlichung. „ALFRED“ = Echtzeit-Datenstände, sonst
„aktueller Datenstand“ (nachträgliche Revisionen enthalten – so gekennzeichnet).

US-Reihen (für alle 8 Währungen; Quelle FRED/ALFRED):

| ID | Inhalt | Reihe | Transformation | Frist | Datenstand |
|---|---|---|---|---|---|
| REVOLSL | revolvierende Konsumkredite (v. a. Kreditkarten) | REVOLSL | YoY | 70 | ALFRED |
| NONREVSL | nicht revolvierende Konsumkredite (Auto, Ausbildung) | NONREVSL | YoY | 70 | ALFRED |
| PCE-REAL | reale Konsumausgaben | DPCERA3M086SBEA | YoY | 62 | aktuell |
| PSAVERT | Sparquote der Haushalte | PSAVERT | Niveau | 62 | ALFRED |
| DSPIC96 | real verfügbares Einkommen | DSPIC96 | YoY | 62 | ALFRED |
| HOUST | Baubeginne | HOUST | YoY | 50 | ALFRED |
| PERMIT | Baugenehmigungen | PERMIT | YoY | 50 | ALFRED |
| M2SL | Geldmenge M2 | M2SL | YoY | 55 | ALFRED |
| HPI-US | Hauspreise (Case-Shiller national) | CSUSHPINSA | YoY | 95 | aktuell |
| CC-DELINQ | Zahlungsausfälle Kreditkarten (Quote, vierteljährlich) | DRCCLACBS | Niveau | 150 | aktuell |
| CLI-US | OECD-Frühindikator USA | OECD DF_CLI LI | Niveau | 45 | aktuell |

Länder-Differenzen (Land minus USA, je Währung des Landes; Quelle OECD SDMX, Euro = Euroraum EA20):

| ID | Inhalt | OECD-Reihe | Transformation | Frist | Datenstand |
|---|---|---|---|---|---|
| RETAIL-Diff | Einzelhandelsvolumen YoY minus USA | DF_INDSERV TOVM G47, saisonbereinigt (monatlich; NZ vierteljährlich) | YoY | 75 (NZ 140) | aktuell |
| CCI-Diff | Verbrauchervertrauen minus USA | DF_CLI CCICP | Niveau | 45 | aktuell |
| CLI-Diff | OECD-Frühindikator minus USA (Euro: Deutschland) | DF_CLI LI | Niveau | 45 | aktuell |

Länder ohne Daten oder mit veralteten Daten entfallen automatisch nach der bestehenden Regel (älter als 300 Tage + Frist),
z. B. Australien beim Einzelhandel (OECD-Daten enden 2025-Q2) und CLI für Schweiz und Neuseeland (nicht veröffentlicht).
Nicht aufgenommen, weil nicht frei verfügbar: tatsächliche Kartenumsätze (Visa, Mastercard, Banken), Abo-Zahlen (Netflix u. a.).

## 4. Modellrechnung und Prüfregel – identisch zur bestehenden Registrierung (Audit 3)
- Features, L2-logistische Regression, Walk-Forward mit Refit alle 26 Wochen, mindestens 260 Wochen Training,
  Freitagsraster, dieselben 24 Horizonte, 12 Zufallsbasen je Währung als Kontrolle.
- Auswahlzeitraum: Prognosen ab 04.01.2008 mit Ergebnis vor 01.01.2022.
- Prüfregel je Modell: nicht überlappende Teilstichprobe (jede ⌈h/7⌉-te Woche), Binomialtest gegen 50 % und exakter
  einseitiger McNemar-Test gegen die naive Regel, p = max; **Benjamini-Yekutieli q = 0,10 über alle echten Kandidaten
  dieser Familie**; BH nur zum Vergleich; Hansen-Hodrick nur zur Information.
- Kalibrierung wie bisher, aber nur aus den Fällen dieser Familie.
- Nachtest: Ergebnis ab 01.01.2022 bis zum Einfriertag – nur Information, ändert die Auswahl nicht.

## 5. Einfrieren und Anzeige
- Nach dem ersten vollständigen Lauf wird die Liste der belastbaren Modelle eingefroren
  (`research/auswahl_andere_eingefroren.json`, mit Familiengröße, Zufallskontrolle und Prüfsumme dieser Datei). Danach wird
  nie neu ausgewählt; tägliche Läufe aktualisieren nur Prognosen und Anzeigen.
- Reiter „Andere Modelle“ mit denselben drei Ansichten wie die bestehenden Währungsmodelle: offizielle Auswahl
  (belastbar, Standard), Top 50 je Währung nach der früheren Regel (nur Anzeige, ohne Mehrfachtest-Korrektur), alle Kandidaten.
- Vorwärtstest: Besteht mindestens ein Modell, wird ein eigenes Append-only-Protokoll erst nach gesonderter Freigabe des
  Nutzers eingerichtet; bis dahin wird kein Vorwärtstest für diese Familie geführt.
