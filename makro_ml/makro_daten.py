"""Reiter "Makrodaten": lange Historien je Land (nur Anzeige, keine Modelle, keine Prognosen).

Reihen (monatlich, Quartalsreihen bleiben quartalsweise):
  * Inflation      Verbraucherpreise ggü. Vorjahr in %          BIS WS_LONG_CPI (…771)        ab 1914 (je nach Land)
  * Leitzins       Leitzins der Notenbank in %                   BIS WS_CBPOL                   ab 1946 (je nach Land)
  * Realzins       Leitzins minus Inflation                      aus den beiden Reihen oben
  * Renditen       Staatsanleihen 2/5/10/30 J in %               10 J: FRED/OECD, Euroraum EZB; 2/5/30 J: nationale Quellen
  * Arbeitslos     Arbeitslosenquote in %                        FRED (UNRATE, OECD LRHUTTTT…), Euroraum: EZB
Quellen sind dieselben, die das Cockpit schon nutzt. Fehlt eine Reihe, entfaellt sie (wird in "missing" genannt).

Aufruf aus makro_ml/:  python3 makro_daten.py [--cache]   -> output/makro.json
"""
from __future__ import annotations

import io
import json
import math
import re
import sys
import zipfile
from pathlib import Path

import pandas as pd

import data_sources as ds

OUT = Path(__file__).parent / "output"

# id, Anzeige, BIS-Land, OECD-Land
COUNTRIES = [
    ("USD", "USA", "US", "US"),
    ("EUR", "Euroraum", "XM", "EZ"),
    ("JPY", "Japan", "JP", "JP"),
    ("GBP", "Großbritannien", "GB", "GB"),
    ("CHF", "Schweiz", "CH", "CH"),
    ("CAD", "Kanada", "CA", "CA"),
    ("AUD", "Australien", "AU", "AU"),
    ("NZD", "Neuseeland", "NZ", "NZ"),
    ("DEU", "Deutschland", "DE", "DE"),
    ("CNY", "China", "CN", "CN"),
]

