// Oeffnet cockpit.html mit den Dateien aus output/ in allen fuenf Reitern (Desktop und Handy) und meldet
// jeden JavaScript-Fehler und jede seitliche Verschiebung auf dem Handy. Exit-Code 1 bei einem Fehler.
// Aufruf aus makro_ml/:  node pruefe_cockpit.js
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const ROOT = __dirname + path.sep;
(async () => {
  const b = await chromium.launch();
  let bad = 0;
  for (const tab of ['alfred', 'fred', 'faktoren', 'termine', 'statistik', 'makrodaten', 'firmen']) {
    for (const [name, vp] of [['Desktop', { width: 1300, height: 900 }], ['Handy', { width: 390, height: 900 }]]) {
      const p = await b.newPage({ viewport: vp });
      const errs = [];
      p.on('pageerror', e => errs.push(e.message));
      await p.route('http://cockpit.test/**', r => {
        const f = new URL(r.request().url()).pathname.slice(1);
        const file = f === 'index.html' ? ROOT + 'cockpit.html' : f === 'strategie.js' ? ROOT + f : ROOT + 'output/' + f;
        if (!fs.existsSync(file)) return r.fulfill({ status: 404, body: '' });
        r.fulfill({ body: fs.readFileSync(file), contentType: f.endsWith('.json') ? 'application/json' : f.endsWith('.js') ? 'text/javascript' : 'text/html; charset=utf-8' });
      });
      await p.goto('http://cockpit.test/index.html#' + tab);
      await p.waitForTimeout(tab === 'statistik' ? 4000 : tab === 'firmen' ? 2500 : 1500);
      const w = await p.evaluate(() => document.documentElement.scrollWidth);
      if (tab === 'alfred' || tab === 'fred') {  // Audit 3: Hauptanzeige nur belastbare Modelle, sonst "Kein belastbares Signal"
        const d = JSON.parse(fs.readFileSync(ROOT + `output/data_${tab}.json`, 'utf8'));
        if (d.auswahl) {
          const [hm, aw, nb] = await p.evaluate(() => [document.querySelector('#heatmap').textContent, document.querySelector('#fxAuswahl').textContent,
            document.querySelector('#stamp').textContent]);
          if (!d.models.length && !hm.includes('Kein belastbares Signal')) errs.push(`${tab}: leere Auswahl ohne "Kein belastbares Signal"`);
          if (d.models.length && hm.includes('Kein belastbares Signal')) errs.push(`${tab}: belastbare Modelle, aber "Kein belastbares Signal"`);
          if (!aw.includes('Modellauswahl')) errs.push(`${tab}: Zusammenfassung der Auswahl fehlt`);
          if (!nb.includes(`${d.models.length} belastbare Modelle`)) errs.push(`${tab}: Zahl der belastbaren Modelle im Kopf falsch`);
          // Vorwaertstest (Registrierung Abschnitt 8): vor 30 Fenstern "laeuft - noch keine Aussage", Kette geprueft
          const vf = ROOT + 'output/vorwaerts_auswertung.json';
          const vw = await p.evaluate(() => (document.querySelector('#fxVorwaerts') || {}).textContent || '');
          if (fs.existsSync(vf)) {
            const v = JSON.parse(fs.readFileSync(vf, 'utf8'));
            const bew = (v.modelle || []).filter(m => m.p != null).length;
            if (!bew && !vw.includes('läuft – noch keine Aussage')) errs.push(`${tab}: Vorwärtstest ohne "läuft – noch keine Aussage"`);
            if (bew && !vw.includes(`${bew} Modell(e) bewertet`)) errs.push(`${tab}: Vorwärtstest-Ergebnisse fehlen`);
            if (v.kette === 'ok' && !vw.includes('geprüft, unverändert')) errs.push(`${tab}: Prüfsummenkette nicht angezeigt`);
            if (!vw.includes(`Einträge: ${(v.eintraege ?? 0).toLocaleString('de-DE')}`)) errs.push(`${tab}: Zahl der Protokolleinträge falsch`);
          } else if (!vw.includes('nicht verfügbar')) errs.push(`${tab}: fehlendes Vorwärtsprotokoll nicht gemeldet`);
        }
      }
      if (tab === 'statistik') {  // Inhalt muss da sein: Kennzahlen-Spalte, Histogramm, Backtest-Ergebnis
        const filled = await p.evaluate(() => ['#sSide', '#sChart', '#btOut', '#sTabBody'].every(s => (document.querySelector(s) || {}).innerHTML.length > 200));
        if (!filled) errs.push('Statistik-Reiter unvollstaendig gefuellt');
      }
      if (tab === 'makrodaten') {  // jede Grafik mit mindestens einer Linie
        const [n, all] = await p.evaluate(() => { const b = [...document.querySelectorAll('#mdCharts .chartbox[data-md]')]; return [b.filter(x => x.querySelector('svg path[d^="M"]')).length, b.length]; });
        if (all < 11 || n < all) errs.push(`Makrodaten: nur ${n} von ${all} Grafiken mit Linien`);
      }
      if (tab === 'firmen') {  // gewaehlte Firma: mindestens 15 Kennzahl-Grafiken mit Linie
        const [n, all] = await p.evaluate(() => { const b = [...document.querySelectorAll('#fiCharts .chartbox[data-fi]')]; return [b.filter(x => x.querySelector('svg path[d^="M"]') || x.dataset.einzel === '1').length, b.length]; });
        if (all < 15 || n < all) errs.push(`Unternehmen: nur ${n} von ${all} Grafiken mit Linien`);   // einzel = taegliche Aufzeichnung mit erst einem Wert
        const px = await p.evaluate(() => !!document.querySelector('#fi_px svg path[d^="M"]'));
        if (!px) errs.push('Unternehmen: Kurschart fehlt');
        // Audit 2: "aktuell" nur mit heutigem Wert und Status ok; ohne heutigen Wert nie "aktuell" (Stichprobe)
        if (name === 'Desktop') {
          const idx = JSON.parse(fs.readFileSync(ROOT + 'output/firmen_index.json', 'utf8'));
          const kind = Object.fromEntries(idx.metrics.map(m => [m.id, m.kind]));
          for (const t of ['VRSN', 'GM', 'DVN', 'BRK.B', 'V', 'AAPL', 'TKO']) {
            const f0 = idx.firms.find(x => x.t === t); if (!f0) continue;
            const rec = JSON.parse(fs.readFileSync(ROOT + `output/firmen/${f0.c}.json`, 'utf8')).firms.find(x => x.t === t);
            await p.fill('#fiSearch', t); await p.dispatchEvent('#fiSearch', 'change'); await p.waitForTimeout(700);
            const labs = await p.evaluate(() => Object.fromEntries([...document.querySelectorAll('#fiCharts section[data-k]')].map(s => [s.dataset.k, (s.querySelector('.fi-st') || {}).textContent || ''])));
            for (const [k, txt] of Object.entries(labs)) {
              if (kind[k] === 'jahr') continue;
              const now = rec.now && rec.now[k] != null, mt = rec.meta && rec.meta[k], ok = now && (!mt || mt.st === 'ok');
              if (txt.startsWith('aktuell') && !ok) errs.push(`Unternehmen ${t}/${k}: "aktuell" ohne gültigen heutigen Wert`);
              if (ok && !txt.startsWith('aktuell')) errs.push(`Unternehmen ${t}/${k}: heutiger Wert nicht als aktuell gezeigt`);
              if (!now && mt && mt.st !== 'ok' && !txt.startsWith(mt.st)) errs.push(`Unternehmen ${t}/${k}: Status "${mt.st}" fehlt (${txt})`);
            }
          }
        }
      }
      const ok = !errs.length && w <= vp.width;
      if (!ok) bad++;
      console.log(`${ok ? 'OK    ' : 'FEHLER'} ${tab.padEnd(9)} ${name.padEnd(8)}${errs.length ? ' JS: ' + errs.join(' | ') : ''}${w > vp.width ? ` seitlich verschiebbar (${w}px)` : ''}`);
      await p.close();
    }
  }
  // Audit 3 (R1): meldet status.json einen Rueckgriff auf den gespeicherten Stand, erscheint der Hinweis (simuliert)
  for (const tab of ['alfred', 'faktoren', 'termine', 'makrodaten']) {
    const p = await b.newPage({ viewport: { width: 1300, height: 900 } });
    const errs = [];
    p.on('pageerror', e => errs.push(e.message));
    await p.route('http://cockpit.test/**', r => {
      const f = new URL(r.request().url()).pathname.slice(1);
      if (f === 'status.json') return r.fulfill({ body: JSON.stringify({ generated: '2026-11-30T06:50Z', stale: { 'quelle:fred_DEXUSEU.csv': { seit: '2026-11-27', grund: 'Test' } } }), contentType: 'application/json' });
      const file = f === 'index.html' ? ROOT + 'cockpit.html' : f === 'strategie.js' ? ROOT + f : ROOT + 'output/' + f;
      if (!fs.existsSync(file)) return r.fulfill({ status: 404, body: '' });
      r.fulfill({ body: fs.readFileSync(file), contentType: f.endsWith('.json') ? 'application/json' : f.endsWith('.js') ? 'text/javascript' : 'text/html; charset=utf-8' });
    });
    await p.goto('http://cockpit.test/index.html#' + tab);
    await p.waitForTimeout(1500);
    const txt = await p.evaluate(() => (document.querySelector('#staleBar') || {}).textContent || '');
    if (!txt.includes('fred_DEXUSEU.csv') || !txt.includes('2026-11-27')) errs.push('Hinweis auf veraltete Daten fehlt');
    const ok = !errs.length;
    if (!ok) bad++;
    console.log(`${ok ? 'OK    ' : 'FEHLER'} ${tab.padEnd(9)} Hinweis veraltete Daten${errs.length ? ' JS: ' + errs.join(' | ') : ''}`);
    await p.close();
  }
  await b.close();
  console.log(bad ? `GESAMT: ${bad} FEHLER` : 'GESAMT: ALLES OK');
  process.exit(bad ? 1 : 0);
})();