# Je Grafik: Titel, Einheit, einfache Erklaerung mit Beispiel, Quelle (kurz)
CHARTS = {
    "infl": dict(title="Inflation", unit="% ggü. Vorjahr",
                 explain="Inflation zeigt, wie stark die Preise eines typischen Warenkorbs (Lebensmittel, Miete, Energie, "
                         "Kleidung …) gegenüber dem Vorjahr gestiegen sind. Beispiel: 3 % heißt, was vor einem Jahr 100 € "
                         "kostete, kostet heute 103 €. Die meisten Notenbanken zielen auf rund 2 %. Für Währungen: Hohe "
                         "Inflation kostet Kaufkraft und führt oft zu Zinserhöhungen.",
                 source="BIS (lange Reihen, je nach Land ab 1914)"),
    "core": dict(title="Kerninflation", unit="% ggü. Vorjahr",
                 explain="Kerninflation ist die Inflation ohne die stark schwankenden Preise für Energie und Lebensmittel. "
                         "Sie zeigt den zugrunde liegenden Preistrend. Beispiel: Springt der Ölpreis, steigt die normale "
                         "Inflation vielleicht von 2 % auf 4 %, die Kerninflation bleibt aber bei 2,5 %. Notenbanken achten "
                         "besonders auf sie, weil sie zeigt, ob sich der Preisanstieg festsetzt.",
                 source="USA FRED (CPILFESL), Euroraum EZB (HICP ohne Energie, Lebensmittel, Alkohol, Tabak), übrige OECD. "
                        "Japan bei der OECD nur bis 2021, Kanada bis 04/2025, Schweiz bis 12/2025. China: Statistikamt NBS "
                        "(monatliche Pressemitteilung, ab 04/2022; Monate, für die das NBS nur einen Mehrmonatsdurchschnitt "
                        "nennt – meist März, Juni, September, Dezember sowie Januar/Februar –, bleiben leer)"),
    "rate": dict(title="Leitzins", unit="%",
                 explain="Der Leitzins ist der Zins, zu dem sich Banken bei der Notenbank Geld leihen oder dort anlegen. Er "
                         "bestimmt das allgemeine Zinsniveau für Kredite und Sparzinsen. Beispiel: Hebt die Fed von 2 % auf "
                         "5 % an, werden Kredite teurer, die Wirtschaft kühlt ab, und Dollar-Anlagen werden attraktiver – der "
                         "Dollar steigt dann oft. Negativ (z. B. Schweiz bis 2022: −0,75 %) heißt: Banken zahlen fürs Parken.",
                 source="BIS (Monatsende). Euroraum = EZB-Hauptrefinanzierungssatz, Deutschland = Bundesbank bis 1998. "
                        "Frühe Werte AUD/NZD sind Geldmarktzinsen mit starken Ausschlägen"),
    "real": dict(title="Realzins", unit="%",
                 explain="Realzins = Leitzins minus Inflation. Er zeigt, ob Geld nach Abzug der Preissteigerung wirklich "
                         "Zins bringt. Beispiel: Leitzins 4 %, Inflation 3 % ergibt +1 %. Leitzins 0 %, Inflation 5 % ergibt "
                         "−5 %: Erspartes verliert real an Wert. Höhere Realzinsen machen eine Währung für Anleger meist attraktiver.",
                 source="berechnet aus Leitzins und Inflation (gleicher Monat)"),
    "yld": dict(title="Renditen Staatsanleihen", unit="% · 2 / 5 / 10 / 30 Jahre",
                explain="Die Rendite ist der jährliche Zins, den man bekommt, wenn man eine Staatsanleihe heute kauft und bis "
                        "zum Ende hält. Die Laufzeit (2, 5, 10, 30 Jahre) sagt, wie lange der Staat das Geld leiht. Kurze "
                        "Laufzeiten folgen eng den Erwartungen zum Leitzins, lange spiegeln Wachstum, Inflation und Risiko über "
                        "viele Jahre. Beispiel: 4 % auf 10 Jahre heißt rund 40 € Zins pro Jahr für 1.000 €. Steigen die "
                        "Renditen, fallen die Kurse bereits ausgegebener Anleihen.",
                source="10 J: FRED (USA GS10, sonst OECD), Euroraum EZB-Langfristzins (Ø aller Euroländer). 2/5/30 J: USA FRED, "
                       "Euroraum EZB-Zinskurve AAA, Japan Finanzministerium, Großbritannien Bank of England, Schweiz SNB, "
                       "Kanada Bank of Canada (30 J = langfristig), Australien RBA (kein 30 J)"),
    "spread": dict(title="Zinsdifferenz zum USD", unit="Prozentpunkte (Pp) · Rendite Land minus USA",
                   explain="Die Zinsdifferenz ist die Rendite eines Landes minus die US-Rendite derselben Laufzeit. Beispiel: "
                           "Euroraum 2 J 2 %, USA 2 J 4 % ergibt −2 Pp – wer in Dollar anlegt, bekommt 2 Prozentpunkte mehr. "
                           "Wird die Differenz kleiner (z. B. von −2 auf −1 Pp), wird der Euro relativ attraktiver; das stützt "
                           "oft den Euro gegenüber dem Dollar. Die 2-J-Differenz reagiert am stärksten auf Notenbank-Erwartungen "
                           "und ist für Wechselkurse besonders wichtig – ein fester Zusammenhang ist es aber nicht.",
                   source="berechnet aus „Renditen“ (Euroraum 10 J = Ø aller Euroländer, 2/5/30 J = AAA-Kurve)"),
    "curve": dict(title="Zinskurve", unit="Prozentpunkte (Pp) · lange minus kurze Laufzeit",
                  explain="Die Zinskurve vergleicht lange und kurze Renditen desselben Landes. "
                          "Normal (deutlich über 0): Lange Laufzeiten bringen mehr Zins, der Markt erwartet Wachstum und eher "
                          "steigende Zinsen. Beispiel: 10 J 4 %, 2 J 3 % ergibt +1 Pp. "
                          "Flach (um 0): Übergang, oft spät im Zyklus, nachdem die Notenbank die Zinsen erhöht hat. "
                          "Invers (unter 0): Kurze Zinsen liegen über langen, der Markt erwartet sinkende Zinsen. Beispiel: "
                          "10 J 3,5 %, 2 J 4,5 % ergibt −1 Pp. In den USA ging das vielen Rezessionen voraus, ist aber kein "
                          "sicheres Signal und sagt nichts über den Zeitpunkt. 30 J − 10 J zeigt, wie viel mehr Anleger für "
                          "sehr lange Bindung verlangen (z. B. aus Sorge um Schulden oder Inflation).",
                  source="berechnet, je Land aus einer Quelle (Euroraum: AAA-Kurve der EZB)"),
    "bip": dict(title="Bruttoinlandsprodukt (Größe der Wirtschaft)", unit="Mrd. US-$ je Jahr",
                explain="Das Bruttoinlandsprodukt (BIP) ist der Wert aller Waren und Dienstleistungen, die ein Land in einem "
                        "Jahr herstellt – es zeigt, wie groß eine Volkswirtschaft ist. Damit man Länder vergleichen kann, ist "
                        "alles in US-Dollar umgerechnet, und zwar auf zwei Arten: „Zum Wechselkurs“ rechnet mit dem "
                        "durchschnittlichen Devisenkurs des Jahres. Wird der Dollar teurer, schrumpft das BIP der anderen "
                        "Länder in Dollar, auch wenn dort nicht weniger hergestellt wird – so ist Japans BIP in Dollar von "
                        "2021 bis 2024 gefallen, weil der Yen stark an Wert verlor. „Zur Kaufkraft (KKP)“ rechnet so, als "
                        "ob überall dieselben Preise gälten; Länder mit niedrigen Preisen wie China wirken dann größer (China "
                        "liegt so vor den USA). Beispiel: USA rund 30.800 Mrd. $ heißt rund 30,8 Billionen Dollar "
                        "Wirtschaftsleistung im Jahr 2025. „Index“ setzt jedes Land zu Beginn des gewählten Zeitraums auf "
                        "100 und zeigt, wie stark es seitdem in Dollar gewachsen ist. Das ist nicht preisbereinigt – das "
                        "echte Wachstum ohne Preissteigerungen zeigt die Grafik „Wirtschaftswachstum“ darunter.",
                source="Weltbank (World Development Indicators): BIP in jeweiligen US-Dollar (NY.GDP.MKTP.CD, ab 1960) und "
                       "in internationalen Dollar zur Kaufkraftparität (NY.GDP.MKTP.PP.CD, ab 1990), Jahreswerte; "
                       "Euroraum = heutige 20 Euroländer",
                suffix="", idx=True, mode="lvl",   # Einheit steht oben rechts; „ Mrd. $“ passt nicht an die Achse
                multi=dict(name="Umrechnung", opts=["fx", "ppp"], def_=["fx"],
                           labels={"fx": "zum Wechselkurs", "ppp": "zur Kaufkraft (KKP)"}, dash={"fx": "", "ppp": "7 3"})),
    "gdp": dict(title="Wirtschaftswachstum", unit="% ggü. Vorjahresquartal",
                explain="Das Wachstum zeigt, wie viel mehr Waren und Dienstleistungen ein Land herstellt als ein Jahr zuvor, "
                        "bereinigt um Preissteigerungen. Beispiel: +2 % heißt, die Wirtschaft ist um 2 % gewachsen; Werte unter "
                        "0 bedeuten Schrumpfen, wie 2009 und 2020. Wächst ein Land stärker als andere, stützt das meist seine Währung.",
                source="OECD (reales BIP, Quarterly National Accounts)"),
    "unr": dict(title="Arbeitslosenquote", unit="%",
                explain="Die Arbeitslosenquote ist der Anteil der Erwerbspersonen, die Arbeit suchen, aber keine haben. "
                        "Beispiel: 4 % heißt, 4 von 100 sind arbeitslos. Steigt sie schnell, ist das ein Warnzeichen für eine "
                        "Abschwächung; Notenbanken senken dann eher die Zinsen, was die Währung tendenziell schwächt.",
                source="FRED (USA UNRATE, sonst OECD), Euroraum EZB ab 2000; Schweiz und Neuseeland quartalsweise. "
                       "China: städtische Arbeitslosenquote (Umfrage) aus den monatlichen Pressemitteilungen des "
                       "Statistikamts NBS, ab 12/2021; der Januar fehlt (das NBS berichtet Januar und Februar gemeinsam und nennt "
                       "dabei nur den Februar)"),
    "svc": dict(title="Dienstleistungspreise (Inflation der Dienstleistungen)", unit="% ggü. Vorjahr",
                explain="Wie stark die Preise für Dienstleistungen gegenüber dem Vorjahr steigen – Miete, Versicherungen, "
                        "Friseur, Restaurants, Reparaturen, Reisen, Gesundheit. Dienstleistungen hängen vor allem an Löhnen "
                        "und reagieren langsam; Notenbanken sehen an ihnen, ob sich die Inflation festgesetzt hat. Beispiel: "
                        "Gesamtinflation 2 %, Dienstleistungen 4 % – Waren werden billiger, aber der Lohndruck ist noch da, "
                        "die Notenbank senkt die Zinsen eher zögerlich. Lässt der Preisanstieg bei Dienstleistungen nach, "
                        "gilt das als eines der wichtigsten Signale für Zinssenkungen.",
                source="USA FRED (CPI Services, CUSR0000SAS), Euroraum und Deutschland EZB (HICP Dienstleistungen), "
                       "Kanada Statistics Canada (CPI Services, Tabelle 18-10-0004), Großbritannien, Schweiz, Australien und "
                       "Neuseeland OECD (nationaler CPI, Dienstleistungen; Australien und Neuseeland bis zur Umstellung "
                       "vierteljährlich; Schweiz bei der OECD derzeit nur bis 12/2025), China Statistikamt NBS (monatliche CPI-Mitteilung, „服务价格“, ab 12/2021), Japan Statistikamt über "
                       "e-Stat (CPI nach Waren und Dienstleistungen, „サービス“, ggü. Vorjahresmonat)",
                suffix=" %"),
    "jobs": dict(title="Arbeitsmarkt: Beschäftigte und offene Stellen", unit="% ggü. Vorjahr",
                 explain="Beschäftigte: Wie viele Menschen mehr (oder weniger) als vor einem Jahr Arbeit haben. Offene "
                         "Stellen: wie viele Arbeitsplätze Firmen ausgeschrieben haben bzw. bei der Arbeitsagentur gemeldet "
                         "sind. Gibt es weniger offene Stellen, stellen Firmen vorsichtiger ein und die Löhne steigen meist "
                         "langsamer – ein Signal für sinkenden Preisdruck und damit für Zinssenkungen. Beispiel: offene "
                         "Stellen −15 % ggü. Vorjahr, Beschäftigte +0,5 %: Der Arbeitsmarkt kühlt ab, ist aber noch stabil.",
                 source="Beschäftigte: USA FRED (Lohnlisten außerhalb der Landwirtschaft, PAYEMS), Euroraum und "
                        "Deutschland Eurostat (Erwerbstätige, Volkswirtschaftliche Gesamtrechnung, quartalsweise), Kanada "
                        "Statistics Canada (Arbeitskräfteerhebung), übrige OECD (Erwerbstätige laut Arbeitskräfteerhebung, "
                        "saisonbereinigt; Schweiz, Großbritannien und Neuseeland quartalsweise). Offene Stellen: USA FRED (JOLTS, JTSJOL), Deutschland, Schweiz und Australien OECD "
                        "(bei der Arbeitsagentur gemeldete bzw. erhobene offene "
                        "Stellen; Schweiz: Vorjahresvergleich 07/2018–12/2020 leer, weil die Stellenmeldepflicht die "
                        "gemeldeten Stellen sprunghaft erhöhte), Großbritannien ONS (Vacancies, "
                        "AP2Y, gleitender 3-Monats-Durchschnitt), Kanada Statistics Canada (Tabelle 14-10-0371), Japan Arbeitsministerium über e-Stat (offene Stellen "
                        "bei der Arbeitsvermittlung, 有効求人数, einschl. Teilzeit, saisonbereinigt)",
                 suffix=" %",
                 multi=dict(name="Reihe", opts=["emp", "vac"], def_=["emp", "vac"],
                            labels={"emp": "Beschäftigte", "vac": "Offene Stellen"}, dash={"emp": "", "vac": "7 3"})),
    "neu": dict(title="Neue Arbeitsplätze je Monat", unit="Tsd. Beschäftigte mehr als im Vormonat",
                explain="Um wie viele tausend Menschen die Zahl der Beschäftigten gegenüber dem Vormonat gestiegen ist – "
                        "in den USA die bekannte Zahl aus dem monatlichen Arbeitsmarktbericht (Non-Farm Payrolls). Bei "
                        "Ländern mit Quartalswerten steht der Durchschnitt je Monat (Veränderung zum Vorquartal ÷ 3). "
                        "Beispiel: USA +50 heißt 50.000 neue Stellen im Monat; zuletzt waren rund 100.000 bis 150.000 nötig, "
                        "damit die Arbeitslosigkeit nicht steigt. Werden es deutlich weniger, kühlt der Arbeitsmarkt ab. "
                        "Länder sind wegen ihrer Größe nur untereinander im Trend vergleichbar, nicht in der Höhe.",
                source="USA FRED (PAYEMS), Kanada Statistics Canada (Arbeitskräfteerhebung, Tabelle 14-10-0287), "
                       "Euroraum und Deutschland Eurostat (Erwerbstätige, quartalsweise), übrige OECD (Arbeitskräfteerhebung, "
                       "saisonbereinigt)",
                suffix=""),
    "wage": dict(title="Lohnwachstum: Verdienste und Tariflöhne", unit="% ggü. Vorjahr",
                 explain="Wie stark die Löhne gegenüber dem Vorjahr steigen. Verdienste: tatsächlich gezahlte "
                         "Stundenlöhne bzw. Wochenverdienste. Tariflöhne: in Tarifverträgen vereinbarte Löhne – sie zeigen, "
                         "womit Firmen in den nächsten Monaten rechnen müssen. Steigen die Löhne deutlich schneller als "
                         "Inflation plus Produktivität (grob über 3–3,5 %), drücken sie vor allem die Dienstleistungspreise "
                         "nach oben; steigen sie langsamer, ist das ein Signal für Zinssenkungen. Beispiel: Löhne +4 %, "
                         "Inflation 2 % – die Kaufkraft wächst um rund 2 %.",
                 source="Verdienste: USA FRED (durchschnittlicher Stundenlohn, CES0500000003), Großbritannien ONS "
                        "(Average Weekly Earnings, Gesamtwirtschaft, 3-Monats-Durchschnitt, KAC3), Kanada Statistics Canada "
                        "(durchschnittlicher Stundenlohn, Tabelle 14-10-0063), Australien RBA/ABS (Lohnpreisindex, "
                        "quartalsweise), Euroraum, Deutschland, Japan und Neuseeland OECD (Stundenverdienste "
                        "Privatwirtschaft; Euroraum, Deutschland und Neuseeland quartalsweise). Tariflöhne: Euroraum EZB "
                        "(Indikator der Tarifverdienste, monatlich)",
                 suffix=" %",
                 multi=dict(name="Reihe", opts=["ear", "neg"], def_=["ear", "neg"],
                            labels={"ear": "Verdienste", "neg": "Tariflöhne"}, dash={"ear": "", "neg": "7 3"})),
    "ca": dict(title="Leistungsbilanz", unit="% des BIP",
               explain="Die Leistungsbilanz zeigt, ob ein Land mit dem Ausland mehr einnimmt (Exporte, Zinsen und Gewinne aus "
                       "dem Ausland) als es ausgibt. Beispiel: Schweiz rund +9 % – das Ausland muss für Schweizer Waren und "
                       "Leistungen Franken kaufen, das stützt den Franken. USA rund −3 % – die USA brauchen dauerhaft Geld aus "
                       "dem Ausland, das sie über den Verkauf von Anleihen und Aktien bekommen.",
               source="OECD (Zahlungsbilanz, saisonbereinigt), Euroraum ab 2013"),
    "cmd": dict(title="Rohstoffpreise", unit="Veränderung ggü. Vorjahr bzw. Index",
                explain="Rohstoffpreise bewegen vor allem die Währungen von Ländern, die viel davon exportieren. "
                        "Welche Währung woran hängt: CAD – Öl (Brent, WTI), Erdgas, Holz, Weizen. AUD – Eisenerz, Kohle, "
                        "Kupfer, Gold, Rindfleisch, Weizen. NZD – Agrarprodukte: Lamm, Rind, Wolle, Holz und der "
                        "Nahrungsmittel-Index (Milch, das wichtigste Exportgut, ist nicht frei verfügbar). CHF – Gold als "
                        "sicherer Hafen. Umgekehrt leiden Länder, die Rohstoffe einführen (Japan, Euroraum), unter steigenden "
                        "Preisen, vor allem bei Öl und Gas. "
                        "So nutzt du die Grafik: Wähle die Rohstoffe der Währung, die dich interessiert, und vergleiche den "
                        "Verlauf mit dem Kurs (z. B. Eisenerz mit AUD/USD im Reiter Statistik). Beispiel: Steigt Eisenerz "
                        "gegenüber dem Vorjahr um 30 %, nimmt Australien deutlich mehr ein, der AUD wird oft stärker. "
                        "Auch für andere Fragen nützlich: Öl und Gas wirken mit einigen Monaten Verzögerung auf die Inflation "
                        "(siehe Grafik Inflation), Kupfer gilt als Frühindikator für die Weltkonjunktur, Gold steigt oft bei "
                        "fallenden Realzinsen und in Krisen. "
                        "Darstellung: „Veränderung ggü. Vorjahr“ zeigt, wie stark sich ein Preis in 12 Monaten bewegt hat. "
                        "„Index“ setzt jeden Rohstoff zu Beginn des Zeitraums auf 100 – so lassen sich Rohstoffe mit "
                        "verschiedenen Einheiten (Dollar je Barrel, je Tonne, je Unze) direkt vergleichen. Kein fester "
                        "Zusammenhang: Wechselkurse hängen immer auch an Zinsen und Stimmung.",
                source="IWF-Rohstoffpreise über FRED (Monatsdurchschnitt, USD), Gold: Yahoo Finance (Future, Monatsdurchschnitt)"),
    "debt": dict(title="Staatsverschuldung", unit="% des BIP",
                 explain="Die Staatsverschuldung setzt die Schulden des Staates ins Verhältnis zur jährlichen Wirtschaftsleistung. "
                         "Beispiel: 100 % heißt, die Schulden sind so groß wie ein ganzes Jahres-BIP. Hohe Schulden sind tragbar, "
                         "solange Zinsen niedrig und Wachstum ausreichend sind (Japan über 190 %); steigen die Zinsen, können "
                         "sie Druck auf Anleihen und Währung bringen.",
                 source="BIS (Kredite an den Staat zum Nominalwert, quartalsweise); die bekannten Maastricht-Quoten liegen "
                        "teils höher. Euroraum und Deutschland ab 2000"),
    # --- Konjunktur je Land (vor dem Shiller-KGV) ---
    "retail": dict(title="Einzelhandelsumsätze (real)", unit="% ggü. Vorjahr, preisbereinigt",
                   explain="Wie viel mehr oder weniger die Geschäfte verkaufen als ein Jahr zuvor, ohne den Effekt höherer "
                           "Preise. Das ist der direkteste Blick auf den privaten Konsum, der in den meisten Ländern mehr als "
                           "die Hälfte der Wirtschaftsleistung ausmacht. Beispiel: +2 % heißt, die Menschen kaufen real 2 % mehr "
                           "als vor einem Jahr; Werte unter 0 deuten auf Kaufzurückhaltung. Steigende Umsätze stützen Wachstum "
                           "und oft die Währung, weil die Notenbank dann eher hohe Zinsen hält.",
                   source="OECD (Einzelhandel ohne Kfz, Volumen, saisonbereinigt), USA FRED (RRSFS, inkl. Gastronomie). "
                          "Australien: Die ABS hat die Einzelhandelsstatistik 2025 eingestellt, Werte nur bis dahin. "
                          "Neuseeland quartalsweise",
                   suffix=" %"),
    "sent": dict(title="Stimmung: Verbraucher und Unternehmen", unit="Index · 100 = langjähriger Durchschnitt",
                 explain="Zwei Umfragen in einer Grafik: Das Verbrauchervertrauen fragt Haushalte nach ihrer finanziellen Lage, "
                         "der Wirtschaft und ob sie größere Anschaffungen planen. Das Geschäftsklima fragt Unternehmen nach "
                         "Aufträgen, Produktion und Erwartungen – es ist das, was Einkaufsmanagerindizes (PMI), ifo oder ZEW "
                         "messen. Die OECD rechnet die nationalen Umfragen so um, dass 100 der langjährige Durchschnitt ist. "
                         "Beispiel: 98 heißt, die Stimmung ist schlechter als normal; über 100 besser. Stimmung läuft der "
                         "echten Wirtschaft oft einige Monate voraus. Die PMI von S&P Global und Sentix sind kostenpflichtig "
                         "und deshalb hier nicht als Zahl enthalten – ihre Termine stehen unten.",
                 source="OECD (Verbrauchervertrauen CCI und Geschäftsklima BCI, aus den nationalen Umfragen, "
                        "amplitudenbereinigt)",
                 suffix="", nozero=True, refs=[{"v": 100, "lab": "100 = langjähriger Durchschnitt"}],
                 multi=dict(name="Umfrage", opts=["cons", "bus"], def_=["cons", "bus"],
                            labels={"cons": "Verbraucher", "bus": "Unternehmen"}, dash={"cons": "", "bus": "7 3"})),
    "ind": dict(title="Industrie: Produktion und Auftragseingänge", unit="% ggü. Vorjahr",
                explain="Die Industrieproduktion zeigt, wie viel Fabriken, Bergbau und Energieversorger herstellen, "
                        "preisbereinigt. Auftragseingänge zeigen, wie viele neue Bestellungen hereinkommen – sie laufen der "
                        "Produktion voraus: Holen die Unternehmen weniger Aufträge herein, wird meist einige Monate später "
                        "weniger produziert. Beispiel: Aufträge −5 % ggü. Vorjahr, Produktion noch +1 % – die Produktion "
                        "dürfte nachgeben. Wichtig vor allem für Industrieländer wie Deutschland, Japan und China.",
                source="Produktion: OECD (Industrie ohne Bau, saisonbereinigt), USA FRED (INDPRO); Australien und "
                       "Neuseeland quartalsweise. Auftragseingänge: USA FRED (AMTMNO, alle Industriezweige, nominal), "
                       "Deutschland Bundesbank/Destatis (Industrie, preisbereinigt, kalender- und saisonbereinigt). "
                       "China: Wertschöpfung der Industrie ab Umsatzgrenze, real, aus den monatlichen Pressemitteilungen des "
                       "Statistikamts NBS ab 12/2021; Januar und Februar meldet das NBS zusammen, der Wert steht beim Februar",
                suffix=" %",
                multi=dict(name="Reihe", opts=["prod", "ord"], def_=["prod", "ord"],
                           labels={"prod": "Produktion", "ord": "Auftragseingänge"}, dash={"prod": "", "ord": "7 3"})),
    "trade": dict(title="Außenhandel: Exporte und Importe", unit="% ggü. Vorjahr, in Landeswährung",
                  explain="Wie stark sich der Wert der ausgeführten (Exporte) und eingeführten Waren (Importe) gegenüber dem "
                          "Vorjahr verändert. Steigende Exporte heißen: Das Ausland kauft mehr, das bringt Geld ins Land und "
                          "stützt oft die Währung. Steigende Importe zeigen eine kräftige Nachfrage im Inland – Unternehmen "
                          "holen mehr Vorprodukte herein, Verbraucher kaufen mehr ausländische Waren. Beispiel: Exporte +8 %, "
                          "Importe −3 %: Der Handelsüberschuss wächst. Es sind Werte, nicht Mengen – steigende Preise (z. B. "
                          "Öl) erhöhen sie auch ohne mehr Handel.",
                  source="OECD (Warenhandel, saisonbereinigt, in Landeswährung); Euroraum = Handel mit Ländern außerhalb "
                         "des Euroraums",
                  suffix=" %",
                  multi=dict(name="Richtung", opts=["x", "m"], def_=["x", "m"],
                             labels={"x": "Exporte", "m": "Importe"}, dash={"x": "", "m": "7 3"})),
    "credit": dict(title="Kredite an Haushalte und Unternehmen", unit="% ggü. Vorjahr",
                   explain="Wie stark die Schulden der privaten Haushalte (vor allem Hypotheken und Konsumkredite) und der "
                           "Unternehmen gegenüber dem Vorjahr wachsen. Wächst die Kreditvergabe kräftig, wird viel investiert "
                           "und konsumiert; schrumpft sie, bremsen Banken oder Kreditnehmer – oft eine Folge hoher Zinsen. "
                           "Beispiel: Haushalte +1 % heißt, es werden kaum neue Kredite aufgenommen. Sehr schnelles "
                           "Kreditwachstum (über 10 %) ging in der Vergangenheit oft Krisen voraus.",
                   source="BIS (Kredite aller Geldgeber an Haushalte bzw. nichtfinanzielle Unternehmen, um Brüche "
                          "bereinigt, quartalsweise). China Haushalte: Der Sprung Anfang 2007 (über +100 %) ist ein Bruch "
                          "zu Beginn der BIS-Reihe, kein echtes Kreditwachstum",
                   suffix=" %",
                   multi=dict(name="Kreditnehmer", opts=["hh", "nfc"], def_=["hh", "nfc"],
                              labels={"hh": "Haushalte", "nfc": "Unternehmen"}, dash={"hh": "", "nfc": "7 3"})),
    "lend": dict(title="Kreditnachfrage laut Bankumfrage", unit="Saldo in % der Banken · über 0 = mehr Nachfrage",
                 explain="Die Notenbanken fragen jedes Quartal die Banken, ob die Nachfrage nach Krediten gestiegen oder "
                         "gesunken ist. Der Saldo ist der Anteil „gestiegen“ minus „gesunken“. Beispiel: −20 heißt, 20 % "
                         "mehr Banken melden sinkende als steigende Nachfrage – Unternehmen investieren weniger, Haushalte "
                         "kaufen weniger auf Kredit. Die Umfrage zeigt Veränderungen früher als die Kreditstatistik.",
                 source="USA: Fed-Umfrage SLOOS über FRED (Unternehmen: große und mittlere Firmen, DRSDCILM; Haushalte: "
                        "Hypotheken GSE-fähig, SUBLPDHMDENQ); Euroraum: EZB-Bankumfrage BLS (Unternehmen gesamt; "
                        "Haushalte: Wohnungsbaukredite)",
                 suffix="",
                 multi=dict(name="Kreditnehmer", opts=["nfc", "hh"], def_=["nfc", "hh"],
                            labels={"nfc": "Unternehmen", "hh": "Haushalte (Wohnungsbau)"}, dash={"nfc": "", "hh": "7 3"})),
    "geld": dict(title="Geldmenge: M0, M1, M2, M3, M4", unit="% ggü. Vorjahr",
                 explain="Die Geldmenge zählt, wie viel Geld Haushalten und Unternehmen eines Landes zur Verfügung steht. Je "
                         "nachdem, was man mitzählt, gibt es mehrere Stufen; jede Stufe enthält die vorherige. "
                         "M0 (Geldbasis bzw. Bargeld): Geld, das die Notenbank selbst schafft. In den USA, Japan und Australien "
                         "ist das die Geldbasis (Bargeld plus Guthaben der Banken bei der Notenbank), in Großbritannien, der "
                         "Schweiz, Kanada, China und im Euroraum nur das Bargeld. "
                         "M1: Bargeld plus täglich fällige Guthaben, vor allem Girokonten – Geld, mit dem man sofort bezahlen "
                         "kann. "
                         "M2: M1 plus kurzfristige Spar- und Termineinlagen (Tagesgeld, Festgeld bis 2 Jahre, Sparkonten mit "
                         "kurzer Kündigungsfrist); in den USA auch Geldmarktfonds von Privatanlegern. "
                         "M3: M2 plus Anlagen, die fast so gut wie Bargeld sind: Geldmarktfonds, Geldmarktpapiere der Banken "
                         "und Pensionsgeschäfte (Repos). Die EZB beobachtet vor allem M3. "
                         "M4: gibt es nur in Großbritannien – alle Pfund-Einlagen von Haushalten und Firmen bei Banken und "
                         "Bausparkassen, dort die wichtigste Kennzahl. "
                         "Weiteste Abgrenzung: Kanada M2++ (zusätzlich Investmentfonds und Renten-Versicherungen), Australien "
                         "„Broad money“ (M3 plus Einlagen bei Finanzfirmen, die keine Banken sind), Japan „L“ (M3 plus "
                         "Investmentfonds, Anleihen, Staatspapiere und Geldmarktpapiere im Besitz von Haushalten und Firmen). "
                         "Beispiel: M2 +10 % heißt, es ist ein Zehntel mehr Geld im Umlauf als vor einem Jahr. Wächst die "
                         "Geldmenge viel schneller als die Wirtschaft – wie in den USA 2020/21 mit bis zu 27 % –, kann das "
                         "später die Inflation antreiben; schrumpft sie wie in den USA 2023, bremst das Kredite und "
                         "Konjunktur. Der Zusammenhang ist locker und zeigt sich oft erst nach ein bis zwei Jahren. Was in "
                         "M1 bis M3 gezählt wird, unterscheidet sich von Land zu Land; vergleiche deshalb am besten die "
                         "Veränderung, nicht die Höhe.",
                 source="USA: US-Notenbank, Statistik H.6 (Geldbasis, M1, M2 saisonbereinigt; M3 bis 02/2006, danach "
                        "eingestellt); M1 05/2020 bis 04/2021 leer, weil die Fed Sparkonten ab Mai 2020 zu M1 zählt (Sprung "
                        "um das Dreifache, kein echtes Wachstum). Euroraum: EZB (amtliche Jahreswachstumsraten von "
                        "Bargeldumlauf, M1, M2, M3). Deutschland: Bundesbank, deutscher Beitrag zu M2 und M3 des Euroraums "
                        "(Index, M3 bereinigt um Repos mit zentralen Gegenparteien; für M1 gibt es keinen deutschen "
                        "Beitrag). Großbritannien: Bank of England (Bargeldumlauf, M1, M2 und M3 nach Euro-Abgrenzung, "
                        "M4; M3 und M4 amtliche Wachstumsraten; M1 und M2 aus den monatlichen Veränderungen berechnet, "
                        "so rechnet auch die BoE, damit Neuabgrenzungen kein Scheinwachstum erzeugen; M2 ab 1987, der "
                        "erste Wert 12/1986 ist unvollständig). Schweiz: SNB (Bargeldumlauf, M1, M2, M3, amtliche "
                        "Veränderung ggü. Vorjahr). Kanada: Bank of Canada (Bargeld außerhalb der Banken, M1 = M1+, M2, "
                        "M3, weiteste = M2++, saisonbereinigt). Australien: RBA (Geldbasis aus Tabelle D3; M3 und Broad "
                        "money amtliche, um Brüche bereinigte Wachstumsraten aus Tabelle D1), M1 von der OECD; M1 04/2002 bis "
                        "04/2003 leer, weil die RBA M1 im April 2002 neu abgegrenzt hat (Sprung um rund 20 %, kein echtes "
                        "Wachstum). Japan: Bank of Japan (amtliche Veränderung ggü. Vorjahr der Monatsdurchschnitte von "
                        "Geldbasis, M1, M2, M3 und L; bis 03/2004 Raten der früheren Geldmengenstatistik, M2 = M2+CDs). "
                        "China: People's Bank of China, Jahrestabellen „Money Supply“ (Monatsendstände; M0 ab 2009, M1 "
                        "ab 2012, Veränderung ggü. Vorjahr aus den Ständen gerechnet, 2012 bis 2024 gleich den gemeldeten "
                        "Raten; seit 2025 zählt China auch Girokonten von Privatpersonen zu M1 – 2024 deshalb die amtlichen "
                        "vergleichbaren Raten aus der Fußnote der PBoC, ab 2025 neue Stände gegen die vergleichbaren "
                        "Vorjahresstände; M0 schwankt im Januar und Februar stark, weil das Neujahrsfest mit hohem Bargeldbedarf "
                        "mal in den Januar, mal in den Februar fällt); M2 von der OECD (Index ohne Brüche, die PBoC hat M2 im Oktober 2011 neu "
                        "abgegrenzt). Neuseeland: OECD (M1 und M3, Index ohne Brüche). Ist die BoJ bzw. PBoC nicht "
                        "erreichbar, gilt für Japan M1/M3 und China M1 die OECD (China M1 dann 01/2024 bis 01/2025 leer, "
                        "weil die OECD-Reihe durch die neue Abgrenzung um rund 60 % springt)",
                 suffix=" %",
                 multi=dict(name="Geldmenge", opts=["M0", "M1", "M2", "M3", "M4", "B"], def_=["M2", "M3"],
                            labels={"M0": "M0 (Geldbasis/Bargeld)", "M1": "M1", "M2": "M2", "M3": "M3", "M4": "M4",
                                    "B": "Weiteste (M2++, Broad money, L)"},
                            dash={"M0": "1 3", "M1": "7 3", "M2": "", "M3": "12 3 2 3", "M4": "4 2", "B": "2 2 8 2"})),
    "cape": dict(title="Shiller-KGV des S&P 500 (CAPE)", unit="Kurs ÷ 10-Jahres-Gewinn",
                 explain="Das Shiller-KGV (CAPE) misst, wie teuer der US-Aktienmarkt im Verhältnis zu seinen Gewinnen ist. "
                         "Statt nur des letzten Jahresgewinns nimmt es den Durchschnitt der Gewinne der letzten 10 Jahre, jeweils "
                         "um die Inflation bereinigt – so verzerren Rekord- oder Krisenjahre das Bild nicht. Berechnung: "
                         "S&P-500-Kurs ÷ Durchschnitt der inflationsbereinigten Gewinne je Aktie der letzten 10 Jahre. Beispiel: "
                         "30 heißt, der Markt kostet das 30-Fache des durchschnittlichen Jahresgewinns. Die gestrichelten Linien "
                         "zeigen den langjährigen Durchschnitt und die historischen Höchststände (1929 vor dem großen Crash, "
                         "Dezember 1999 in der Dotcom-Blase). Hohe Werte hießen in der Vergangenheit oft niedrigere Renditen in den "
                         "folgenden 10 Jahren – als Zeitpunkt für einen Absturz taugt das Maß aber nicht.",
                 source="Robert J. Shiller, Yale (shillerdata.com, Datei ie_data.xls), monatlich ab 1881; aktueller Monat mit "
                        "Kurs vom Stichtag der Datei"),
    "buffett": dict(title="Buffett-Indikator (Börsenwert ÷ BIP)", unit="% des BIP",
                    explain="Der Buffett-Indikator vergleicht den Wert aller US-Aktien mit der Wirtschaftsleistung. Warren "
                            "Buffett nannte ihn 2001 „wahrscheinlich das beste Einzelmaß für die Bewertung“. Berechnung: "
                            "Börsenwert der US-Unternehmen ÷ Bruttoinlandsprodukt (Jahresrate) × 100. Beispiel: 200 % heißt, "
                            "die Aktien sind zusammen doppelt so viel wert, wie die USA in einem Jahr erwirtschaften. Die "
                            "gestrichelten Linien zeigen für die USA den Durchschnitt seit 1947, das Hoch der Dotcom-Blase "
                            "und den Rekord. Die anderen Länder gibt es nur als Jahreswert (Jahresende); zwischen Ländern "
                            "ist der Vergleich nur grob, weil dort oft wenige große Konzerne mit viel Auslandsgeschäft "
                            "(Schweiz) oder viele nicht börsennotierte Firmen (Deutschland) das Bild prägen. "
                            "Anders als das Shiller-KGV hängt er nicht an den Gewinnen, sondern an der ganzen Wirtschaft; "
                            "große Auslandsgewinne der US-Konzerne heben ihn heute strukturell an. Wie beim Shiller-KGV gilt: "
                            "Hohe Werte gingen oft schwächeren Renditen der Folgejahre voraus, einen Zeitpunkt für einen "
                            "Absturz nennt er nicht.",
                    source="USA: Fed-Finanzierungsrechnung Z.1 über FRED, Marktwert der Aktien nichtfinanzieller "
                           "US-Unternehmen (NCBEILQ027S, Quartalsende) ÷ BIP in jeweiligen Preisen, Jahresrate (BEA, GDP), "
                           "vierteljährlich ab 1947 (Banken und Versicherungen nicht im Zähler); andere Länder: Weltbank, "
                           "Börsenwert der inländischen börsennotierten Unternehmen in % des BIP (CM.MKT.LCAP.GD.ZS, Daten "
                           "der World Federation of Exchanges), jährlich; fehlende Jahre bleiben leer"),
}

# Laender-Ratings (langfristige Fremdwaehrungs-Ratings). Keine freie Datenquelle -> recherchiert, NICHT automatisch
# aktualisiert. Quellen: Agenturmeldungen laut Wirtschaftspresse (Reuters, Morningstar/Dow Jones, Il Sole 24 Ore, RNZ u. a.).
RATINGS_ASOF = "07.12.2026"
RATINGS = [
    dict(land="USA", sp="AA+", sp_out="stabil", moody="Aa1", moody_out="stabil", note="S&P bestätigt 06/2026, Moody's 11/2026"),
    dict(land="Deutschland", sp="AAA", sp_out="stabil", moody="Aaa", moody_out="stabil", note="Euroraum hat kein eigenes Rating"),
    dict(land="Frankreich", sp="A+", sp_out="negativ", moody="Aa3", moody_out="negativ", note="S&P Ausblick negativ seit 27.11.2026"),
    dict(land="Italien", sp="BBB+", sp_out="positiv", moody="Baa2", moody_out="stabil", note="S&P 01/2026"),
    dict(land="Japan", sp="A+", sp_out="stabil", moody="A1", moody_out="stabil", note="Moody's bestätigt 10/2025"),
    dict(land="Großbritannien", sp="AA", sp_out="stabil", moody="Aa3", moody_out="stabil", note=""),
    dict(land="Schweiz", sp="AAA", sp_out="stabil", moody="Aaa", moody_out="stabil", note=""),
    dict(land="Kanada", sp="AAA", sp_out="stabil", moody="Aaa", moody_out="stabil", note=""),
    dict(land="Australien", sp="AAA", sp_out="stabil", moody="Aaa", moody_out="stabil", note=""),
    dict(land="Neuseeland", sp="AA+", sp_out="stabil", moody="Aaa", moody_out="negativ", note="Moody's Ausblick negativ seit 04/2026"),
]
# Laufender Stand der Ratings (Daten, kein Code): output/ratings.json mit {"asof": "TT.MM.JJJJ", "rows": [...]} im
# Format von RATINGS. Die taegliche Automatik traegt dort montags gefundene Rating-Aenderungen ein und veroeffentlicht
# die Datei mit; fehlt sie oder ist sie unlesbar, gilt die Liste oben.
RATINGS_FILE = OUT / "ratings.json"
RATING_KEYS = ("land", "sp", "sp_out", "moody", "moody_out", "note")


def load_ratings(path: Path = RATINGS_FILE) -> tuple[str, list[dict]]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        rows = d["rows"]
        if isinstance(d["asof"], str) and rows and all(set(r) == set(RATING_KEYS) for r in rows):
            return d["asof"], rows
        print(f"  ! {path.name} hat ein falsches Format – eingebaute Ratings verwendet", file=sys.stderr)
    except FileNotFoundError:
        pass
    except (ValueError, KeyError, TypeError) as e:
        print(f"  ! {path.name} unlesbar ({e}) – eingebaute Ratings verwendet", file=sys.stderr)
    return RATINGS_ASOF, RATINGS


# Reihenfolge der Grafiken im Cockpit
ORDER = ["infl", "core", "svc", "rate", "real", "yld", "spread", "curve", "bip", "gdp", "unr", "jobs", "neu", "wage",
         "ca", "debt", "cmd",
         "retail", "sent", "ind", "trade", "credit", "lend", "geld", "cape", "buffett"]
# Rohstoffe: id, Name, FRED-ID (IWF), wichtig fuer, Farbe, standardmaessig an
COMMODITIES = [
    ("OIL_BRENT", "Öl Brent", "POILBREUSDM", "CAD", "#d95926", True),
    ("OIL_WTI", "Öl WTI", "POILWTIUSDM", "CAD", "#b8461b", False),
    ("GAS_US", "Erdgas USA", "PNGASUSUSDM", "CAD", "#e8a33d", False),
    ("GAS_EU", "Erdgas Europa", "PNGASEUUSDM", "EUR (Import)", "#c98500", False),
    ("COAL_AU", "Kohle Australien", "PCOALAUUSDM", "AUD", "#8a8f98", False),
    ("IRON", "Eisenerz", "PIORECRUSDM", "AUD", "#e66767", True),
    ("COPPER", "Kupfer", "PCOPPUSDM", "AUD", "#b5651d", True),
    ("ALU", "Aluminium", "PALUMUSDM", "AUD, CAD", "#9fb3c8", False),
    ("GOLD", "Gold", None, "AUD, CHF", "#e5c100", True),
    ("WHEAT", "Weizen", "PWHEAMTUSDM", "AUD, CAD", "#d4b483", False),
    ("SOY", "Sojabohnen", "PSOYBUSDM", "USD", "#7a9e3e", False),
    ("CORN", "Mais", "PMAIZMTUSDM", "USD", "#c4c94a", False),
    ("BEEF", "Rindfleisch", "PBEEFUSDM", "AUD, NZD", "#a83a4a", False),
    ("LAMB", "Lammfleisch", "PLAMBUSDM", "NZD", "#9085e9", False),
    ("WOOL", "Wolle", "PWOOLFUSDM", "NZD, AUD", "#c7b8ea", False),
    ("LOGS", "Holz", "PLOGSKUSDM", "NZD, CAD", "#5f8a5f", False),
    ("FOOD", "Nahrungsmittel-Index", "PFOODINDEXM", "NZD", "#199e70", True),
    ("ALL", "Rohstoff-Gesamtindex", "PALLFNFINDEXM", "alle", "#3987e5", False),
]
# Preiseinheit je Rohstoff (IWF-Rohstoffpreise ueber FRED, Gold Yahoo GC=F) - fuer die Anzeige im Fadenkreuz
COMMODITY_UNITS = {
    "OIL_BRENT": "$/Barrel", "OIL_WTI": "$/Barrel", "GAS_US": "$/MMBtu", "GAS_EU": "$/MMBtu", "COAL_AU": "$/Tonne",
    "IRON": "$/Tonne", "COPPER": "$/Tonne", "ALU": "$/Tonne", "GOLD": "$/Feinunze", "WHEAT": "$/Tonne", "SOY": "$/Tonne",
    "CORN": "$/Tonne", "BEEF": "US-Cent/Pfund", "LAMB": "US-Cent/Pfund", "WOOL": "US-Cent/kg", "LOGS": "$/Kubikmeter",
    "FOOD": "Indexpunkte (2016 = 100)", "ALL": "Indexpunkte (2016 = 100)",
}
OECD_CC = {"USD": "USA", "EUR": "EA", "JPY": "JPN", "GBP": "GBR", "CHF": "CHE", "CAD": "CAN", "AUD": "AUS", "NZD": "NZL", "DEU": "DEU",
           "CNY": "CHN"}
BIS_TC = {"USD": "US", "EUR": "XM", "JPY": "JP", "GBP": "GB", "CHF": "CH", "CAD": "CA", "AUD": "AU", "NZD": "NZ", "DEU": "DE",
          "CNY": "CN"}


def monthly_end(s: pd.Series) -> pd.Series:
    """Ein Wert je Monat (letzter), Index = Monatsanfang."""
    s = s.dropna().sort_index()
    return s.groupby(s.index.to_period("M")).last().to_timestamp()


TENORS = (2, 5, 10, 30)


def monthly_mean(s: pd.Series) -> pd.Series:
    s = pd.to_numeric(s, errors="coerce").dropna().sort_index()
    return s.groupby(s.index.to_period("M")).mean().to_timestamp()


def _csv(name: str, url: str, refresh: bool) -> bytes:
    """Wie data_sources._cached, aber mit Browser-Kennung (die Bank of England lehnt die Python-Kennung ab)."""
    import time
    import urllib.request
    path = ds.CACHE / name
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < 20 * 3600:
        return path.read_bytes()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"})
        raw = urllib.request.urlopen(req, timeout=120).read()
        if len(raw) < 50 or raw[:200].lstrip()[:1] in (b"<", b"{"):
            raise ValueError(f"Unerwartete Antwort von {url[:60]}")
        path.with_suffix(".tmp").write_bytes(raw)
        path.with_suffix(".tmp").replace(path)
        return raw
    except Exception as e:
        ersatz = ds.bis_ersatz(path, url)      # BIS: Gesamtdatei auf data.bis.org, wenn die Schnittstelle ausfaellt
        if ersatz is not None:
            return ersatz
        if path.exists():  # offline -> letzter Stand
            ds.note_fallback(path, e)
            return path.read_bytes()
        raise


def _period_index(p: pd.Series) -> pd.DatetimeIndex:
    """'2026-Q2' -> Quartalsanfang, '2026-05' -> Monatsanfang, '2025' -> Januar."""
    def one(x):
        x = str(x)
        if "-Q" in x:
            y, q = x.split("-Q")
            return pd.Timestamp(int(y), 3 * int(q) - 2, 1)
        return pd.Timestamp(x + ("-01" if len(x) == 7 else "-01-01"))
    return pd.DatetimeIndex([one(x) for x in p])


def oecd(flow: str, key: str, name: str, refresh: bool) -> dict[str, pd.Series]:
    """OECD-SDMX (CSV): je Land (REF_AREA) eine Reihe. Gibt es Monats- und Quartalswerte, gelten die Monatswerte,
    davor (wenn die Monatsreihe spaeter beginnt) die Quartalswerte."""
    raw = _csv(name, f"https://sdmx.oecd.org/public/rest/data/{flow}/{key}?format=csvfile", refresh).decode("utf-8-sig")
    d = pd.read_csv(io.StringIO(raw))
    out = {}
    def ser(h):
        x = pd.Series(pd.to_numeric(h["OBS_VALUE"], errors="coerce").values, index=_period_index(h["TIME_PERIOD"]))
        return x[~x.index.duplicated(keep="last")].dropna().sort_index()
    for area, g in d.groupby("REF_AREA"):
        if "FREQ" not in g:
            out[area] = ser(g)
            continue
        m, q = (ser(g[g["FREQ"] == f]) if (g["FREQ"] == f).any() else None for f in ("M", "Q"))
        if m is not None and len(m) and q is not None and len(q):
            out[area] = pd.concat([q[q.index < m.index[0]], m])
        elif m is not None and len(m):
            out[area] = m
        elif q is not None and len(q):
            out[area] = q
    return out


def bis_debt(cc: str, refresh: bool) -> pd.Series:
    raw = _csv(f"bis_tc_gov_{cc}.csv", f"https://stats.bis.org/api/v2/data/dataflow/BIS/WS_TC/2.0/Q.{cc}.G.A.N.770.A?format=csv",
               refresh).decode("utf-8-sig")
    d = pd.read_csv(io.StringIO(raw))
    return pd.Series(pd.to_numeric(d["OBS_VALUE"], errors="coerce").values, index=_period_index(d["TIME_PERIOD"])).dropna().sort_index()


def yields_jp(refresh: bool) -> dict[int, pd.Series]:
    """Finanzministerium Japan: Tageswerte je Laufzeit (Historie + laufender Monat)."""
    base = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/"
    parts = []
    for name, url in (("mof_jgb_all.csv", base + "historical/jgbcme_all.csv"), ("mof_jgb_cur.csv", base + "jgbcme.csv")):
        txt = _csv(name, url, refresh).decode("utf-8-sig", "ignore")  # Fusszeile enthaelt japanische Zeichen
        d = pd.read_csv(io.StringIO(txt), skiprows=1, na_values=["-"])
        d = d[pd.to_datetime(d["Date"], format="%Y/%m/%d", errors="coerce").notna()]
        d.index = pd.to_datetime(d["Date"], format="%Y/%m/%d")
        parts.append(d)
    d = pd.concat(parts)
    d = d[~d.index.duplicated(keep="last")]
    return {t: monthly_mean(d[f"{t}Y"]) for t in TENORS}


def yields_ch(refresh: bool) -> dict[int, pd.Series]:
    """SNB: Kassazinssaetze Bundesobligationen (Monatswerte). Die SNB fuehrt sie seit 08/2025 im Wuerfel 'rendeiduebm'
    (Kategorie CHF = Eidgenossen) weiter; der fruehere Wuerfel 'rendoblim' endet 07/2025 und ist bis dahin identisch."""
    d = pd.read_csv(io.BytesIO(_csv("snb_rendeiduebm.csv", "https://data.snb.ch/api/cube/rendeiduebm/data/csv/en", refresh)),
                    sep=";", skiprows=3)
    d = d[d["D0"] == "CHF"]
    d["Date"] = pd.to_datetime(d["Date"], format="%Y-%m")
    out = {}
    for t in TENORS:
        x = d[d["D1"] == f"{t}J"].set_index("Date")["Value"]
        out[t] = pd.to_numeric(x, errors="coerce").dropna()
    return out


def yields_ca(refresh: bool) -> dict[int, pd.Series]:
    """Bank of Canada (Valet): Benchmark-Renditen, taeglich."""
    ids = {2: "BD.CDN.2YR.DQ.YLD", 5: "BD.CDN.5YR.DQ.YLD", 10: "BD.CDN.10YR.DQ.YLD", 30: "BD.CDN.LONG.DQ.YLD"}
    raw = _csv("boc_benchmark.csv", "https://www.bankofcanada.ca/valet/observations/" + ",".join(ids.values())
               + "/csv?start_date=1950-01-01", refresh).decode("utf-8-sig")
    body = raw[raw.index('"OBSERVATIONS"') + len('"OBSERVATIONS"'):].strip()
    d = pd.read_csv(io.StringIO(body))
    d.index = pd.to_datetime(d["date"])
    return {t: monthly_mean(d[sid]) for t, sid in ids.items() if sid in d}


def yields_au(refresh: bool) -> dict[int, pd.Series]:
    """RBA Tabelle F2.1 (Monatswerte), Spalten 2/3/5/10 Jahre."""
    raw = _csv("rba_f21.csv", "https://www.rba.gov.au/statistics/tables/csv/f2.1-data.csv", refresh).decode("utf-8-sig", "ignore")
    lines = raw.splitlines()
    titles = lines[1].split(",")
    start = next(i for i, ln in enumerate(lines) if ln.startswith("Series ID")) + 1
    d = pd.read_csv(io.StringIO("\n".join(lines[start:])), header=None, names=range(len(titles)))
    d.index = pd.to_datetime(d[0], format="%d-%b-%Y", errors="coerce")
    d = d[d.index.notna()]
    out = {}
    for t in (2, 5, 10):
        col = next(i for i, ti in enumerate(titles) if ti.strip() == f"Australian Government {t} year bond")
        out[t] = monthly_mean(d[col])
    return out


def yields_gb(refresh: bool) -> dict[int, pd.Series]:
    """Bank of England: nominale Kassazinskurve (Monatsende), Blatt '4. spot curve'."""
    z = zipfile.ZipFile(io.BytesIO(_csv(
        "boe_glc_nominal_month.zip",
        "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/glcnominalmonthedata.zip", refresh)))
    parts = []
    for n in sorted(z.namelist()):
        x = pd.read_excel(io.BytesIO(z.read(n)), sheet_name="4. spot curve", header=None)
        yrs = x.iloc[3, 1:].tolist()
        body = x.iloc[4:].copy()
        body.index = pd.to_datetime(body[0], errors="coerce")
        body = body[body.index.notna()].iloc[:, 1:]
        body.columns = yrs
        parts.append(body)
    d = pd.concat(parts)
    d = d[~d.index.duplicated(keep="last")].sort_index()
    return {t: monthly_end(pd.to_numeric(d[float(t)], errors="coerce")) for t in TENORS if float(t) in d.columns}


def yields_cn(refresh: bool) -> dict[int, pd.Series]:
    """ChinaBond (Kurve des Finanzministeriums, taeglich ab 2010) -> Monatsdurchschnitt; gleiche Quelle wie anleihen.py.
    Nutzt deren Zwischenspeicher (20 Std.), damit die Seite nicht zweimal am Tag abgefragt wird."""
    import anleihen
    got, _ = anleihen.kurve_cn(False)
    return {t: monthly_mean(got[float(t)]) for t in TENORS if float(t) in got}


def yoy(s: pd.Series) -> pd.Series:
    """Veraenderung ggue. Vorjahr in % (Wert gegen genau denselben Monat/dasselbe Quartal ein Jahr frueher; geht auch,
    wenn eine Reihe erst quartalsweise und spaeter monatlich vorliegt)."""
    s = s.dropna().sort_index()
    prev = s.copy()
    prev.index = prev.index + pd.DateOffset(years=1)
    return (s / prev.reindex(s.index) - 1).mul(100).dropna()


# Offensichtliche Fehlwerte der Quelle, die entfernt (nicht ersetzt) werden: (Grafik, Reihe) -> Liste der Zeitpunkte
FIXES: dict = {}


def drop_glitches(s: pd.Series | None, tag: tuple, jump: float = 1.4, back: float = 0.15) -> pd.Series | None:
    """Entfernt Laeufe von 1–2 Werten, die gegenueber dem Wert davor UND danach um mehr als 40 % abweichen, wenn die
    Werte davor und danach selbst nah beieinander liegen (unter 15 %). Das trifft nur Tippfehler der Quelle wie
    Neuseeland 1995 (Index 100 statt rund 56), nie echte Einbrueche (die erholen sich nicht innerhalb von zwei
    Werten auf den alten Stand). Entfernte Zeitpunkte werden in FIXES vermerkt und auf der Seite genannt."""
    if s is None:
        return None
    s = s.dropna().sort_index()
    v, drop = s.values, []
    for i in range(1, len(v) - 1):
        for n in (1, 2):
            j = i + n
            if j >= len(v) or any(i <= d < j for d in drop):
                continue
            a, b = v[i - 1], v[j]
            seg = v[i:j]
            if a > 0 and b > 0 and abs(b / a - 1) < back and all(x / a > jump or x / a < 1 / jump for x in seg) \
                    and all(x / b > jump or x / b < 1 / jump for x in seg):
                drop += list(range(i, j))
                break
    if drop:
        FIXES[tag] = [s.index[k] for k in drop]
        s = s.drop(s.index[drop])
    return s


# Laender ohne frei abrufbare Reihe: Grund wird auf der Seite genannt (keine Schaetzung, kein Ersatzwert)
GAPS = {
    ("retail", "CNY"): "Das chinesische Statistikamt (NBS) meldet die Einzelhandelsumsätze nur nominal, also nicht "
                       "preisbereinigt. Diese Grafik zeigt preisbereinigte Werte, deshalb ist China hier nicht "
                       "eingetragen (nicht vergleichbar); die Termine stehen dabei",
    ("ind", "ord"): "Auftragseingänge gibt es frei abrufbar nur für die USA (FRED) und Deutschland (Bundesbank); für den "
                    "Euroraum gibt es seit 2012 keine amtliche Reihe mehr",
    ("buffett", "EUR"): "Die Weltbank führt den Börsenwert des Euroraums nur bis 2018; Deutschland steht einzeln da",
    ("lend", "andere"): "Bankumfragen zur Kreditnachfrage frei abrufbar nur für USA (Fed) und Euroraum (EZB)",
    ("jobs", "vac"): "Offene Stellen: Euroraum – Eurostat veröffentlicht für den Euroraum nur die Quote offener "
                     "Stellen, keine Zahl (und nach Ende 2025 vorerst keine neuen Werte); Neuseeland – keine amtliche "
                     "Zählung offener Stellen; China – keine Monatsreihe",
    ("jobs", "CNY"): "Das Statistikamt NBS veröffentlicht keine monatliche oder vierteljährliche Beschäftigtenzahl, nur "
                     "die jährliche Zahl neu geschaffener Stellen in Städten",
    ("neu", "CNY"): "Keine monatliche oder vierteljährliche Beschäftigtenzahl des Statistikamts NBS",
    ("wage", "CHF"): "Der Schweizer Lohnindex des BFS erscheint nur jährlich; die OECD führt keine Monats- oder "
                     "Quartalswerte",
    ("wage", "CNY"): "Das Statistikamt NBS veröffentlicht Durchschnittslöhne nur jährlich",
    ("wage", "neg"): "Tariflöhne: frei abrufbar nur für den Euroraum (EZB). Die Bundesbank-Datenbank liefert die "
                     "deutschen Tarifverdienste nicht aus (Werte gesperrt), Destatis sperrt automatische Abrufe",
}


_NBS: dict = {}


def nbs_cn(refresh: bool) -> dict:
    """China-Monatswerte aus den NBS-Pressemitteilungen (nbs_monat.py), einmal je Lauf geladen."""
    if "s" not in _NBS:
        import nbs_monat
        _NBS["s"] = nbs_monat.series(nbs_monat.update() if refresh else nbs_monat.load())
    return _NBS["s"]


def bbk(flow: str, key: str, refresh: bool) -> pd.Series:
    """Bundesbank-Zeitreihendatenbank (SDMX, CSV mit Semikolon), Monatswerte."""
    import urllib.request
    url = f"https://api.statistiken.bundesbank.de/rest/data/{flow}/{key}"
    path = ds.CACHE / f"bbk_{flow}_{key}.csv"
    import time
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < 20 * 3600:
        raw = path.read_bytes()
    else:
        try:
            req = urllib.request.Request(url, headers={"Accept": "application/vnd.sdmx.data+csv;version=1.0.0",
                                                       "User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"})
            raw = urllib.request.urlopen(req, timeout=120).read()
            if b"OBS_VALUE" not in raw[:2000]:
                raise ValueError("Bundesbank: unerwartete Antwort")
            path.write_bytes(raw)
        except Exception as e:
            if not path.exists():
                raise
            ds.note_fallback(path, e)
            raw = path.read_bytes()
    d = pd.read_csv(io.BytesIO(raw), sep=";", encoding="utf-8-sig")
    return pd.Series(pd.to_numeric(d["OBS_VALUE"], errors="coerce").values,
                     index=pd.to_datetime(d["TIME_PERIOD"], format="%Y-%m")).dropna().sort_index()


def load_konjunktur(put, missing: list, refresh: bool) -> None:
    """Grafiken Einzelhandel, Stimmung, Industrie, Aussenhandel, Kredite, Kreditnachfrage (vor dem Shiller-KGV)."""
    allc = "+".join(dict.fromkeys(OECD_CC.values()))           # USA+EA+JPN+...+CHN
    oe = lambda cid: OECD_CC[cid]                                  # noqa: E731
    def get(name, fn):
        try:
            return fn()
        except Exception as e:
            missing.append(f"{name} ({type(e).__name__})")
            return {}
    # Einzelhandel real: OECD (Volumen, saisonbereinigt), USA FRED (aktueller)
    ret = get("retail:OECD", lambda: oecd("OECD.SDD.STES,DSD_STES@DF_INDSERV",
                                          f"{allc.replace('+EA+', '+EA20+')}..TOVM.IX.G47.Y.....", "oecd_retail.csv", refresh))
    stim = get("sent:OECD", lambda: {m: oecd("OECD.SDD.STES,DSD_STES@DF_CLI", f"{allc.replace('+EA+', '+EA20+')}.M.{m}......",
                                              f"oecd_{m.lower()}.csv", refresh) for m in ("CCICP", "BCICP")})
    prod = get("ind:OECD", lambda: oecd("OECD.SDD.STES,DSD_STES@DF_INDSERV",
                                        f"{allc.replace('+EA+', '+EA20+')}..PRVM.IX.BTE.Y.....", "oecd_prod.csv", refresh))
    trd = get("trade:OECD", lambda: {f: oecd("OECD.SDD.TPS,DSD_IMTS@DF_IMTS", f"{allc}.W.{f}.C.M.XDC.Y.N",
                                             f"oecd_trade_{f}.csv", refresh) for f in ("X", "M")})
    def bis_credit():
        raw = _csv("bis_tc_private.csv", "https://stats.bis.org/api/v2/data/dataflow/BIS/WS_TC/2.0/Q."
                   + "+".join(BIS_TC.values()) + ".H+N.A.M.XDC.A?format=csv", refresh).decode("utf-8-sig")
        d = pd.read_csv(io.StringIO(raw))
        return {(c, b): pd.Series(pd.to_numeric(g["OBS_VALUE"], errors="coerce").values,
                                  index=_period_index(g["TIME_PERIOD"])).dropna().sort_index()
                for (c, b), g in d.groupby(["BORROWERS_CTY", "TC_BORROWERS"])}
    cred = get("credit:BIS", bis_credit)
    ea = lambda d, cid: d.get(oe(cid)) if oe(cid) in d else (d.get("EA20") if cid == "EUR" else None)   # noqa: E731
    for cid, *_ in COUNTRIES:
        if (("retail", cid)) not in GAPS:
            if cid == "USD":
                put("retail", cid, lambda: yoy(monthly_end(ds.fred("RRSFS", refresh))))
            else:
                put("retail", cid, lambda: yoy(drop_glitches(ea(ret, cid), ("retail", cid)))
                    if ea(ret, cid) is not None else None)
        for m, o in (("CCICP", "cons"), ("BCICP", "bus")):
            put("sent", f"{cid}_{o}", lambda: ea(stim.get(m, {}), cid))
        if ("ind", f"{cid}_prod") not in GAPS:
            if cid == "CNY":   # NBS: Wertschöpfung der Industrie ab Umsatzgrenze, real, % ggü. Vorjahr
                put("ind", "CNY_prod", lambda: nbs_cn(refresh)["prod"])
            elif cid == "USD":
                put("ind", "USD_prod", lambda: yoy(monthly_end(ds.fred("INDPRO", refresh))))
            else:
                put("ind", f"{cid}_prod", lambda: yoy(drop_glitches(ea(prod, cid), ("ind", f"{cid}_prod")))
                    if ea(prod, cid) is not None else None)
        for f, o in (("X", "x"), ("M", "m")):
            put("trade", f"{cid}_{o}", lambda: yoy(trd[f][oe(cid)]) if oe(cid) in trd.get(f, {}) else None)
        for b, o in (("H", "hh"), ("N", "nfc")):
            put("credit", f"{cid}_{o}", lambda: yoy(cred[(BIS_TC[cid], b)]) if (BIS_TC[cid], b) in cred else None)
    put("ind", "USD_ord", lambda: yoy(monthly_end(ds.fred("AMTMNO", refresh))))
    put("ind", "DEU_ord", lambda: yoy(bbk("BBDE1", "M.DE.Y.AEA1.A2P300000.F.C.I21.A", refresh)))
    put("lend", "USD_nfc", lambda: ds.fred("DRSDCILM", refresh))
    put("lend", "USD_hh", lambda: ds.fred("SUBLPDHMDENQ", refresh))
    put("lend", "EUR_nfc", lambda: ds.ecb("BLS", "Q.U2.ALL.O.E.Z.B3.ZZ.D.WFNET", refresh))
    put("lend", "EUR_hh", lambda: ds.ecb("BLS", "Q.U2.ALL.Z.H.H.B3.ZZ.D.WFNET", refresh))


# --- Dienstleistungspreise, Arbeitsmarkt, Löhne ---------------------------------------------------------------------
UA = "Mozilla/5.0 (compatible; makro-ml-cockpit)"


def _fetch(name: str, url: str, refresh: bool, check, data: bytes | None = None, ctype: str | None = None) -> bytes:
    """Abruf mit Zwischenspeicher (20 Std.) und letztem Stand als Rückgriff; check(raw) prüft die Antwort."""
    import time
    import urllib.request
    path = ds.CACHE / name
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < 20 * 3600:
        return path.read_bytes()
    try:
        h = {"User-Agent": UA, **({"Content-Type": ctype} if ctype else {})}
        raw = urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=120).read()
        if not check(raw):
            raise ValueError(f"Unerwartete Antwort von {url[:60]}")
        path.with_suffix(".tmp").write_bytes(raw)
        path.with_suffix(".tmp").replace(path)
        return raw
    except Exception as e:
        if path.exists():
            ds.note_fallback(path, e)
            return path.read_bytes()
        raise


def statcan(vec: int, refresh: bool) -> pd.Series:
    """Statistics Canada (Web Data Service): eine Reihe (Vektor), Monatswerte, Index = Monatsanfang."""
    raw = _fetch(f"statcan_v{vec}.json", "https://www150.statcan.gc.ca/t1/wds/rest/getDataFromVectorsAndLatestNPeriods",
                 refresh, lambda r: b'"SUCCESS"' in r[:300],
                 data=json.dumps([{"vectorId": vec, "latestN": 1200}]).encode(), ctype="application/json")
    pts = json.loads(raw)[0]["object"]["vectorDataPoint"]
    s = pd.Series({pd.Timestamp(p["refPer"][:7] + "-01"): p["value"] for p in pts if p.get("value") is not None},
                  dtype=float)
    return s.sort_index()


def ons(cdid: str, topic: str, dataset: str, refresh: bool) -> pd.Series:
    """ONS-Zeitreihe (CSV-Download der Zeitreihenseite), Monatswerte („2026 OCT“)."""
    url = f"https://www.ons.gov.uk/generator?format=csv&uri=/{topic}/timeseries/{cdid.lower()}/{dataset}"
    raw = _fetch(f"ons_{cdid.lower()}.csv", url, refresh, lambda r: b'"CDID"' in r[:400]).decode("utf-8-sig", "ignore")
    out = {}
    for ln in raw.splitlines():
        m = re.match(r'"(\d{4}) ([A-Z]{3})","(-?[\d.]+)"', ln)
        if m:
            out[pd.Timestamp(f"{m.group(1)}-{m.group(2).title()}-01")] = float(m.group(3))
    return pd.Series(out, dtype=float).sort_index()


def eurostat(dataset: str, params: str, refresh: bool) -> pd.Series:
    """Eurostat-Statistik-API (JSON-stat), genau eine Reihe; Quartale als Quartalsanfang."""
    url = f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{dataset}?{params}"
    safe = re.sub(r"[^A-Za-z0-9]+", "_", params)
    raw = _fetch(f"eurostat_{dataset}_{safe}.json", url, refresh, lambda r: b'"value"' in r)
    d = json.loads(raw)
    tix = d["dimension"]["time"]["category"]["index"]
    pos = {v: k for k, v in tix.items()}
    s = pd.Series({_period_index(pd.Series([pos[int(i)]]))[0]: v for i, v in d["value"].items() if int(i) in pos},
                  dtype=float)
    return s.sort_index()


ESTAT = "https://www.e-stat.go.jp"
# Statistikamt (CPI, Langzeitreihen 2025er Basis, monatlich) und Arbeitsministerium (Arbeitsvermittlung, neueste Tabellen)
ESTAT_CPI = ESTAT + ("/stat-search/files?tstat=000001243876&toukei=00200573&cycle=0&tclass1=000001243880"
                     "&tclass2=000001243881&tclass3=000001243883&tclass4=000001243886&layout=datalist&page=1&tclass5val=0")
ESTAT_JOB = ESTAT + ("/stat-search/files?page=1&toukei=00450222&tstat=000001020327&cycle=1&tclass1=000001251977"
                     "&layout=datalist&tclass2val=0")


def estat_links(page: str) -> dict[str, str]:
    """Dateiliste einer e-Stat-Seite: Tabellentitel -> Download-Adresse (die Kennungen wechseln mit jeder Ausgabe)."""
    import html as _h
    out = {}
    for m in re.finditer(r'/stat-search/file-download\?statInfId=(\d+)&(?:amp;)?fileKind=(\d)', page):
        seg = re.sub(r"(\s*\|\s*)+", "|", re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", "|", page[max(0, m.start() - 2500):m.start()]))))
        t = re.findall(r"表番号\|[^|]+\|([^|]+)\|調査年月", seg)
        if t and t[-1] not in out:
            out[t[-1]] = f"{ESTAT}/stat-search/file-download?statInfId={m.group(1)}&fileKind={m.group(2)}"
    return out


def estat_file(liste: str, titel: str, name: str, refresh: bool) -> bytes:
    """Datei der e-Stat-Liste laden, deren Tabellentitel mit titel beginnt (Zwischenspeicher wie _fetch)."""
    import time
    path = ds.CACHE / name
    if path.exists() and not refresh and time.time() - path.stat().st_mtime < 20 * 3600:
        return path.read_bytes()
    try:
        import hashlib
        key = hashlib.md5(liste.encode()).hexdigest()[:10]
        page = _fetch(f"estat_liste_{key}.html", liste, True, lambda r: b"statInfId" in r).decode("utf-8", "ignore")
        url = next((u for t, u in estat_links(page).items() if t.startswith(titel)), None)
        if not url:
            raise ValueError(f"e-Stat: Tabelle {titel} nicht in der Liste")
    except Exception as e:
        if path.exists():
            ds.note_fallback(path, e)
            return path.read_bytes()
        raise
    return _fetch(name, url, True, lambda r: len(r) > 1000 and r[:1] != b"<")


def estat_cpi_services(refresh: bool) -> pd.Series:
    """Japan: Dienstleistungen (Code 0220) im CPI, % ggü. Vorjahresmonat, aus der Langzeitreihe des Statistikamts."""
    raw = estat_file(ESTAT_CPI, "財・サービス分類指数 前年同月比", "estat_cpi_gs_yoy.csv", refresh)
    rows = [r.split(",") for r in raw.decode("cp932", "ignore").splitlines()]
    codes = next(r for r in rows if r and r[0].startswith("類・品目符号"))
    j = codes.index("0220")
    out = {pd.Timestamp(f"{r[0][:4]}-{r[0][4:6]}-01"): float(r[j]) for r in rows
           if r and re.fullmatch(r"\d{6}", r[0]) and len(r) > j and r[j].strip() not in ("", "-")}
    return pd.Series(out, dtype=float).sort_index()


def estat_job_openings(refresh: bool) -> pd.Series:
    """Japan: offene Stellen bei der Arbeitsvermittlung (有効求人数, einschl. Teilzeit, saisonbereinigt), Monatswerte."""
    raw = estat_file(ESTAT_JOB, "有効求人数（実数、季節調整値）", "estat_yukokyujin.xlsx", refresh)
    d = pd.read_excel(io.BytesIO(raw), sheet_name=0, header=None)
    kind, mon = d.iloc[2].astype(str).tolist(), d.iloc[3].astype(str).tolist()
    zen = str.maketrans("０１２３４５６７８９", "0123456789")
    cols = {i: int(re.match(r"(\d+)月", mon[i].translate(zen)).group(1)) for i in range(len(mon))
            if kind[i] == "季節調整値" and re.fullmatch(r"\d+月", mon[i].translate(zen))}
    out = {}
    for _, r in d.iterrows():
        y = re.match(r"(\d{4})年", str(r[0]))
        if not y:
            continue
        for i, m in cols.items():
            v = pd.to_numeric(r[i], errors="coerce")
            if pd.notna(v):
                out[pd.Timestamp(int(y.group(1)), m, 1)] = float(v)
    return pd.Series(out, dtype=float).sort_index()


def per_month(s: pd.Series | None, scale: float = 1.0) -> pd.Series | None:
    """Veränderung ggü. dem Vorwert je Monat (Quartalswerte: Veränderung ÷ 3). Hat eine Reihe einen durchgehenden
    Monatsteil (mind. 24 Monate), gilt nur dieser (kein Sprung am Übergang von Quartals- zu Monatswerten)."""
    if s is None:
        return None
    s = s.dropna().sort_index() * scale
    if len(s) < 3:
        return None
    gap = pd.Series((s.index.year * 12 + s.index.month).values, index=s.index).diff()
    run = 0
    for i in range(len(gap) - 1, 0, -1):
        if gap.iloc[i] != 1:
            break
        run += 1
    if run >= 24:
        s, gap = s.iloc[-run - 1:], gap.iloc[-run - 1:]
    return (s.diff() / gap).dropna()


# Schweiz: Stellenmeldepflicht ab 07/2018 (Schwelle 8 % Arbeitslosigkeit), ab 01/2020 Schwelle 5 % -> gemeldete offene
# Stellen springen; der Vorjahresvergleich über diese Umstellungen bleibt leer
CH_MELDEPFLICHT = ("2018-07-01", "2020-12-01")


def load_arbeit(put, missing: list, refresh: bool) -> None:
    """Grafiken Dienstleistungspreise, Beschäftigte/offene Stellen, neue Arbeitsplätze je Monat, Löhne."""
    def get(name, fn):
        try:
            return fn()
        except Exception as e:
            missing.append(f"{name} ({type(e).__name__})")
            return {}
    oc = lambda *c: "+".join(OECD_CC[x] if x != "EUR" else "EA20" for x in c)   # noqa: E731
    svc = get("svc:OECD", lambda: oecd("OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0",
                                       f"{oc('GBP', 'CHF', 'AUD', 'NZD')}..N.CPI.PA.SERV.N.GY", "oecd_svc_cpi.csv", refresh))
    emp = get("jobs:OECD", lambda: oecd("OECD.SDD.TPS,DSD_LFS@DF_IALFS_INDIC,1.0",
                                        f"{oc('JPY', 'GBP', 'CHF', 'AUD', 'NZD')}.EMP.PS._Z.Y._T.Y_GE15._Z.",
                                        "oecd_emp.csv", refresh))
    vac = get("jobs:OECD offene Stellen", lambda: oecd("OECD.SDD.TPS,DSD_OLAB@DF_OIALAB_INDIC,1.1",
                                                       f"{oc('DEU', 'CHF', 'AUD')}.VAC_U.PS._Z.N.S1.", "oecd_vac.csv", refresh))
    ear = get("wage:OECD", lambda: oecd("OECD.SDD.TPS,DSD_EAR@DF_HOU_EAR,1.0",
                                        f"{oc('EUR', 'JPY', 'NZD', 'DEU')}.EAR.IX.Y._Z.S1D.", "oecd_ear.csv", refresh))
    # Euroraum und Deutschland: Erwerbstätige der Volkswirtschaftlichen Gesamtrechnung (die deutsche Reihe der
    # Arbeitskräfteerhebung bei der OECD hat Brüche durch Umstellungen des Mikrozensus, z. B. 2021 rund −1,5 Mio.)
    ea_emp = get("jobs:EUR", lambda: eurostat("namq_10_pe", "geo=EA20&unit=THS_PER&s_adj=SCA&na_item=EMP_DC", refresh))
    de_emp = get("jobs:DEU", lambda: eurostat("namq_10_pe", "geo=DE&unit=THS_PER&s_adj=SCA&na_item=EMP_DC", refresh))
    # Dienstleistungspreise
    put("svc", "USD", lambda: yoy(monthly_end(ds.fred("CUSR0000SAS", refresh))))
    put("svc", "EUR", lambda: monthly_end(ds.ecb("HICP", "M.U2.N.SERV00.4D0.ANR", refresh)))
    put("svc", "DEU", lambda: monthly_end(ds.ecb("HICP", "M.DE.N.SERV00.4D0.ANR", refresh)))
    put("svc", "CAD", lambda: yoy(statcan(41691230, refresh)))
    for cid in ("GBP", "CHF", "AUD", "NZD"):
        put("svc", cid, lambda: svc.get(OECD_CC[cid]))
    put("svc", "CNY", lambda: nbs_cn(refresh)["svc"])
    put("svc", "JPY", lambda: estat_cpi_services(refresh))
    # Beschäftigte, offene Stellen, neue Arbeitsplätze
    payems = None
    try:
        payems = monthly_end(ds.fred("PAYEMS", refresh))
    except Exception as e:
        missing.append(f"jobs:USD ({type(e).__name__})")
    can = get("jobs:CAD", lambda: statcan(2062811, refresh))
    lev = {"USD": payems, "EUR": ea_emp if len(ea_emp) else None, "DEU": de_emp if len(de_emp) else None,
           "CAD": can if len(can) else None, **{c: emp.get(OECD_CC[c]) for c in ("JPY", "GBP", "CHF", "AUD", "NZD")}}
    for cid, x in lev.items():
        if x is None:
            missing.append(f"jobs:{cid}_emp")
            continue
        put("jobs", f"{cid}_emp", lambda: yoy(x))
        put("neu", cid, lambda: per_month(x))
    put("jobs", "USD_vac", lambda: yoy(monthly_end(ds.fred("JTSJOL", refresh))))
    for cid in ("DEU", "CHF", "AUD"):
        put("jobs", f"{cid}_vac", lambda: (ohne_bruch(yoy(vac["CHE"]), *CH_MELDEPFLICHT) if cid == "CHF"
                                           else yoy(vac[OECD_CC[cid]])) if OECD_CC[cid] in vac else None)
    put("jobs", "GBP_vac", lambda: yoy(ons("AP2Y", "employmentandlabourmarket/peopleinwork/employmentandemployeetypes",
                                           "lms", refresh)))
    put("jobs", "CAD_vac", lambda: yoy(statcan(1212389364, refresh)))
    put("jobs", "JPY_vac", lambda: yoy(estat_job_openings(refresh)))
    # Löhne
    put("wage", "USD_ear", lambda: yoy(monthly_end(ds.fred("CES0500000003", refresh))))
    put("wage", "GBP_ear", lambda: ons("KAC3", "employmentandlabourmarket/peopleinwork/earningsandworkinghours", "lms",
                                       refresh))
    put("wage", "CAD_ear", lambda: yoy(statcan(2132579, refresh)))

    def wpi_au():
        s = rba_tab("h4", {"w": "GWPIYP"}, refresh)["w"]
        s.index = s.index.to_period("Q").start_time      # Quartalsende -> Quartalsanfang wie die übrigen Quartalsreihen
        return s
    put("wage", "AUD_ear", wpi_au)
    for cid in ("EUR", "JPY", "NZD", "DEU"):
        code = "EA20" if cid == "EUR" else OECD_CC[cid]
        put("wage", f"{cid}_ear", lambda: yoy(ear[code]) if code in ear else None)
    put("wage", "EUR_neg", lambda: monthly_end(ds.ecb("INW", "M.U2.N.INWR.000000.4F0.GY.IX", refresh)))


# --- Geldmengen je Land ---------------------------------------------------------------------------------------------
# US-Notenbank H.6: Monatsreihen (Stand) je Stufe; die Fed stellt das Datenpaket am 31.03.2027 ein -> danach FRED
FED_H6 = {"M0": "RESMO14A_N.M", "M1": "M1.M", "M2": "M2.M", "M3": "H0.M3.M"}
FRED_GELD = {"M0": "BOGMBASE", "M1": "M1SL", "M2": "M2SL", "M3": "M3SL"}
US_M1_BRUCH = ("2020-05-01", "2021-04-01")   # M1 neu abgegrenzt (Sparkonten ab 05/2020 in M1): Vorjahresvergleich leer
# China M1: neue Abgrenzung (mit Sichteinlagen von Privatpersonen) steht im OECD-Index ab 01/2024 ohne Rückrechnung
# (Sprung 190 -> 310); Vorjahresvergleiche, die über den Bruch reichen, bleiben leer
CN_M1_BRUCH = ("2024-01-01", "2025-01-01")
# Australien M1: neue Abgrenzung 04/2002 (RBA, Liste der Reihenbrüche), Sprung um rund 20 % in zwei Monaten, auch im
# OECD-Index nicht bereinigt; Vorjahresvergleiche über den Bruch bleiben leer
AU_M1_BRUCH = ("2002-04-01", "2003-04-01")
GB_M2_START = "1987-01-01"   # erster Wert der BoE-Reihe (12/1986) ist unvollständig (+53 % in einem Monat)


def ohne_bruch(g: pd.Series, von: str, bis: str) -> pd.Series:
    """Vorjahresvergleich im Bruchzeitraum leer lassen (Lücke bleibt in der Grafik sichtbar, nichts wird ersetzt)."""
    g = g.where((g.index < von) | (g.index > bis))
    g.attrs["luecken"] = True
    return g


def flow_growth(stand: pd.Series, fluss: pd.Series) -> pd.Series:
    """12-Monats-Rate aus den monatlichen Veränderungen (Flüssen) wie bei der BoE: Produkt über 12 Monate von
    (1 + Fluss_t / Stand_{t-1}) - 1, in %. Umbewertungen und Neuabgrenzungen stecken im Stand, nicht im Fluss."""
    q = (fluss / stand.shift(1)).dropna()
    q = q[q.index.to_series().diff().dt.days.fillna(31).between(28, 31)]   # nur lückenlose Monatsfolge
    return ((1 + q).rolling(12).apply(lambda x: x.prod(), raw=True) - 1).dropna() * 100


def fed_h6(refresh: bool) -> dict[str, pd.Series]:
    """Datenpaket der US-Notenbank zur Statistik H.6 (ZIP mit XML): Stand je Monat, Index = Monatsanfang."""
    import re
    z = zipfile.ZipFile(io.BytesIO(_csv("fed_h6.zip", "https://www.federalreserve.gov/datadownload/Output.aspx?rel=H6&filetype=zip",
                                        refresh)))
    x = z.read("H6_data.xml").decode("utf-8")
    out = {}
    for k, name in FED_H6.items():
        m = re.search(rf'<kf:Series [^>]*SERIES_NAME="{re.escape(name)}"[^>]*>(.*?)</kf:Series>', x, re.S)
        if not m:
            continue
        obs = re.findall(r'OBS_VALUE="([^"]+)" TIME_PERIOD="(\d{4}-\d{2})', m.group(1))
        s = pd.Series(pd.to_numeric([v for v, _ in obs], errors="coerce"), index=pd.to_datetime([d + "-01" for _, d in obs]))
        out[k] = s[~s.index.duplicated(keep="last")].dropna().sort_index()
    if not out:
        raise ValueError("H.6: keine Reihen gefunden")
    return out


def geld_us(refresh: bool) -> dict[str, pd.Series]:
    """Stand je Stufe aus H.6; ist das Paket nicht abrufbar, dieselben Reihen von FRED (dort aus H.6 übernommen)."""
    try:
        return fed_h6(refresh)
    except Exception as e:
        out = {}
        for k, sid in FRED_GELD.items():
            try:
                out[k] = monthly_end(ds.fred(sid, refresh))
            except Exception:
                pass
        if not out:
            raise RuntimeError(f"H.6 und FRED nicht erreichbar ({type(e).__name__})") from e
        return out


def boe(codes: list[str], name: str, refresh: bool) -> pd.DataFrame:
    """Bank of England (Datenbank IADB, CSV): Monatswerte je Reihencode, Index = Monatsanfang."""
    url = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=01/Jan/1963"
           f"&Dateto=now&SeriesCodes={','.join(codes)}&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
    d = pd.read_csv(io.BytesIO(_csv(name, url, refresh)))
    d.index = pd.to_datetime(d["DATE"], format="%d %b %Y").dt.to_period("M").dt.to_timestamp()
    return d.drop(columns="DATE").apply(pd.to_numeric, errors="coerce")


def snb_geld(refresh: bool) -> dict[str, pd.Series]:
    """SNB-Würfel snbmonagg: amtliche Veränderung ggü. Vorjahr in % (VV) für Bargeldumlauf, M1, M2, M3."""
    d = pd.read_csv(io.BytesIO(_csv("snb_monagg.csv", "https://data.snb.ch/api/cube/snbmonagg/data/csv/en", refresh)),
                    sep=";", skiprows=3)
    d = d[d["D0"] == "VV"]
    d["Date"] = pd.to_datetime(d["Date"], format="%Y-%m")
    return {k: pd.to_numeric(d[d["D1"] == c].set_index("Date")["Value"], errors="coerce").dropna()
            for k, c in (("M0", "B"), ("M1", "GM1"), ("M2", "GM2"), ("M3", "GM3"))}


BOC_GELD = {"M0": "V37148", "M1": "V37151", "M2": "V41552796", "M3": "V41552794", "B": "V41552801"}


def boc_geld(refresh: bool) -> dict[str, pd.Series]:
    """Bank of Canada (Valet): Stand je Monat, saisonbereinigt (Bargeld außerhalb der Banken, M1+, M2, M3, M2++)."""
    raw = _csv("boc_geld.csv", "https://www.bankofcanada.ca/valet/observations/" + ",".join(BOC_GELD.values())
               + "/csv?start_date=1950-01-01", refresh).decode("utf-8-sig")
    body = raw[raw.index('"OBSERVATIONS"') + len('"OBSERVATIONS"'):]
    body = body.split('"REVISIONS"')[0].strip()        # danach folgt eine Liste revidierter Werte (keine Zahlen)
    d = pd.read_csv(io.StringIO(body))
    d.index = pd.to_datetime(d["date"]).dt.to_period("M").dt.to_timestamp()
    return {k: pd.to_numeric(d[sid], errors="coerce").dropna() for k, sid in BOC_GELD.items() if sid in d}


RBA_GELD = {"d3": {"M0": "DMAMMB"}, "d1": {"M3": "DGFAM312", "B": "DGFABM12"}}


def rba_tab(tab: str, codes: dict[str, str], refresh: bool) -> dict[str, pd.Series]:
    """RBA-Tabelle als CSV (d3: Stand je Monat; d1: amtliche Veränderung ggü. Vorjahr in %, um Brüche bereinigt)."""
    raw = _csv(f"rba_{tab}.csv", f"https://www.rba.gov.au/statistics/tables/csv/{tab}-data.csv",
               refresh).decode("utf-8-sig", "ignore")
    lines = raw.splitlines()
    sid = next(ln for ln in lines if ln.startswith("Series ID")).split(",")
    rows = [ln.split(",") for ln in lines if ln[:2].isdigit()]
    d = pd.DataFrame(rows).iloc[:, :len(sid)]
    d.columns = sid[:d.shape[1]]
    d.index = pd.to_datetime(d.iloc[:, 0], format="%d/%m/%Y").dt.to_period("M").dt.to_timestamp()
    return {k: pd.to_numeric(d[c], errors="coerce").dropna() for k, c in codes.items() if c in d}


def load_geld(put, missing: list, refresh: bool) -> None:
    """Grafik Geldmenge: Veränderung ggü. Vorjahr in % je Land und Stufe (amtliche Raten, wo die Quelle sie führt)."""
    def get(name, fn):
        try:
            return fn()
        except Exception as e:
            missing.append(f"geld:{name} ({type(e).__name__})")
            return {}
    us = get("USD", lambda: geld_us(refresh))
    for k, s in us.items():
        if k == "M1":
            put("geld", "USD_M1", lambda s=s: ohne_bruch(yoy(s), *US_M1_BRUCH))
        else:
            put("geld", f"USD_{k}", lambda s=s: yoy(s))
    for k, item in (("M0", "L10"), ("M1", "M10"), ("M2", "M20"), ("M3", "M30")):
        put("geld", f"EUR_{k}", lambda item=item: ds.ecb("BSI", f"M.U2.Y.V.{item}.X.I.U2.2300.Z01.A", refresh))
    for k, item in (("M2", "M20"), ("M3", "M30A")):
        put("geld", f"DEU_{k}", lambda item=item: yoy(bbk("BBBS2", f"M.DB.Y.U.{item}.X.J.U2.2300.Z01.Z", refresh)))
    gb = get("GBP", lambda: boe(["LPMAVAB", "LPMVWYT", "LPMVWYA", "LPMVWYW", "LPMVWYL", "LPMVWYQ", "LPMVQJW"],
                                "boe_geld.csv", refresh))
    if "LPMAVAB" in gb:
        put("geld", "GBP_M0", lambda: yoy(gb["LPMAVAB"].dropna()))
    for k, stand, fluss in (("M1", "LPMVWYT", "LPMVWYA"), ("M2", "LPMVWYW", "LPMVWYL")):
        if stand in gb and fluss in gb:
            put("geld", f"GBP_{k}", lambda stand=stand, fluss=fluss, k=k: flow_growth(
                gb[stand][gb.index >= GB_M2_START] if k == "M2" else gb[stand], gb[fluss]))
        else:
            missing.append(f"geld:GBP_{k}")
    for k, c in (("M3", "LPMVWYQ"), ("M4", "LPMVQJW")):
        if c in gb:
            put("geld", f"GBP_{k}", lambda c=c: gb[c].dropna())
    for cid, fn in (("CHF", snb_geld), ("CAD", boc_geld)):
        got = get(cid, lambda fn=fn: fn(refresh))
        for k, s in got.items():
            put("geld", f"{cid}_{k}", (lambda s=s: s) if cid == "CHF" else (lambda s=s: yoy(s)))
    for tab, codes in RBA_GELD.items():
        got = get(f"AUD {tab}", lambda tab=tab, codes=codes: rba_tab(tab, codes, refresh))
        for k, s in got.items():
            put("geld", f"AUD_{k}", (lambda s=s: yoy(s)) if tab == "d3" else (lambda s=s: s))
    import geld_asien
    jp = get("JPY BoJ", lambda: geld_asien.boj(refresh))          # amtliche Raten M0, M1, M2, M3, L
    for k, s in jp.items():
        put("geld", f"JPY_{k}", lambda s=s: s)
    cn = get("CNY PBoC", lambda: geld_asien.pbc_series(geld_asien.pbc_update() if refresh else geld_asien.pbc_load()))
    for k, s in cn.items():                                         # M0 und M1 aus den Jahrestabellen der PBoC
        put("geld", f"CNY_{k}", lambda s=s: s)
    # OECD: M1 (MANM) und breite Geldmenge (MABM) als Index ohne Brüche, nicht saisonbereinigt
    # (Japan und China M1 nur als Rückgriff, wenn BoJ bzw. PBoC nicht lieferbar sind)
    oe = get("OECD", lambda: {m: oecd("OECD.SDD.STES,DSD_STES@DF_MONAGG", f"JPN+NZL+CHN+AUS.M.{m}.IX..N...",
                                       f"oecd_geld_{m.lower()}.csv", refresh) for m in ("MANM", "MABM")})
    for cid, area, broad in (("JPY", "JPN", "M3"), ("NZD", "NZL", "M3"), ("CNY", "CHN", "M2"), ("AUD", "AUS", None)):
        for m, k in (("MANM", "M1"), ("MABM", broad)):
            if not k or (cid == "JPY" and k in jp) or (cid == "CNY" and k in cn):
                continue
            if area not in oe.get(m, {}):
                missing.append(f"geld:{cid}_{k}")
            elif (cid, k) in (("CNY", "M1"), ("AUD", "M1")):
                put("geld", f"{cid}_M1", lambda area=area, cid=cid: ohne_bruch(
                    yoy(oe["MANM"][area]), *(CN_M1_BRUCH if cid == "CNY" else AU_M1_BRUCH)))
            else:
                put("geld", f"{cid}_{k}", lambda m=m, area=area: yoy(oe[m][area]))


WB_GDP = {"USD": "US", "EUR": "XC", "JPY": "JP", "GBP": "GB", "CHF": "CH", "CAD": "CA", "AUD": "AU", "NZD": "NZ",
          "DEU": "DE", "CNY": "CN"}


def worldbank_ind(ind: str, max_age_d: float = 7) -> dict[str, pd.Series]:
    """Weltbank-Indikator für die zehn Länder (Euroraum = EMU, Antwort-Kennung XC), Jahreswerte; Abruf höchstens
    wöchentlich, bei Ausfall der gespeicherte Stand (als Rückgriff vermerkt)."""
    import time
    import urllib.request
    url = (f"https://api.worldbank.org/v2/country/{';'.join(c if c != 'XC' else 'EMU' for c in WB_GDP.values())}"
           f"/indicator/{ind}?format=json&per_page=2000&date=1960:2100")
    path = ds.CACHE / f"worldbank_{ind}.json"
    if path.exists() and time.time() - path.stat().st_mtime < max_age_d * 86400:
        return parse_worldbank(path.read_bytes())
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"})
        raw = urllib.request.urlopen(req, timeout=300).read()
        res = parse_worldbank(raw)
        path.write_bytes(raw)
        return res
    except Exception as e:
        if path.exists():
            ds.note_fallback(path, e)
            return parse_worldbank(path.read_bytes())
        raise


def load_bip(put, missing: list) -> None:
    """Grafik Bruttoinlandsprodukt: Mrd. US-$ je Jahr, zum Wechselkurs und zur Kaufkraftparität (Weltbank)."""
    for ind, k in (("NY.GDP.MKTP.CD", "fx"), ("NY.GDP.MKTP.PP.CD", "ppp")):
        try:
            wb = worldbank_ind(ind)
        except Exception as e:
            missing.append(f"bip:{k} Weltbank ({type(e).__name__})")
            continue
        for cid, code in WB_GDP.items():
            if code in wb:
                put("bip", f"{cid}_{k}", lambda s=wb[code]: (s / 1e9).dropna())
            else:
                missing.append(f"bip:{cid}_{k}")


def load(refresh: bool) -> tuple[dict, list]:
    data = {k: {} for k in CHARTS}
    missing = []
    nat10: dict[str, pd.Series] = {}

    def put(chart, cid, fn):
        try:
            s = fn()
            if s is not None and len(s.dropna()) >= 12:
                # Reihen mit bekannten Lücken (Buffett/Weltbank-Jahreswerte, China-Monatsberichte des NBS): Lücke bleibt
                # stehen, damit die Linie dort abbricht statt fehlende Werte zu überbrücken
                keep = chart == "buffett" or s.attrs.get("luecken")
                data[chart][cid] = (s.loc[s.first_valid_index():s.last_valid_index()] if keep else s.dropna()).sort_index()
                return
            missing.append(f"{chart}:{cid}")
        except Exception as e:  # Quelle fehlt -> Reihe entfaellt
            missing.append(f"{chart}:{cid} ({type(e).__name__})")

    for cid, _, bis_cc, oe in COUNTRIES:
        put("infl", cid, lambda: monthly_end(ds.bis("WS_LONG_CPI", f"M.{bis_cc}.771", refresh)))
        put("rate", cid, lambda: monthly_end(ds.bis("WS_CBPOL", f"M.{bis_cc}", refresh)))
        if cid == "EUR":  # EZB-Reihe ist aktuell (OECD-Euroraum endet 01/2026); Euroraum gibt es erst ab 1990/99
            put("yld", f"{cid}_10", lambda: monthly_end(ds.ecb("IRS", "M.U2.L.L40.CI.0000.EUR.N.Z", refresh)))
        elif cid == "CNY":  # China: alle Laufzeiten unten aus ChinaBond
            pass
        else:
            put("yld", f"{cid}_10", lambda: monthly_end(ds.fred("GS10" if cid == "USD" else f"IRLTLT01{oe}M156N", refresh)))
        if cid == "CNY":  # städtische Arbeitslosenquote (Umfrage) aus den NBS-Monatsberichten
            put("unr", cid, lambda: nbs_cn(refresh)["unr"])
        elif cid == "USD":
            put("unr", cid, lambda: monthly_end(ds.fred("UNRATE", refresh)))
        elif cid == "EUR":
            put("unr", cid, lambda: monthly_end(ds.ecb("LFSI", "M.I9.S.UNEHRT.TOTAL0.15_74.T", refresh)))
        elif oe in ("CH", "NZ"):
            put("unr", cid, lambda: ds.fred(f"LRHUTTTT{oe}Q156S", refresh))
        else:
            put("unr", cid, lambda: monthly_end(ds.fred(f"LRHUTTTT{oe}M156S", refresh)))
        if cid in data["infl"] and cid in data["rate"]:
            j = pd.concat([data["rate"][cid], data["infl"][cid]], axis=1, join="inner").dropna()
            if len(j) >= 12:
                data["real"][cid] = j.iloc[:, 0] - j.iloc[:, 1]
    # weitere Laufzeiten (2/5/30 J) aus den nationalen Quellen; 10 J bleibt die lange Reihe oben
    for t in (2, 5, 30):
        put("yld", f"USD_{t}", lambda: monthly_end(ds.fred(f"GS{t}", refresh)))
        put("yld", f"EUR_{t}", lambda: monthly_mean(ds.ecb("YC", f"B.U2.EUR.4F.G_N_A.SV_C_YM.SR_{t}Y", refresh)))
    for cid, fn in (("JPY", yields_jp), ("GBP", yields_gb), ("CHF", yields_ch), ("CAD", yields_ca), ("AUD", yields_au),
                    ("CNY", yields_cn)):
        try:
            got = fn(refresh)
        except Exception as e:
            missing.append(f"yld:{cid} 2/5/30 ({type(e).__name__})")
            continue
        for t in ((2, 5, 10, 30) if cid == "CNY" else (2, 5, 30)):   # China hat keine lange 10-J-Reihe bei FRED/OECD
            if t in got:
                put("yld", f"{cid}_{t}", lambda: got[t])
        if 10 in got:
            nat10[cid] = got[10]
    # Zinsdifferenz zum USD je Laufzeit
    y = data["yld"]
    for t in TENORS:
        if f"USD_{t}" not in y:
            continue
        for cid, *_ in COUNTRIES:
            if cid != "USD" and f"{cid}_{t}" in y:
                j = pd.concat([y[f"{cid}_{t}"], y[f"USD_{t}"]], axis=1, join="inner").dropna()
                if len(j) >= 12:
                    data["spread"][f"{cid}_{t}"] = j.iloc[:, 0] - j.iloc[:, 1]
    # Zinskurve je Land aus EINER Quelle (10 J national, sonst die lange 10-J-Reihe)
    try:
        nat10["EUR"] = monthly_mean(ds.ecb("YC", "B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y", refresh))  # AAA-Kurve wie 2/30 J
    except Exception as e:
        missing.append(f"curve:EUR 10 J AAA ({type(e).__name__})")
    for cid, *_ in COUNTRIES:
        ten = nat10.get(cid, y.get(f"{cid}_10"))
        for lo, hi, lab in ((2, 10, "10-2"), (10, 30, "30-10")):
            a = ten if hi == 10 else y.get(f"{cid}_30")
            b = ten if lo == 10 else y.get(f"{cid}_2")
            if a is not None and b is not None:
                j = pd.concat([a, b], axis=1, join="inner").dropna()
                if len(j) >= 12:
                    data["curve"][f"{cid}_{lab}"] = j.iloc[:, 0] - j.iloc[:, 1]
    # Kerninflation
    put("core", "USD", lambda: monthly_end(ds.fred("CPILFESL", refresh)).pct_change(12, fill_method=None).mul(100).dropna())
    put("core", "EUR", lambda: monthly_end(ds.ecb("HICP", "M.U2.N.XEF000.4D0.ANR", refresh)))
    areas = "+".join(OECD_CC[c] for c in ("GBP", "CHF", "CAD", "AUD", "NZD", "DEU", "JPY"))
    try:
        core = oecd("OECD.SDD.TPS,DSD_PRICES@DF_PRICES_ALL,1.0", f"{areas}..N.CPI.PA._TXCP01_NRG.N.GY", "oecd_core_cpi.csv", refresh)
    except Exception as e:
        core = {}
        missing.append(f"core:OECD ({type(e).__name__})")
    for cid in ("JPY", "GBP", "CHF", "CAD", "AUD", "NZD", "DEU"):
        put("core", cid, lambda: core.get(OECD_CC[cid]))
    put("core", "CNY", lambda: nbs_cn(refresh)["core"])
    # Wachstum, Leistungsbilanz (OECD), Staatsverschuldung (BIS)
    allc = "+".join(dict.fromkeys(OECD_CC.values())) + "+EA20"
    try:
        gdp = oecd("OECD.SDD.NAD,DSD_NAMAIN1@DF_QNA_EXPENDITURE_GROWTH_OECD,1.1", f"Q..{allc}.S1..B1GQ......GY.", "oecd_gdp_growth.csv", refresh)
    except Exception as e:
        gdp = {}
        missing.append(f"gdp:OECD ({type(e).__name__})")
    try:
        ca = oecd("OECD.SDD.TPS,DSD_BOP@DF_BOP,1.1", f"{allc}.WXD.CA.B.T.Q.PT_B1GQ.Y", "oecd_bop_ca.csv", refresh)
    except Exception as e:
        ca = {}
        missing.append(f"ca:OECD ({type(e).__name__})")
    # Rohstoffpreise: Niveau (Monat) und Veraenderung ggue. Vorjahr
    def gold():
        import yfinance as yf
        d = yf.download("GC=F", period="max", interval="1mo", auto_adjust=True, progress=False, threads=False)
        c = d["Close"]
        c = c.iloc[:, 0] if isinstance(c, pd.DataFrame) else c
        c.index = pd.DatetimeIndex(c.index).tz_localize(None) if getattr(c.index, "tz", None) else pd.DatetimeIndex(c.index)
        return monthly_mean(c)
    for cid_, _lab, sid, *_ in COMMODITIES:
        try:
            lvl = gold() if sid is None else monthly_mean(ds.fred(sid, refresh))
            if not len(lvl.dropna()):
                raise ValueError("keine Daten")
        except Exception as e:
            old = previous_series("cmd", f"{cid_}_lvl")
            if old is None:
                missing.append(f"cmd:{cid_} ({type(e).__name__})")
                continue
            lvl = old   # Quelle (z. B. Yahoo) nicht erreichbar -> letzter Stand bleibt, als veraltet gemeldet
            missing.append(f"cmd:{cid_} veraltet, Stand {old.index[-1]:%m/%Y} ({type(e).__name__})")
            STALE.append(cid_)
        put("cmd", f"{cid_}_lvl", lambda: lvl)
        put("cmd", f"{cid_}_yoy", lambda: lvl.pct_change(12, fill_method=None).mul(100).dropna())
    for cid, *_ in COUNTRIES:
        code = OECD_CC[cid]
        put("gdp", cid, lambda: gdp.get(code) if code in gdp else gdp.get("EA20") if cid == "EUR" else None)
        put("ca", cid, lambda: ca.get(code) if code in ca else ca.get("EA20") if cid == "EUR" else None)
        put("debt", cid, lambda: bis_debt(BIS_TC[cid], refresh))
    load_konjunktur(put, missing, refresh)
    load_arbeit(put, missing, refresh)
    load_geld(put, missing, refresh)
    load_bip(put, missing)
    # Shiller-KGV des S&P 500 (Yale); Quelle nicht erreichbar -> letzter Stand bleibt, als veraltet gemeldet
    try:
        cape = shiller_cape(refresh)
    except Exception as e:
        cape = previous_series("cape", "USD")
        if cape is not None:
            missing.append(f"cape:USD veraltet, Stand {cape.index[-1]:%m/%Y} ({type(e).__name__})")
            STALE.append("CAPE")
        else:
            missing.append(f"cape:USD ({type(e).__name__})")
    if cape is not None:
        put("cape", "USD", lambda: cape)
    put("buffett", "USD", lambda: buffett_us(refresh))
    try:
        wb = worldbank_mcap()
    except Exception as e:
        wb = {}
        missing.append(f"buffett:Weltbank ({type(e).__name__})")
    for cid, code in WB_CC.items():
        put("buffett", cid, lambda: wb.get(code))
    return data, missing


STALE: list[str] = []
SHILLER_PAGE = "https://shillerdata.com/"


def shiller_cape(refresh: bool) -> pd.Series:
    """S&P-500-Shiller-KGV (CAPE) aus Robert Shillers Datei ie_data.xls (Blatt "Data", Spalte "CAPE"), monatlich."""
    import re
    import time
    import urllib.request
    path = ds.CACHE / "shiller_ie_data.xls"
    if refresh or not path.exists() or time.time() - path.stat().st_mtime > 3 * 86400:
        ua = {"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"}

        def hole(u: str, t: int) -> bytes:      # Verbindungsabbrueche sind bei dieser Seite meist voruebergehend: 3 Versuche
            for versuch in range(3):
                try:
                    return urllib.request.urlopen(urllib.request.Request(u, headers=ua), timeout=t).read()
                except OSError:
                    if versuch == 2:
                        raise
                    time.sleep(10 * (versuch + 1))
        page = hole(SHILLER_PAGE, 60).decode("utf-8", "ignore")
        m = re.search(r"(?:https?:)?//img1\.wsimg\.com/blobby/[^\"' ]+/ie_data\.xls[^\"' ]*", page)
        if not m:
            raise ValueError("Link auf ie_data.xls nicht gefunden")
        url = m.group(0) if m.group(0).startswith("http") else "https:" + m.group(0)
        raw = hole(url, 120)
        if raw[:4] != b"\xd0\xcf\x11\xe0":   # Excel-97-Datei
            raise ValueError("ie_data.xls: unerwartetes Format")
        path.write_bytes(raw)
    d = pd.read_excel(path, sheet_name="Data", header=None)
    hdr = next(i for i in range(20) if str(d.iloc[i, 0]).strip() == "Date")
    col = next(j for j in range(d.shape[1]) if str(d.iloc[hdr, j]).strip() == "CAPE")
    rows = d.iloc[hdr + 1:, [0, col]].dropna()
    rows = rows[pd.to_numeric(rows.iloc[:, 0], errors="coerce").notna() & pd.to_numeric(rows.iloc[:, 1], errors="coerce").notna()]
    dates = [pd.Timestamp(int(float(x)), int(round(float(x) % 1 * 100)) or 10, 1) for x in rows.iloc[:, 0]]
    return pd.Series(pd.to_numeric(rows.iloc[:, 1]).values, index=dates).sort_index()


def cape_refs(s: pd.Series) -> list[dict]:
    """Vergleichslinien fuer das Shiller-KGV: Durchschnitt seit Beginn, Hoch 1929, Rekordhoch."""
    pre = s[(s.index >= "1925-01-01") & (s.index <= "1932-12-01")]
    top = s.idxmax()
    out = [{"v": round(float(s.mean()), 1), "lab": f"Durchschnitt seit {s.index[0].year}: {s.mean():.1f}".replace(".", ",")}]
    if len(pre):
        out.append({"v": round(float(pre.max()), 1), "lab": f"Hoch {pre.idxmax():%m/%Y}: {pre.max():.1f}".replace(".", ",")})
    out.append({"v": round(float(s.max()), 1), "lab": f"Rekord {top:%m/%Y}: {s.max():.1f}".replace(".", ",")})
    return out   # Reihen, die heute nicht neu geladen werden konnten (letzter Stand weiterverwendet)


def buffett_us(refresh: bool) -> pd.Series:
    """Buffett-Indikator: Marktwert der Aktien nichtfinanzieller US-Unternehmen (Z.1, Mio. $) ÷ nominales BIP
    (Mrd. $, Jahresrate) × 100, je Quartal. Nur Quartale, für die beide Werte vorliegen."""
    eq = ds.fred("NCBEILQ027S", refresh) / 1000
    gdp = ds.fred("GDP", refresh)
    return (eq / gdp * 100).dropna()


WB_CC = {"DEU": "DE", "GBP": "GB", "JPY": "JP", "CHF": "CH", "CAD": "CA", "AUD": "AU", "NZD": "NZ", "CNY": "CN"}
WB_URL = ("https://api.worldbank.org/v2/country/" + ";".join(WB_CC.values())
          + "/indicator/CM.MKT.LCAP.GD.ZS?format=json&per_page=2000&date=1975:2100")


def parse_worldbank(raw: bytes) -> dict[str, pd.Series]:
    """Weltbank-JSON -> je Land (ISO2) Jahreswerte zum Jahresende; fehlende Jahre als Lücke (NaN), damit die Linie dort
    unterbrochen ist und nichts verbunden wird."""
    d = json.loads(raw)
    if not isinstance(d, list) or len(d) < 2 or not d[1]:
        raise ValueError("Weltbank: keine Daten")
    out: dict[str, dict] = {}
    for x in d[1]:
        if x.get("value") is not None:
            out.setdefault(x["country"]["id"], {})[int(x["date"])] = float(x["value"])
    res = {}
    for code, vals in out.items():
        yrs = range(min(vals), max(vals) + 1)
        res[code] = pd.Series([vals.get(y, float("nan")) for y in yrs], index=[pd.Timestamp(y, 12, 1) for y in yrs])
    return res


def worldbank_mcap(max_age_d: float = 7) -> dict[str, pd.Series]:
    """Jahreswerte ändern sich selten und die Weltbank antwortet langsam (bis 3 Min.): Abruf höchstens wöchentlich,
    bei Ausfall gilt der gespeicherte Stand (als Rückgriff vermerkt)."""
    import time
    import urllib.request
    path = ds.CACHE / "worldbank_mcap_gdp.json"
    if path.exists() and time.time() - path.stat().st_mtime < max_age_d * 86400:
        return parse_worldbank(path.read_bytes())
    try:
        req = urllib.request.Request(WB_URL, headers={"User-Agent": "Mozilla/5.0 (compatible; makro-ml-cockpit)"})
        raw = urllib.request.urlopen(req, timeout=300).read()
        res = parse_worldbank(raw)
        path.write_bytes(raw)
        return res
    except Exception as e:
        if path.exists():
            ds.note_fallback(path, e)
            return parse_worldbank(path.read_bytes())
        raise


def buffett_refs(s: pd.Series) -> list[dict]:
    """Vergleichslinien: Durchschnitt seit Beginn, Hoch der Dotcom-Blase (1999–2000), Rekord."""
    dot = s[(s.index >= "1999-01-01") & (s.index <= "2000-12-31")]
    top = s.idxmax()
    q = lambda t: f"{(t.month - 1) // 3 + 1}. Q. {t.year}"   # noqa: E731
    out = [{"v": round(float(s.mean()), 1), "lab": f"USA: Durchschnitt seit {s.index[0].year}: {s.mean():.0f} %"}]
    if len(dot):
        out.append({"v": round(float(dot.max()), 1), "lab": f"USA: Dotcom-Hoch {q(dot.idxmax())}: {dot.max():.0f} %"})
    out.append({"v": round(float(s.max()), 1), "lab": f"USA: Rekord {q(top)}: {s.max():.0f} %"})
    return out


# Welche Termine zu welcher Grafik gehoeren (Schluessel aus termine_welt.LABEL)
NEXT_KEYS = {"infl": ["cpi"], "core": ["cpi"], "gdp": ["gdp"], "unr": ["unr", "nbs"], "retail": ["retail", "hsi", "nbs"],
             "sent": ["cons", "ifo", "kof", "zew", "sentix", "pmi_f", "pmi_m", "pmi_s", "pmi_c"], "ind": ["prod", "ord", "nbs"], "trade": ["trade"],
             "buffett": ["z1", "gdp"]}


def next_dates(charts: dict, path: Path | None = None, today: str | None = None) -> dict:
    """Je Grafik und Land die naechsten Termine (je Art der naechste), aus output/termine_welt.json. Leitzins: die
    naechsten zwei Notenbank-Termine. Fehlt die Datei, bleiben die Felder ohne Termine (keine Schaetzung)."""
    try:
        d = json.loads((path or OUT / "termine_welt.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    today = today or pd.Timestamp.now(tz="Europe/Berlin").strftime("%Y-%m-%d")
    evs = [e for e in d.get("events", []) if e["date"] >= today]
    out: dict = {}
    for k, keys in NEXT_KEYS.items():
        if k not in charts:
            continue
        for cid, *_ in COUNTRIES:
            if k == "buffett" and cid != "USD":   # andere Länder: Jahreswerte der Weltbank, kein fester Termin
                continue
            got = []
            for key in keys:
                e = next((e for e in evs if e["cc"] == cid and e["key"] == key), None)
                if e:
                    got.append(dict(d=e["date"], t=e["time"], lab=e["label"], src=e["src"]))
            if got:
                out.setdefault(k, {})[cid] = sorted(got, key=lambda x: (x["d"], x["t"] or ""))[:4]
    for c in d.get("next_cb", []):
        if "rate" in charts:
            ups = [u for u in c.get("upcoming", [c]) if u["date"] >= today][:2]
            if ups:
                out.setdefault("rate", {})[c["ccy"]] = [dict(d=u["date"], t=u["time"], lab=f"{c['bank']}: Zinsentscheid",
                                                             src=c["src"]) for u in ups]
    return out


def previous_series(chart: str, sid: str) -> pd.Series | None:
    """Reihe aus der zuletzt geschriebenen makro.json (Ersatz bei Ausfall einer Quelle)."""
    try:
        import json
        old = json.loads((OUT / "makro.json").read_text(encoding="utf-8"))["charts"][chart]["series"][sid]
        s = pd.Series(old["v"], index=pd.to_datetime(old["d"], format="%Y-%m"), dtype=float).dropna()
        return s if len(s) else None
    except Exception:
        return None


def zwei_jahre_hoch(yld: dict, names: dict) -> str:
    """Zinswende-Signal je Land: 2-jährige Rendite im letzten Monat gegen das Hoch der 12 Monate davor
    (Monatswerte; ein neues Hoch heißt, der Markt erwartet eher steigende Leitzinsen)."""
    teile = []
    for cid, *_ in COUNTRIES:
        s = yld.get(f"{cid}_2")
        if s is None or len(s.dropna()) < 13:
            continue
        s = s.dropna()
        jetzt, vor = s.iloc[-1], s.iloc[-13:-1]
        hoch_m = vor.idxmax()
        f = lambda v: f"{v:.2f}".replace(".", ",")   # noqa: E731
        txt = ("neues 12-Monats-Hoch" if jetzt > vor.max() + 0.005
               else "am 12-Monats-Hoch" if jetzt >= vor.max() - 0.005
               else f"{f(vor.max() - jetzt)} Pp unter dem Hoch von {f(vor.max())} % ({hoch_m:%m/%Y})")
        teile.append(f"{names.get(cid, cid)} {f(jetzt)} % ({s.index[-1]:%m/%Y}): {txt}")
    if not teile:
        return ""
    return ("Zinswende-Signal 2-jährige Rendite (Monatsdurchschnitt bzw. Monatsende gegen das Hoch der 12 Monate "
            "davor; kein neues Hoch = der Markt preist keine weiteren Zinserhöhungen ein): " + " · ".join(teile))


def pack(s: pd.Series) -> dict:
    vals = [None if not math.isfinite(v) else round(float(v), 3) for v in s.values]
    return {"d": [d.strftime("%Y-%m") for d in s.index], "v": vals}


def main(refresh: bool = True) -> dict:
    data, missing = load(refresh)
    out = {"generated": pd.Timestamp.now(tz="UTC").strftime("%Y-%m-%dT%H:%MZ"), "stale": STALE,
           "countries": [{"id": c, "label": lab} for c, lab, _, _ in COUNTRIES],
           "charts": {k: dict(CHARTS[k], series={cid: pack(s) for cid, s in data[k].items()}) for k in ORDER},
           "ratings": dict(zip(("asof", "rows"), load_ratings())),
           "commodities": [{"id": c, "label": lab, "rel": rel, "color": col, "on": on, "unit": COMMODITY_UNITS[c]}
                           for c, lab, _, rel, col, on in COMMODITIES],
           "missing": missing}
    for k, nxt in next_dates(out["charts"]).items():   # naechste Termine je Land (aus termine.py / termine_welt.py)
        out["charts"][k]["next"] = nxt
    for k, key in GAPS:   # Laender bzw. Reihen ohne freie Quelle: Grund nennen
        lab = dict((c, lab) for c, lab, *_ in COUNTRIES).get(key.split("_")[0])
        out["charts"][k].setdefault("gaps", []).append(f"{lab}: {GAPS[(k, key)]}" if lab else GAPS[(k, key)])
    names = dict((c, lab) for c, lab, *_ in COUNTRIES)
    for (k, sid), when in FIXES.items():   # entfernte Fehlwerte der Quelle offen nennen
        out["charts"][k]["source"] = out["charts"][k]["source"].rstrip(". ") + (f". Entfernt als Fehlwert der Quelle: {names.get(sid.split('_')[0], sid)} "
                                       + ", ".join(pd.Timestamp(t).strftime("%m/%Y") for t in when)
                                       + " (Sprung über 40 % und sofort zurück; die Lücke bleibt leer).")
    out["charts"]["yld"]["hinweis"] = zwei_jahre_hoch(data["yld"], names)
    if "USD" in data["cape"]:   # Vergleichslinien (Durchschnitt, Hoch 1929, Rekord)
        out["charts"]["cape"]["refs"] = cape_refs(data["cape"]["USD"])
    if "USD" in data["buffett"]:
        out["charts"]["buffett"]["refs"] = buffett_refs(data["buffett"]["USD"])
    OUT.mkdir(exist_ok=True)
    (OUT / "makro.json").write_text(ds.to_json(out), encoding="utf-8")
    for ch in out["charts"].values():
        rng = ", ".join(f"{c} {s['d'][0][:4]}–{s['d'][-1]}" for c, s in ch["series"].items())
        print(f"{ch['title']:34s} {rng}")
    if missing:
        print("Fehlt:", ", ".join(missing))
    return out


if __name__ == "__main__":
    o = main(refresh="--cache" not in sys.argv)
    sys.exit(1 if o["missing"] else 0)
