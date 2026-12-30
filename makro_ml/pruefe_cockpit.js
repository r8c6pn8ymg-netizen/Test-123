// Oeffnet cockpit.html mit den Dateien aus output/ in allen fuenf Reitern (Desktop und Handy) und meldet
// jeden JavaScript-Fehler und jede seitliche Verschiebung auf dem Handy. Exit-Code 1 bei einem Fehler.
// Aufruf aus makro_ml/:  node pruefe_cockpit.js
const { chromium } = require('playwright');
const fs = require('fs');
const path = require('path');
const ROOT = __dirname + path.sep;
const GZ_FEHLER = [];   // gepackte Fassungen (<ordner>_gz/<datei>.json) muessen genau der .json entsprechen (veroeffentlicht wird _gz)
for (const d of ['firmen_us', 'kurse_us', 'firmen_eu', 'kurse_eu', 'insider_us']) {
  const dir = ROOT + 'output/' + d;
  if (!fs.existsSync(dir)) continue;
  for (const f of fs.readdirSync(dir).filter(x => x.endsWith('.json'))) {
    const g = dir + '_gz/' + f;
    if (!fs.existsSync(g)) GZ_FEHLER.push(`${d}/${f}: gepackte Fassung fehlt`);
    else if (!require('zlib').gunzipSync(Buffer.from(JSON.parse(fs.readFileSync(g, 'utf8')).gzip_base64, 'base64')).equals(fs.readFileSync(dir + '/' + f))) GZ_FEHLER.push(`${d}/${f}: gepackte Fassung weicht ab`);
  }
}
(async () => {
  const b = await chromium.launch();
  let bad = 0;
  const ANDERE_DA = fs.existsSync(ROOT + 'output/data_andere.json');
  const PROF = fs.existsSync(ROOT + 'output/profile.json') ? JSON.parse(fs.readFileSync(ROOT + 'output/profile.json', 'utf8')) : null;   // Kurzinfos   // Reiter "Andere Modelle" (Familie 2)
  for (const tab0 of ['alfred', 'fred', 'alfred-top50', 'fred-top50', 'alfred-alle', 'fred-alle',
    ...(ANDERE_DA ? ['alfred-andere', 'fred-andere'] : []), 'faktoren', 'termine', 'statistik', 'makrodaten', 'rohstoffe', 'firmen', 'portfolio', 'sentiment', ...(fs.existsSync(ROOT + 'output/krypto/bitcoin.json') ? ['krypto'] : []), ...(fs.existsSync(ROOT + 'output/anleihen/index.json') ? ['anleihen'] : []), ...(fs.existsSync(ROOT + 'output/insider.json') && fs.existsSync(ROOT + 'output/superinvestoren.json') ? ['insider'] : [])]) {
    // FX: ohne Zusatz = offizielle Auswahl (Standard beim Laden), -top50 = Top 50 je Waehrung (fruehere Regel), -alle = alle Kandidaten
    if (process.env.NUR && !process.env.NUR.split(',').includes(tab0)) continue;   // Entwicklung: nur einzelne Reiter (NUR=portfolio,firmen)
    const tab = tab0.split('-')[0], VIEW = tab0.split('-')[1] || 'offiziell', ALLE = VIEW !== 'offiziell', FX = tab === 'alfred' || tab === 'fred';
    for (const [name, vp] of [['Desktop', { width: 1300, height: 900 }], ['Handy', { width: 390, height: 900 }]]) {
      const p = await b.newPage({ viewport: vp });
      const errs = [];
      p.on('pageerror', e => errs.push(e.message));
      await p.route('http://cockpit.test/**', r => {
        const f = new URL(r.request().url()).pathname.slice(1);
        const file = f === 'index.html' ? ROOT + 'cockpit.html' : f === 'strategie.js' || f === 'portfolio.js' ? ROOT + f : ROOT + 'output/' + f;
        if (!fs.existsSync(file)) return r.fulfill({ status: 404, body: '' });
        const gzf = f.replace(/^(firmen_us|kurse_us|firmen_eu|kurse_eu|insider_us)\//, '$1_gz/');
        if (gzf !== f && fs.existsSync(ROOT + 'output/' + gzf)) errs.push(`Seite lädt ${f} ungepackt statt ${gzf} (Entpacken gescheitert?)`);
        r.fulfill({ body: fs.readFileSync(file), contentType: f.endsWith('.json') ? 'application/json' : f.endsWith('.js') ? 'text/javascript' : 'text/html; charset=utf-8' });
      });
      if (tab === 'anleihen') await p.addInitScript(() => { try { if (!sessionStorage.getItem('pc_an')) { sessionStorage.setItem('pc_an', '1'); localStorage.setItem('mlc_fi_art', 'anleihen'); } } catch (e) {} });   // Unternehmensbewertung -> Umschalter "Anleihen"
      await p.goto('http://cockpit.test/index.html' + (FX && VIEW !== 'offiziell' ? '?ansicht=' + VIEW : '') + '#' + (tab === 'anleihen' ? 'firmen' : tab));  // offiziell = ohne Parameter (Standard)
      await p.waitForTimeout(tab === 'statistik' ? 4000 : tab === 'firmen' || tab === 'portfolio' || tab === 'anleihen' ? 2500 : 1500);
      const w = await p.evaluate(() => document.documentElement.scrollWidth);
      if (ALLE) {  // Ansichten "Top 50 je Waehrung", "Alle Kandidaten", "Andere Modelle" (Familie 2, data_andere.json)
        const d = JSON.parse(fs.readFileSync(ROOT + `output/data_${VIEW === 'andere' ? 'andere' : tab}.json`, 'utf8'));
        const F = d.forschung, ti = F.felder.indexOf('top50');
        if (VIEW === 'top50') F.rows = F.rows.filter(r => r[ti] != null);
        const nAll = F.rows.length + d.models.length;
        const pressed = await p.evaluate(() => (document.querySelector('#viewSeg button[aria-pressed="true"]') || {}).dataset?.v);
        if (pressed !== VIEW) errs.push(`${tab0}: Ansicht ${VIEW} nicht aktiv (${pressed})`);
        const [aw, nb, hm, lb] = await p.evaluate(() => ['#fxAuswahl', '#stamp', '#heatmap', '#leader'].map(s => document.querySelector(s).textContent));
        if (!d.models.length && !aw.includes('Kein belastbares Signal')) errs.push(`${tab0}: offizielles Ergebnis "Kein belastbares Signal" fehlt`);
        if (!nb.includes(`${d.models.length} belastbare Modelle`)) errs.push(`${tab0}: Zahl der belastbaren Modelle im Kopf falsch`);
        // gelber Hinweiskasten: in "Alle Kandidaten" Pflicht, in "Top 50" (wie frueher) nicht
        for (const [k, t] of [['Heatmap', hm], ['Rangliste', lb]]) {
          if ((VIEW === 'alle' || VIEW === 'andere') && !t.includes('NICHT BELASTBAR')) errs.push(`${tab0}: ${k} ohne Hinweiskasten`);
          if (VIEW === 'top50' && (t.includes('NICHT BELASTBAR') || t.includes('Kein belastbares Signal'))) errs.push(`${tab0}: ${k} mit Hinweiskasten`);
        }
        if (!/\d+ (Mod\.|neutral)/.test(hm)) errs.push(`${tab0}: Heatmap leer`);
        if (VIEW === 'top50' && !/\d+%/.test(hm)) errs.push(`${tab0}: Heatmap ohne Richtung (Top 50 wie frueher erwartet)`);
        const fi = F.felder.indexOf('asset');
        for (const f of ['p_sel', 'p_a', 'p_b', 'p_by', 'p_hh', 'pred', 'prob', 'da_alle', 'nt_da', 'plac_anteil'])
          if (F.felder.indexOf(f) < 0) errs.push(`${tab0}: Feld ${f} fehlt in data_${tab}.json`);
        if (VIEW === 'top50') for (const a of d.assets) if (F.rows.filter(r => r[F.felder.indexOf('asset')] === a).length > 50) errs.push(`${tab0}: ${a} mehr als 50`);
        await p.fill('#fH', '155'); await p.fill('#fW', '145'); await p.selectOption('#fTier', 'alle');
        let sum = 0;
        for (const a of d.assets) {
          await p.selectOption('#fAsset', a); await p.waitForTimeout(80);
          const soll = F.rows.filter(r => r[fi] === a).length + d.models.filter(m => m.asset === a).length;
          const [txt, rows, nbRows, banner] = await p.evaluate(() => [document.querySelector('#nRes').textContent, document.querySelectorAll('#tbl tbody tr').length,
            [...document.querySelectorAll('#tbl tbody tr')].filter(r => r.textContent.includes('nicht belastbar')).length, document.querySelector('#tblBanner').textContent]);
          if (soll === 0 && VIEW === 'top50') continue;   // Waehrung ohne Kandidat nach frueherer Regel
          sum += soll;
          if (!soll) { errs.push(`${tab0}: ${a} ohne Kandidaten`); continue; }
          if (!txt.startsWith(`${soll} Ergebnisse`)) errs.push(`${tab0}: ${a} zeigt "${txt}", erwartet ${soll}`);
          if (rows !== Math.min(soll, 500)) errs.push(`${tab0}: ${a} ${rows} Zeilen statt ${Math.min(soll, 500)}`);
          const nbSoll = Math.min(soll, 500) - d.models.filter(m => m.asset === a).length;
          if (nbRows < nbSoll) errs.push(`${tab0}: ${a} nur ${nbRows} von ${nbSoll} Zeilen als "nicht belastbar" gekennzeichnet`);
          if ((VIEW === 'alle' || VIEW === 'andere') !== banner.includes('NICHT BELASTBAR')) errs.push(`${tab0}: ${a} Hinweiskasten der Tabelle falsch`);
        }
        if (sum !== nAll) errs.push(`${tab0}: Summe ${sum} statt ${nAll}`);
        // Stichprobe je Waehrung: Kandidat mit kleinstem p, seine Werte muessen unveraendert in der Tabelle stehen
        const de = (v, k) => Number(v).toLocaleString('de-DE', { minimumFractionDigits: k, maximumFractionDigits: k });
        for (const a of d.assets) {
          const row0 = F.rows.find(r => r[fi] === a); if (!row0) continue;
          const r0 = Object.fromEntries(F.felder.map((f, i) => [f, row0[i]]));
          await p.selectOption('#fAsset', a); await p.fill('#fH', String(r0.h)); await p.fill('#fW', '0'); await p.waitForTimeout(60);
          const row = await p.evaluate(b => { const r = [...document.querySelectorAll('#tbl tbody tr')].find(x => x.querySelector('td.b') && x.querySelector('td.b').firstChild.textContent === b); return r ? r.textContent : ''; }, r0.basis);
          const want = [de(r0.p_sel, 4), de(r0.p_by, 3), de(r0.p_a, 4), de(r0.p_b, 4), de(r0.prob * 100, 2) + '%', r0.pred, 'nicht belastbar'];
          if (r0.nt_da != null) want.push(de(r0.nt_da, 1) + '%');
          if (r0.plac_anteil != null) want.push(de(r0.plac_anteil, 1) + '%');
          for (const w_ of want) if (!row.includes(w_)) errs.push(`${tab0}: Stichprobe ${a} ${r0.basis} ${r0.h}d ohne "${w_}"`);
        }
        const nAs = d.assets.filter(a => F.rows.some(r => r[F.felder.indexOf('asset')] === a)).length;
        const [nSc, hOpt, vOpt, hSvg, eSvg] = await p.evaluate(() => [document.querySelectorAll('#scatter path, #scatter rect, #scatter circle, #scatter polygon').length,
          document.querySelectorAll('#hAsset option').length, document.querySelectorAll('#vAsset option').length,
          document.querySelectorAll('#hist polyline').length, document.querySelectorAll('#eq polyline').length]);
        if (nSc < Math.min(100, nAll)) errs.push(`${tab0}: Scatter fast leer (${nSc})`);
        if (hOpt !== nAs || vOpt !== nAs) errs.push(`${tab0}: Verlauf/Backtest nicht für alle Währungen (${hOpt}/${vOpt} von ${nAs})`);
        if (!hSvg || !eSvg) errs.push(`${tab0}: Verlauf oder Backtest-Grafik leer`);
      }
      if (FX && !ALLE) {  // Audit 3: Hauptanzeige nur belastbare Modelle, sonst "Kein belastbares Signal"
        const d = JSON.parse(fs.readFileSync(ROOT + `output/data_${tab}.json`, 'utf8'));
        if (d.auswahl) {
          const [hm, aw, nb] = await p.evaluate(() => [document.querySelector('#heatmap').textContent, document.querySelector('#fxAuswahl').textContent,
            document.querySelector('#stamp').textContent]);
          if (!d.models.length && !hm.includes('Kein belastbares Signal')) errs.push(`${tab}: leere Auswahl ohne "Kein belastbares Signal"`);
          if (!d.models.length && !(await p.evaluate(() => ['#heatmap', '#leader', '#tblBanner', '#histBanner', '#valBanner'].every(s => document.querySelector(s + ' .warnbox')))))
            errs.push(`${tab}: leere offizielle Ansicht ohne gelben Hinweiskasten`);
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
        // Reihenfolge wie makro.json (Konjunktur-Grafiken vor dem Shiller-KGV), Termine je Land, China, Zweitauswahl
        const MK = JSON.parse(fs.readFileSync(ROOT + 'output/makro.json', 'utf8')), exp = Object.keys(MK.charts);
        const keys = await p.evaluate(() => [...document.querySelectorAll('#mdCharts section[data-key]')].map(x => x.dataset.key));
        if (keys.join() !== exp.join()) errs.push(`Makrodaten: Grafiken ${keys.join()} statt ${exp.join()}`);
        for (const k of ['retail', 'sent', 'ind', 'trade', 'credit', 'lend', 'geld'])
          if (!(exp.indexOf(k) >= 0 && exp.indexOf(k) < exp.indexOf('cape'))) errs.push(`Makrodaten: Grafik ${k} fehlt oder steht nicht vor dem Shiller-KGV`);
        // Buffett-Indikator direkt nach dem Shiller-KGV, mit Vergleichslinien
        if (exp.indexOf('buffett') !== exp.indexOf('cape') + 1) errs.push('Makrodaten: Buffett-Indikator fehlt oder steht nicht nach dem Shiller-KGV');
        else if ((await p.evaluate(() => document.querySelectorAll('#md_buffett svg line[stroke-dasharray]').length)) < (MK.charts.buffett.refs || []).length || !(MK.charts.buffett.refs || []).length)
          errs.push('Makrodaten: Vergleichslinien des Buffett-Indikators fehlen');
        // Länder ohne Daten: ausgegrauter Chip mit Grund, Antippen zeigt ihn, ändert aber keine Linie
        if (!MK.charts.retail.series.CNY) {
          const nd = '#mdCharts section[data-key="retail"] .mdc-nodata';
          const nL = () => p.evaluate(() => document.querySelectorAll('#md_retail svg path[d^="M"]').length);
          const l0 = await nL();
          if (!(await p.$(nd))) errs.push('Makrodaten: Einzelhandel ohne Chip „CNY – keine Daten“');
          else {
            await p.click(nd); await p.waitForTimeout(200);
            const hint = await p.evaluate(() => { const h = document.querySelector('#mdCharts section[data-key="retail"] .md-gaphint'); return h && !h.hidden ? h.textContent : ''; });
            if (!hint.startsWith('China:') || (await nL()) !== l0) errs.push('Makrodaten: Chip ohne Daten zeigt keinen Grund oder ändert die Linien');
          }
        }
        const nNext = await p.evaluate(() => document.querySelectorAll('#mdCharts .md-next > div').length);
        const eNext = Object.values(MK.charts).reduce((a, c) => a + Object.keys(c.next || {}).length, 0);
        if (nNext !== eNext || eNext < 10) errs.push(`Makrodaten: Termine für ${nNext} von ${eNext} Ländern angezeigt`);
        const cnId = { sent: 'CNY_cons', trade: 'CNY_x', ind: 'CNY_prod' };
        for (const k of ['core', 'unr', 'ind'])   // China aus den NBS-Mitteilungen
          if (!MK.charts[k].series[cnId[k] || 'CNY']) errs.push(`Makrodaten: China-Werte (NBS) fehlen in ${k}`);
        for (const k of ['infl', 'rate', 'sent', 'trade', 'core', 'unr', 'ind'])
          if (MK.charts[k].series[cnId[k] || 'CNY'] && !(await p.evaluate(k2 => !!document.querySelector(`#mdCharts section[data-key="${k2}"] .mdc[data-id="CNY"]`), k)))
            errs.push(`Makrodaten: China fehlt in der Länderauswahl von ${k}`);
        // Dienstleistungspreise, Arbeitsmarkt, neue Stellen, Löhne: vorhanden, nach Kerninflation bzw. Arbeitslosenquote,
        // genug Länder, China bei den Dienstleistungspreisen, Euroraum mit Tariflöhnen
        const NEU4 = { svc: 8, jobs: 8, neu: 8, wage: 7 };
        for (const [k, nmin] of Object.entries(NEU4)) {
          const ch = MK.charts[k], ids = ch ? Object.keys(ch.series) : [];
          const land = new Set(ids.map(i => i.split('_')[0]));
          if (!ch) errs.push(`Makrodaten: Grafik ${k} fehlt`);
          else if (land.size < nmin) errs.push(`Makrodaten: ${ch.title} nur ${land.size} Länder (${[...land].join(',')})`);
        }
        if (exp.indexOf('svc') !== exp.indexOf('core') + 1) errs.push('Makrodaten: Dienstleistungspreise stehen nicht nach der Kerninflation');
        if (exp.slice(exp.indexOf('unr') + 1, exp.indexOf('unr') + 4).join() !== 'jobs,neu,wage') errs.push('Makrodaten: Arbeitsmarkt/neue Stellen/Löhne stehen nicht nach der Arbeitslosenquote');
        if (MK.charts.svc && !MK.charts.svc.series.CNY) errs.push('Makrodaten: China-Dienstleistungspreise (NBS) fehlen');
        if (MK.charts.wage && !MK.charts.wage.series.EUR_neg) errs.push('Makrodaten: Tariflöhne Euroraum fehlen');
        if (!/Zinswende-Signal 2-jährige Rendite/.test(await p.evaluate(() => (document.querySelector('#mdCharts section[data-key="yld"] .note') || {}).textContent || '')))
          errs.push('Makrodaten: Zinswende-Signal (2-jährige Rendite gegen 12-Monats-Hoch) fehlt bei den Renditen');
        for (const k of ['svc', 'jobs', 'neu', 'wage']) {
          const last = MK.charts[k] ? Object.values(MK.charts[k].series).map(x => x.d[x.d.length - 1]).sort().pop() : '';
          if (MK.charts[k] && last < new Date(Date.now() - 200 * 864e5).toISOString().slice(0, 7)) errs.push(`Makrodaten: ${k} neuester Wert ${last} zu alt`);
        }
        if (MK.charts.jobs) {
          const nJ = () => p.evaluate(() => document.querySelectorAll('#md_jobs svg path[d^="M"]').length);
          const j0 = await nJ();
          await p.click('#mdCharts section[data-key="jobs"] .seg[data-ctl="ten"] button[data-v="vac"]'); await p.waitForTimeout(250);
          const j1 = await nJ();
          await p.click('#mdCharts section[data-key="jobs"] .seg[data-ctl="ten"] button[data-v="vac"]'); await p.waitForTimeout(250);
          if (!(j1 > 0 && j1 < j0) || (await nJ()) !== j0) errs.push(`Makrodaten: Auswahl Beschäftigte/Offene Stellen wirkt nicht (${j0} → ${j1})`);
        }
        const nTr = () => p.evaluate(() => document.querySelectorAll('#md_trade svg path[d^="M"]').length);
        const t0 = await nTr();
        await p.click('#mdCharts section[data-key="trade"] .seg[data-ctl="ten"] button[data-v="m"]'); await p.waitForTimeout(250);
        const t1 = await nTr();
        await p.click('#mdCharts section[data-key="trade"] .seg[data-ctl="ten"] button[data-v="m"]'); await p.waitForTimeout(250);
        if (!(t1 > 0 && t1 < t0) || (await nTr()) !== t0) errs.push(`Makrodaten: Auswahl Exporte/Importe wirkt nicht (${t0} → ${t1})`);
        // BIP absolut direkt vor dem Wirtschaftswachstum; Geldmenge: „Alle“ zeigt jede Stufe, danach ein Klick nur eine
        if (exp.indexOf('bip') < 0 || exp.indexOf('bip') + 1 !== exp.indexOf('gdp')) errs.push('Makrodaten: BIP fehlt oder steht nicht vor dem Wirtschaftswachstum');
        if (exp.includes('geld')) {
          const gs = '#mdCharts section[data-key="geld"] .seg[data-ctl="ten"]';
          const nG = () => p.evaluate(() => document.querySelectorAll('#md_geld svg path[d^="M"]').length);
          const g0 = await nG();
          await p.click(`${gs} button[data-v="*"]`); await p.waitForTimeout(250);
          const gAll = await nG(), allOn = await p.evaluate(s => [...document.querySelectorAll(`${s} button`)].every(b => b.getAttribute('aria-pressed') === 'true'), gs);
          await p.click(`${gs} button[data-v="M1"]`); await p.waitForTimeout(250);
          const g1 = await nG(), only = await p.evaluate(s => [...document.querySelectorAll(`${s} button[aria-pressed="true"]`)].map(b => b.dataset.v).join(), gs);
          await p.click(`${gs} button[data-v="*"]`); await p.waitForTimeout(250);
          await p.click(`${gs} button[data-v="*"]`); await p.waitForTimeout(250);   // zurück zur Vorgabe
          if (!(gAll > g0 && allOn && g1 > 0 && g1 < gAll && only === 'M1') || (await nG()) !== g0)
            errs.push(`Makrodaten: Geldmengen-Auswahl „Alle“/einzeln wirkt nicht (${g0} → ${gAll} → ${g1} ${only})`);
        }
        if (fs.existsSync(ROOT + 'output/stimmung.json')) {  // Block "Marktstimmung USA": jede Grafik mit Linie und Einordnung
          const st = JSON.parse(fs.readFileSync(ROOT + 'output/stimmung.json', 'utf8'));
          const [sn, sall, snow, shid] = await p.evaluate(() => { const b = [...document.querySelectorAll('#stCharts .chartbox[data-md]')]; return [b.filter(x => x.querySelector('svg path[d^="M"]')).length, b.length, document.querySelectorAll('#stCharts .md-now > div').length, document.querySelector('#stBlock').hidden]; });
          const nSt = Object.keys(st.charts).length, nSer = Object.values(st.charts).reduce((a, c) => a + Object.keys(c.now || {}).length, 0);
          if (shid || sall !== nSt || sn < sall) errs.push(`Marktstimmung: nur ${sn} von ${sall} Grafiken mit Linien (erwartet ${nSt})`);
          if (snow !== nSer) errs.push(`Marktstimmung: Einordnung für ${snow} von ${nSer} Reihen`);
        }
      }
      if (tab === 'rohstoffe') {  // jede Grafik mit Linie, je Reihe die Einordnung "hoeher als X %", Metall-Auswahl wirkt
        const rs = JSON.parse(fs.readFileSync(ROOT + 'output/rohstoffe.json', 'utf8'));
        const nCh = Object.keys(rs.charts).length;
        const [n, all, nNow] = await p.evaluate(() => { const b = [...document.querySelectorAll('#rsCharts .chartbox[data-md]')]; return [b.filter(x => x.querySelector('svg path[d^="M"]')).length, b.length, document.querySelectorAll('#rsCharts .md-now > div').length]; });
        if (all !== nCh || n < all) errs.push(`Rohstoffe: nur ${n} von ${all} Grafiken mit Linien (erwartet ${nCh})`);
        const nSer = Object.values(rs.charts).reduce((a, c) => a + Object.keys(c.now || {}).length, 0);
        if (nNow !== nSer) errs.push(`Rohstoffe: Einordnung für ${nNow} von ${nSer} Reihen`);
        if (!(await p.evaluate(() => document.querySelector('#rsHinweis').textContent)).includes('kein Signal')) errs.push('Rohstoffe: Hinweis "kein Signal" fehlt');
        await p.click('#rsMetal button[data-v="SILVER"]'); await p.waitForTimeout(300);
        const goldLines = await p.evaluate(() => { const st = JSON.parse(localStorage.getItem('mlc_rs1_preis') || '{}'); return (st.on || []).includes('GOLD'); });
        if (goldLines) errs.push('Rohstoffe: Metall-Auswahl "Silber" wirkt nicht');
        await p.click('#rsMetal button[data-v="beide"]'); await p.waitForTimeout(300);
      }
      if (tab === 'firmen') {  // gewaehlte Firma: mindestens 15 Kennzahl-Grafiken mit Linie
        const [n, all] = await p.evaluate(() => { const b = [...document.querySelectorAll('#fiCharts .chartbox[data-fi]')]; return [b.filter(x => x.querySelector('svg path[d^="M"]') || x.dataset.einzel === '1').length, b.length]; });
        if (all < 15 || n < all) errs.push(`Unternehmen: nur ${n} von ${all} Grafiken mit Linien`);   // einzel = taegliche Aufzeichnung mit erst einem Wert
        const px = await p.evaluate(() => !!document.querySelector('#fi_px svg path[d^="M"]'));
        if (!px) errs.push('Unternehmen: Kurschart fehlt');
        {   // Investoren-Checklisten neben dem Chart "Fairer Wert": 5 Spalten, jede mit Ergebniszeile; auf dem Desktop rechts neben dem Chart
          const ic = await p.evaluate(() => { const c = [...document.querySelectorAll('#fiCheck .ic-col')], fv = document.querySelector('#fi_fv'), k = document.querySelector('#fiCheck');
            return { inv: c.map(x => x.dataset.inv), sum: c.map(x => (x.querySelector('.ic-sum') || {}).textContent || ''), marks: document.querySelectorAll('#fiCheck li.ic-y, #fiCheck li.ic-n').length,
              fvR: fv ? fv.getBoundingClientRect().right : null, kL: k ? k.getBoundingClientRect().left : null, fvSvg: !!(fv && fv.querySelector('svg')) }; });
          if (ic.inv.join('|') !== 'Warren Buffett|Charlie Munger|Philip Fisher|Peter Lynch|Michael Mauboussin') errs.push(`Unternehmen: Investoren-Checklisten fehlen oder falsche Spalten (${ic.inv.join(', ')})`);
          if (ic.sum.some(t => !/\d+ von \d+ prüfbaren Punkten erfüllt/.test(t))) errs.push('Unternehmen: Checkliste ohne Ergebniszeile');
          if (ic.marks < 5) errs.push(`Unternehmen: nur ${ic.marks} geprüfte Checklisten-Punkte`);
          if (!ic.fvSvg) errs.push('Unternehmen: Chart Fairer Wert fehlt');
          if (name === 'Desktop' && ic.fvR != null && ic.kL != null && ic.kL < ic.fvR) errs.push('Unternehmen: Checklisten nicht rechts neben dem Chart');
        }
        if (PROF) {   // Kurzinfo der gewaehlten Firma: Sektor, Branche, Beschreibung, Lage direkt unter dem Namen
          await p.waitForTimeout(500);
          const fi = await p.evaluate(() => { const b = document.querySelector('#fiInfo .info-box'), t = (document.querySelector('#fiSearch') || {}).value;
            return { t, txt: b ? b.textContent : '', pills: b ? b.querySelectorAll('.pill').length : 0, oben: b ? b.getBoundingClientRect().top - document.querySelector('#fiHead').getBoundingClientRect().top : 1e9 }; });
          const pr = PROF.firmen[fi.t];
          if (pr && (fi.pills < 3 || !fi.txt.includes(pr.branche) || !fi.txt.includes((pr.text_de || pr.text || '').slice(0, 40)) || (pr.text_de && !fi.txt.includes('übersetzt')) || fi.oben > 200))
            errs.push(`Unternehmen ${fi.t}: Kurzinfo fehlt oder unvollständig (${fi.pills} Felder)`);
        }
        // Fairer Wert: Uebersicht aller Firmen (Zeilen = Firmen im Index) und Band-Chart der gewaehlten Firma
        const fvc = await p.evaluate(() => [document.querySelectorAll('#fiFairAll tr.fi-row').length, document.querySelectorAll('#fiFairAll .fv-chip').length,
          !!document.querySelector('#fi_fv svg path[d^="M"]'), document.querySelectorAll('#fiFair .fv-card').length]);
        const FI = JSON.parse(fs.readFileSync(ROOT + 'output/firmen_index.json', 'utf8'));
        const SIGD = fs.existsSync(ROOT + 'output/aktien_signal.json') ? JSON.parse(fs.readFileSync(ROOT + 'output/aktien_signal.json', 'utf8')) : null;
        const nFirms = FI.firms.length, inI = (f, k) => (f.x || ['SPX']).includes(k);
        const nSpx = FI.firms.filter(f => inI(f, 'SPX')).length;   // Standard-Auswahl beim ersten Aufruf: S&P 500
        if (fvc[0] !== nSpx) errs.push(`Fairer Wert: ${fvc[0]} von ${nSpx} S&P-500-Firmen in der Übersicht`);
        // Index-Auswahl: je Index so viele Zeilen in Liste und Fairer-Wert-Uebersicht wie Mitglieder in der Datei
        for (const ind of (FI.indices || [])) {
          await p.selectOption('#fiIdx', ind.id); await p.waitForTimeout(300);
          const want = FI.firms.filter(f => inI(f, ind.id)).length;
          const got = await p.evaluate(() => [document.querySelectorAll('#fiFairAll tr.fi-row').length, document.querySelectorAll('#fiTable tr.fi-row').length, document.querySelector('#fiTitle').textContent]);
          if (got[0] !== want || got[1] !== want || want !== ind.count || !got[2].includes(ind.n)) errs.push(`Index ${ind.n}: ${got[0]}/${got[1]} Zeilen statt ${want} (Datei ${ind.count})`);
          if (ind.id === 'DJI' && want !== 30) errs.push(`Index Dow Jones: ${want} statt 30 Firmen`);
          if (ind.id === 'NDX' && (want < 95 || want > 105)) errs.push(`Index Nasdaq 100: ${want} Firmen`);
          if (ind.id === 'DAX' && want !== 40) errs.push(`Index DAX: ${want} statt 40 Firmen`);
          if (ind.id === 'SX5E' && want !== 50) errs.push(`Index Euro Stoxx 50: ${want} statt 50 Firmen`);
          if (ind.id === 'N225' && (want < 220 || want > 225)) errs.push(`Index Nikkei 225: ${want} Firmen`);
          if (ind.id === 'HSI' && (want < 70 || want > 100)) errs.push(`Index Hang Seng: ${want} Firmen`);
          if (SIGD) {   // Top 10 Kaufen / Verkaufen je Index: so viele Zeilen wie bewertete Firmen (hoechstens 10), Reihenfolge nach Gesamtwert
            const mit = Object.entries(SIGD.jetzt.firmen).filter(([t]) => FI.firms.some(f => f.t === t && inI(f, ind.id))).map(([, v]) => v.s);
            const soll = Math.min(10, mit.length), best = [...mit].sort((a, b) => b - a)[0];
            const sg = await p.evaluate(() => [...document.querySelectorAll('#fiSig .sig-grid > div:not([id^="sigIns"]) table')].map(t => [...t.querySelectorAll('tbody tr')].map(r => +r.cells[3].textContent.replace(/\./g, '').replace(',', '.'))));
            if (fs.existsSync(ROOT + 'output/insider.json')) {   // Insider-Kaeufe/-Verkaeufe rechts daneben: je hoechstens 10, absteigend nach Wert, nur Firmen des Index
              await p.waitForFunction(() => document.querySelector('#sigInsK table'), null, { timeout: 8000 }).catch(() => {});
              const ins = await p.evaluate(() => ['#sigInsK', '#sigInsV'].map(s => [...document.querySelectorAll(s + ' tbody tr.fi-row')].map(r => r.dataset.t)));
              const IJ = JSON.parse(fs.readFileSync(ROOT + 'output/insider.json', 'utf8'));
              ['P', 'S'].forEach((c, k) => { const a = {}; IJ.neueste.filter(r => r[5] === c && FI.firms.some(f => f.t === r[2] && inI(f, ind.id))).forEach(r => { a[r[2]] = (a[r[2]] || 0) + r[8]; });
                const soll2 = Object.entries(a).sort((x, y) => y[1] - x[1]).slice(0, 10).map(x => x[0]);
                if (ins[k].join() !== soll2.join()) errs.push(`Insider-${c === 'P' ? 'Käufe' : 'Verkäufe'} ${ind.n}: ${ins[k].slice(0, 3).join(',')} statt ${soll2.slice(0, 3).join(',')}`); });
            }
            if (sg.length !== 2 || sg[0].length !== soll || sg[1].length !== soll) errs.push(`Kaufen/Verkaufen ${ind.n}: ${sg.map(x => x.length).join('/')} Zeilen statt ${soll}`);
            else if (soll && (Math.round(best) !== sg[0][0] || sg[0].some((v, i) => i && v > sg[0][i - 1]) || sg[1].some((v, i) => i && v < sg[1][i - 1]))) errs.push(`Kaufen/Verkaufen ${ind.n}: Reihenfolge falsch`);
          }
        }
        if (SIGD) {   // Antippen einer Aktie der Kaufliste: Einordnung mit Begruendung
          const t0 = await p.evaluate(() => { const r = document.querySelector('#fiSig .sig-grid tr.fi-row'); return r ? r.dataset.t : null; });
          if (t0) {
            await p.click(`#fiSig tr.fi-row[data-t="${t0}"]`); await p.waitForTimeout(1200);
            const one = await p.evaluate(() => { const b = document.querySelector('#fiSigOne'); return { badge: (b.querySelector('.sig-badge') || {}).textContent || '', bars: b.querySelectorAll('.sig-bar').length, why: b.querySelectorAll('.sig-why li').length, t: document.querySelector('#fiSearch').value }; });
            if (one.t !== t0 || !/Kaufen|Halten|Verkaufen/.test(one.badge) || one.bars !== SIGD.gruppen.length || one.why < 3) errs.push(`Kaufen/Verkaufen: Begründung für ${t0} fehlt (${JSON.stringify(one)})`);
          }
          if (t0 && SIGD.hist && SIGD.hist[t0] && /[kvh]/.test(SIGD.hist[t0].z)) {   // Signal-Leiste im Chart "Fairer Wert"
            const sl = await p.evaluate(() => [document.querySelectorAll('#fi_fv svg rect[height="10"]').length, (document.querySelector('#fvSigNote') || {}).textContent || '']);
            if (!sl[0] || !sl[1].includes('Signal-Leiste')) errs.push(`Kaufen/Verkaufen: Signal-Leiste im Chart von ${t0} fehlt (${sl[0]} Felder)`);
          }
          const bt = await p.evaluate(() => document.querySelectorAll('#fiSig .sig-bt tbody tr').length);
          const RBd = SIGD.rueckblick;
          const sollBt = 1 + 3 + (RBd.branche ? 1 + Object.keys(RBd.branche).length : 0) + Object.keys(RBd.regeln).length + Object.keys(RBd.einzel).length + Object.keys(RBd.kombis).length
            + (RBd.modelle ? 1 + Object.keys(RBd.modelle).length : 0) + (RBd.lang ? 1 + Object.keys(RBd.lang.varianten).length : 0)
            + (RBd.wert && Object.keys(RBd.wert).length ? 1 + Object.keys(RBd.wert).length : 0)
            + (RBd.betrug && Object.keys(RBd.betrug).length ? 1 + Object.keys(RBd.betrug).length + (RBd.betrug_vergleich ? 3 : 0) : 0);
          if (bt !== sollBt) errs.push(`Kaufen/Verkaufen: Rückblick-Tabelle ${bt} statt ${sollBt} Zeilen`);
          // NEU5 Fama-French: Gruppen Faktormodell und Insider, Modelle im Rueckblick, Erklaerungsgrad, Faktormodell-Block je Aktie
          ['Faktormodell', 'Insider'].forEach(g => { if (!SIGD.gruppen.includes(g)) errs.push(`Kaufen/Verkaufen: Gruppe ${g} fehlt`); });
          if (!RBd.modelle || Object.keys(RBd.modelle).length !== 2) errs.push('Rückblick: Faktormodell / Gradient Boosting fehlt');
          if (!RBd.lang || !Object.values(RBd.lang.varianten).every(v => v.pruef && v.pruef.ls && v.pruef.ls.n >= 120)) errs.push('Rückblick ab 1990: Prüfphase fehlt oder unter 10 Jahren');
          const lg = RBd.lang ? Object.values(RBd.lang.varianten)[0].lern || {} : {};
          if (!lg.von || lg.von > '1996-01') errs.push(`Rückblick ab 1990: Lernphase beginnt erst ${lg.von}`);
          const FA = RBd.ff_aktien || {};
          if (!FA.jetzt || FA.n < 200 || !(FA.jetzt.capm < FA.jetzt.ff3 && FA.jetzt.ff3 <= FA.jetzt.ff5)) errs.push(`Fama-French Einzelaktien: R² unplausibel ${JSON.stringify(FA.jetzt || {})}`);
          const PT = RBd.ff_portfolios && RBd.ff_portfolios.groesse_bewertung && RBd.ff_portfolios.groesse_bewertung.gesamt;
          if (!PT || PT.von !== '1963-07' || !(PT.ff3.r2 > 0.85 && PT.capm.r2 < PT.ff3.r2)) errs.push(`Fama-French Testportfolios fehlen oder unplausibel (${PT ? PT.capm.r2 + '/' + PT.ff3.r2 : '-'})`);
          const ffd = await p.evaluate(() => { const d = [...document.querySelectorAll('#fiSig details summary')].find(s => /Wie viel erklären/.test(s.textContent)); return d ? d.parentElement.querySelectorAll('tbody tr').length : -1; });
          if (ffd < 10) errs.push(`Fama-French-Erklärung im Rückblick fehlt (${ffd} Zeilen)`);
          if (t0) {
            const ffb = await p.evaluate(() => { const s = [...document.querySelectorAll('#fiSigOne section')].find(x => /Fama-French-Faktormodell/.test(x.textContent)); if (!s) return null;
              const tabs = s.querySelectorAll('table'); return { txt: s.textContent, tabs: tabs.length, fak: tabs[2] ? tabs[2].querySelectorAll('tbody tr').length : 0 }; });
            const xf = SIGD.jetzt.firmen[t0].ff;
            if (!ffb) errs.push(`Faktormodell-Block für ${t0} fehlt`);
            else if (xf && (ffb.tabs < 3 || ffb.fak !== 7 || !ffb.txt.includes('Eigenkapitalkosten') || !ffb.txt.includes(String(Math.round(xf.r2[2])) + ' %'))) errs.push(`Faktormodell-Block ${t0} unvollständig (${ffb.tabs} Tabellen, ${ffb.fak} Faktorzeilen)`);
            // Wertschoepfung und Substanz: Aussagen, Jahrestabellen ohne NaN, Werte wie in der Datei
            const WV = SIGD.wert && SIGD.wert[t0];
            const wb = await p.evaluate(() => { const s = document.querySelector('#fiWert'); return s ? { txt: s.textContent, li: s.querySelectorAll('.wt-aus li').length, rows: [...s.querySelectorAll('table.wt-t tbody tr')].length, svg: s.querySelectorAll('svg rect').length } : null; });
            if (!SIGD.wert || Object.keys(SIGD.wert).length < 300) errs.push(`Wertschöpfung: nur ${SIGD.wert ? Object.keys(SIGD.wert).length : 0} Firmen mit Jahreswerten`);
            else if (!wb) errs.push(`Wertschöpfungs-Block für ${t0} fehlt`);
            else if (/NaN|undefined/.test(wb.txt) || wb.li < 2 || !/Tobins Q/.test(wb.txt) || !/Buchwert/.test(wb.txt)) errs.push(`Wertschöpfungs-Block ${t0} unvollständig (${wb.li} Aussagen)`);
            else if (WV && wb.rows < WV.j.length) errs.push(`Wertschöpfungs-Tabellen ${t0}: ${wb.rows} Zeilen für ${WV.j.length} Jahre`);
            else if (WV && WV.jetzt && WV.jetzt.px != null && WV.bv_ps.some(v => v != null) && WV.tbv_ps.some(v => v != null) && !/Wert-Treppe je Aktie/.test(wb.txt)) errs.push(`Wertschöpfungs-Block ${t0}: Wert-Treppe fehlt`);
            else if (!/Die vier Werte im Vergleich/.test(wb.txt) || !/Was steht im Buchwert/.test(wb.txt)) errs.push(`Wertschöpfungs-Block ${t0}: Erklärung Buch/Substanz/Liquidation/Q fehlt`);
            if (SIGD.rueckblick && (!SIGD.rueckblick.wert || Object.keys(SIGD.rueckblick.wert).length < 3)) errs.push('Rückblick Wertschöpfung (EVA, Q, Substanz, Liquidation) fehlt');
            // Diskontierungsmodelle: Block da, Rechner (JavaScript) ergibt dieselben Werte wie Python, "Mehr Risiko" senkt den Wert
            const BWd = SIGD.bew && SIGD.bew[t0];
            if (!SIGD.bew || Object.keys(SIGD.bew).length < 300) errs.push(`Diskontierungsmodelle: nur ${SIGD.bew ? Object.keys(SIGD.bew).length : 0} Firmen`);
            const lies = () => p.evaluate(() => { const s = document.querySelector('#fiBew'); if (!s) return null; const o = {};
              s.querySelectorAll('#bwOut tbody tr').forEach(r => { const b = r.cells[1] && r.cells[1].querySelector('b'); o[r.cells[0].textContent.trim()] = b ? +b.textContent.replace(/\./g, '').replace(',', '.') : null; });
              return { txt: s.textContent, o }; });
            const bw = await lies();
            if (!bw) errs.push(`Diskontierungs-Block für ${t0} fehlt`);
            else if (/NaN|undefined|Infinity/.test(bw.txt)) errs.push(`Diskontierungs-Block ${t0}: NaN/undefined im Text`);
            else if (BWd) {
              const art = BWd.ke.ff != null ? 'ff' : 'capm', F = BWd.fcff && BWd.fcff[art];
              const nah = (a, b) => a != null && b != null && Math.abs(a / b - 1) < 0.02;
              if (!/Invers-DCF/.test(bw.txt) || !/Schritt für Schritt/.test(bw.txt) || !/Was rechnen diese Modelle/.test(bw.txt) || (F && F.drei != null && !/Jahresplanung/.test(bw.txt)) || !/Marktrisikoprämie/.test(bw.txt)) errs.push(`Diskontierungs-Block ${t0}: Invers-DCF, WACC-Herleitung oder Erklärung fehlt`);
              if (F && F.drei != null && !nah(bw.o['FCFF dreiphasig'], F.drei)) errs.push(`Rechner ${t0}: dreiphasig ${bw.o['FCFF dreiphasig']} (JavaScript) statt ${F.drei} (Python)`);
              if (BWd.ri && BWd.ri[art] != null && !nah(bw.o['Residualgewinn'], BWd.ri[art])) errs.push(`Rechner ${t0}: Residualgewinn ${bw.o['Residualgewinn']} statt ${BWd.ri[art]}`);
              if (F && F.drei != null) {
                await p.click('#bwMehr'); const b2 = await lies();
                if (!(b2.o['FCFF dreiphasig'] < bw.o['FCFF dreiphasig'])) errs.push(`Rechner ${t0}: "Mehr Risiko" senkt den Wert nicht (${bw.o['FCFF dreiphasig']} → ${b2.o['FCFF dreiphasig']})`);
                await p.click('#bwReset');
              }
            }
            const BV = SIGD.rueckblick && SIGD.rueckblick.betrug_vergleich;
            if (SIGD.rueckblick && (!BV || !SIGD.rueckblick.betrug || Object.keys(SIGD.rueckblick.betrug).length < 2)) errs.push('Rückblick Bilanzqualität (Accruals, Dechow) fehlt');

            if (xf) {   // Zerlegung: tatsaechliche Ueberrendite = Summe der Faktorbeitraege + Alpha (Rundung 0,3 Pp)
              const sz = xf.z.reduce((a, b) => a + b, 0) + xf.a;
              if (Math.abs(sz - xf.ist) > 0.3) errs.push(`Faktormodell ${t0}: Zerlegung ${sz.toFixed(1)} ≠ Ist ${xf.ist}`);
            }
          }
          for (const k of ['sf', 'sm']) {   // Umschalter Rangfolge: Top 10 nach Faktormodell bzw. Gradient Boosting
            if (!SIGD.jetzt['n_' + k]) { errs.push(`Rangfolge ${k}: keine Werte`); continue; }
            await p.click(`#sigRang button[data-v="${k}"]`); await p.waitForTimeout(400);
            const v = await p.evaluate(() => [...document.querySelectorAll('#fiSig .sig-grid > div:not([id^="sigIns"]) table')].map(t => [...t.querySelectorAll('tbody tr')].map(r => [r.dataset.t, +r.cells[3].textContent.replace(/\./g, '').replace(',', '.')])));
            const top = v[0] || [];
            const idxNow = await p.evaluate(() => document.querySelector('#fiIdx').value);
            const elig = Object.entries(SIGD.jetzt.firmen).filter(([t, x]) => x[k] != null && FI.firms.some(f => f.t === t && inI(f, idxNow))).sort((a, b) => b[1][k] - a[1][k]);
            const best = elig[0];
            if (top.length !== Math.min(10, elig.length) || !best || Math.round(SIGD.jetzt.firmen[top[0][0]][k]) !== Math.round(best[1][k]) || top.some((r, i) => i && r[1] > top[i - 1][1])) errs.push(`Rangfolge ${k}: Top 10 falsch (${top.slice(0, 3).map(r => r[0]).join(',')} statt ${best ? best[0] : '-'})`);
          }
          await p.click('#sigRang button[data-v="s"]'); await p.waitForTimeout(300);
        }
        if (fs.existsSync(ROOT + 'output/firmen_us_index.json')) {   // alle US-Aktien (alle_us.py): neue Indizes und Stichprobe neuer Firmen
          const US = JSON.parse(fs.readFileSync(ROOT + 'output/firmen_us_index.json', 'utf8'));
          const altT = new Set(FI.firms.map(f => f.t)), neuF = US.firms.filter(f => !altT.has(f.t));
          if (neuF.length < 3000) errs.push(`Alle US-Aktien: nur ${neuF.length} weitere Firmen`);
          for (const ind of US.indices) {
            await p.selectOption('#fiIdx', ind.id); await p.waitForTimeout(500);
            const n = (US.mitglieder[ind.id] || []).length;
            const got = await p.evaluate(() => [document.querySelectorAll('#fiFairAll tr.fi-row').length, document.querySelectorAll('#fiTable tr.fi-row').length,
              document.querySelector('#fiTitle').textContent, (document.querySelector('#fiSig') || {}).textContent || '', document.querySelector('#fiStamp').textContent]);
            if (n !== ind.count || got[0] !== (n > 600 ? 500 : n) || got[1] !== (n > 600 ? 500 : n) || !got[2].includes(ind.n) || !got[4].startsWith(n + ' Firmen'))
              errs.push(`Index ${ind.n}: ${got[0]}/${got[1]} Zeilen, ${got[4].slice(0, 20)} (Datei ${ind.count}, Mitglieder ${n})`);
            if (ind.id === 'R2K' && (n < 1700 || n > 2050)) errs.push(`Russell 2000: ${n} Firmen zugeordnet`);
            if (ind.id === 'MID' && (n < 380 || n > 410)) errs.push(`S&P MidCap 400: ${n} Firmen zugeordnet`);
            if (ind.id === 'SML' && (n < 570 || n > 610)) errs.push(`S&P SmallCap 600: ${n} Firmen zugeordnet`);
            if (fs.existsSync(ROOT + 'output/aktien_signal_us.json')) {   // Top 10 Kaufen/Verkaufen aus der Einordnung aller US-Aktien
              await p.waitForFunction(() => document.querySelectorAll('#fiSig .sig-grid table').length >= 2, null, { timeout: 15000 }).catch(() => {});
              const SU = JSON.parse(fs.readFileSync(ROOT + 'output/aktien_signal_us.json', 'utf8')), mem = new Set(US.mitglieder[ind.id] || []);
              const mit = Object.entries(SU.jetzt.firmen).filter(([t]) => mem.has(t)).map(([, v]) => v.s).sort((a, b) => b - a);
              const sg = await p.evaluate(() => [...document.querySelectorAll('#fiSig .sig-grid > div:not([id^="sigIns"]) table')].map(t => [...t.querySelectorAll('tbody tr')].map(r => +r.cells[3].textContent.replace(/\./g, '').replace(',', '.'))));
              const soll = Math.min(10, mit.length);
              if (sg.length !== 2 || sg[0].length !== soll || sg[1].length !== soll) errs.push(`Kaufen/Verkaufen ${ind.n}: ${sg.map(x => x.length).join('/')} Zeilen statt ${soll}`);
              else if (soll && Math.round(mit[0]) !== sg[0][0]) errs.push(`Kaufen/Verkaufen ${ind.n}: bester Wert ${sg[0][0]} statt ${Math.round(mit[0])}`);
              if (!got[3].includes('allen heute gelisteten US-Aktien') && !(await p.evaluate(() => document.querySelector('#fiSig').textContent)).includes('allen heute gelisteten US-Aktien')) errs.push(`Index ${ind.n}: Hinweis zum Rückblick aller US-Aktien fehlt`);
            } else if (!got[3].includes('nicht verfügbar')) errs.push(`Index ${ind.n}: Hinweis zur fehlenden Kauf-/Verkaufs-Einordnung fehlt`);
          }
          // Stichprobe: groesste neue Firma mit Kennzahlen und eine kleine (Penny Stock unter 5 $), Kennzahlen + Kurschart
          const mit = neuF.filter(f => f.fy && f.mcap).sort((a, b) => b.mcap - a.mcap);
          const probe = [mit[0], mit.find(f => f.px && f.px < 5)].filter(Boolean);
          for (const f0 of probe) {
            await p.fill('#fiSearch', f0.t); await p.dispatchEvent('#fiSearch', 'change'); await p.waitForTimeout(1500);
            const r = await p.evaluate(() => ({ head: (document.querySelector('#fiHead') || {}).textContent || '', px: !!document.querySelector('#fi_px svg path[d^="M"]'),
              ivs: document.querySelectorAll('#fiIv button').length, charts: document.querySelectorAll('#fiCharts .chartbox[data-fi] svg path[d^="M"]').length,
              ins: (document.querySelector('#fiIns') || {}).textContent || '' }));
            if (!r.head.includes(f0.t)) errs.push(`Neue Firma ${f0.t}: Kopf fehlt`);
            if (!r.px || r.ivs < 4) errs.push(`Neue Firma ${f0.t}: Kurschart fehlt (${r.ivs} Zeiteinheiten)`);
            if (r.charts < 3) errs.push(`Neue Firma ${f0.t}: nur ${r.charts} Kennzahl-Grafiken mit Linien`);
            if (fs.existsSync(ROOT + 'output/insider_us.json') ? !r.ins.includes('Insider, letzte 12 Monate') : !r.ins.includes('nicht verfügbar')) errs.push(`Neue Firma ${f0.t}: Insider-Block fehlt (${r.ins.slice(0, 60)})`);
            const sig1 = await p.evaluate(() => ((document.querySelector('#fiSigOne') || {}).textContent || ''));
            if (fs.existsSync(ROOT + 'output/aktien_signal_us.json') && JSON.parse(fs.readFileSync(ROOT + 'output/aktien_signal_us.json', 'utf8')).jetzt.firmen[f0.t] && !/Kaufen|Halten|Verkaufen/.test(sig1)) errs.push(`Neue Firma ${f0.t}: Kauf-/Verkaufs-Einordnung fehlt`);
          }
          if (probe.length < 2) errs.push('Alle US-Aktien: keine Stichprobe (groß und unter 5 $) gefunden');
        }
        if (fs.existsSync(ROOT + 'output/firmen_eu_index.json')) {   // Europa (alle_eu.py): Indizes je Land, Stichprobe London und Zürich
          const EU = JSON.parse(fs.readFileSync(ROOT + 'output/firmen_eu_index.json', 'utf8'));
          if (EU.firms.length < 2000) errs.push(`Europa: nur ${EU.firms.length} Firmen`);
          const SE = fs.existsSync(ROOT + 'output/aktien_signal_eu.json') ? JSON.parse(fs.readFileSync(ROOT + 'output/aktien_signal_eu.json', 'utf8')) : null;
          for (const ind of EU.indices) {
            await p.selectOption('#fiIdx', ind.id); await p.waitForTimeout(400);
            if (SE) await p.waitForFunction(() => document.querySelectorAll('#fiSig .sig-grid table').length >= 2, null, { timeout: 15000 }).catch(() => {});
            const n = (EU.mitglieder[ind.id] || []).length;
            const got = await p.evaluate(() => [document.querySelectorAll('#fiFairAll tr.fi-row').length, document.querySelectorAll('#fiTable tr.fi-row').length,
              document.querySelector('#fiTitle').textContent, document.querySelector('#fiStamp').textContent, document.querySelectorAll('#fiSig .sig-grid table').length]);
            if (n !== ind.count || got[0] !== (n > 600 ? 500 : n) || got[1] !== (n > 600 ? 500 : n) || !got[2].includes(ind.n) || !got[3].startsWith(n + ' Firmen'))
              errs.push(`Index ${ind.n}: ${got[0]}/${got[1]} Zeilen, ${got[3].slice(0, 20)} (Datei ${ind.count}, Mitglieder ${n})`);
            if (SE && got[4] < 2) errs.push(`Index ${ind.n}: Top 10 Kaufen/Verkaufen fehlt`);
          }
          if (SE && SE.momentum) {   // Momentum Europa (seit 30.12.2026): eigener Knopf, Kaufliste, Rueckblick, Firmenansicht
            const gross = [...EU.indices].sort((a, b) => b.count - a.count)[0];
            await p.selectOption('#fiIdx', gross.id); await p.waitForTimeout(400);
            await p.waitForSelector('#sigRang button[data-v="mo"]', { timeout: 15000 }).catch(() => {});
            if (!(await p.$('#sigRang button[data-v="mo"]'))) errs.push('Europa: Knopf Momentum fehlt');
            else {
              const ueber0 = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);   // Ueberstand vorher: die neue Ansicht darf ihn nicht vergroessern
              await p.click('#sigRang button[data-v="mo"]'); await p.waitForTimeout(400);
              const m = await p.evaluate(() => { const t = document.querySelectorAll('#fiSig .sig-grid table');
                return { kauf: t[0] ? [...t[0].querySelectorAll('tr.fi-row')].map(r => r.dataset.t) : [], txt: (document.querySelector('#fiSig') || {}).textContent || '',
                  zeilen: document.querySelectorAll('#fiSig .sig-bt tbody tr').length }; });
              const J = SE.jetzt.firmen;
              if (m.kauf.length < 10) errs.push(`Europa Momentum: nur ${m.kauf.length} Firmen in Top 10 Kaufen`);
              if (m.kauf.some(t => !J[t] || !(J[t].mo_k >= 1))) errs.push('Europa Momentum: Top 10 Kaufen nicht aus der Kaufliste');
              if (!m.txt.includes('Rückblick dieser Regel') || !m.txt.includes('Survivorship') || m.zeilen !== Object.keys(SE.momentum.test).length)
                errs.push(`Europa Momentum: Rückblick unvollständig (${m.zeilen} Zeilen)`);
              if (SE.momentum.french && !m.txt.includes('Kenneth French')) errs.push('Europa Momentum: Gegenprobe French fehlt');
              const ueber = await p.evaluate(() => [document.documentElement.scrollWidth - window.innerWidth,
                [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > window.innerWidth + 1 && !e.closest('.sig-bt, .tw, [style*="overflow"]')).slice(0, 3).map(e => `${e.tagName}#${e.id}.${e.className}`).join(' ')]);
              if (ueber[0] > ueber0 + 1) errs.push(`Europa Momentum: Seite ${ueber[0]} px breiter als der Bildschirm, vorher ${ueber0} px (${ueber[1]})`);
              else if (ueber0 > 1) console.log(`HINWEIS ${name}: Europa-Ansicht schon vor Momentum ${ueber0} px breiter als der Bildschirm (${ueber[1]})`);
              if (m.kauf[0]) {
                await p.click(`#fiSig tr.fi-row[data-t="${m.kauf[0]}"]`); await p.waitForTimeout(1200);
                const one = await p.evaluate(() => (document.querySelector('#fiSigOne') || {}).textContent || '');
                if (!one.includes('in der Momentum-Kaufliste')) errs.push(`Europa Momentum ${m.kauf[0]}: Hinweis in der Firmenansicht fehlt`);
              }
              await p.click('#sigRang button[data-v="s"]'); await p.waitForTimeout(300);   // Standard wieder herstellen
              const std = await p.evaluate(() => (document.querySelector('#fiSig') || {}).textContent || '');
              if (std.includes('Rückblick dieser Regel')) errs.push('Europa: Standard-Rangfolge zeigt noch den Momentum-Text');
            }
          }
          const mitK = EU.firms.filter(f => f.fy && f.mcap);
          const probe = [mitK.filter(f => /\.L$/.test(f.t)).sort((a, b) => b.mcap - a.mcap)[0], mitK.filter(f => /\.SW$/.test(f.t)).sort((a, b) => b.mcap - a.mcap)[0]].filter(Boolean);
          for (const f0 of probe) {
            await p.fill('#fiSearch', f0.t); await p.dispatchEvent('#fiSearch', 'change'); await p.waitForTimeout(1500);
            const r = await p.evaluate(() => ({ head: (document.querySelector('#fiHead') || {}).textContent || '', px: !!document.querySelector('#fi_px svg path[d^="M"]'),
              cur: (document.querySelector('#fiPrice') || {}).textContent || '', charts: document.querySelectorAll('#fiCharts .chartbox[data-fi] svg path[d^="M"]').length,
              ins: (document.querySelector('#fiIns') || {}).textContent || '' }));
            if (!r.head.includes(f0.t)) errs.push(`Europa ${f0.t}: Kopf fehlt`);
            if (!r.px) errs.push(`Europa ${f0.t}: Kurschart fehlt`);
            if (/\.L$/.test(f0.t) && !r.cur.includes('Pence')) errs.push(`Europa ${f0.t}: Kurswährung Pence fehlt`);
            if (r.charts < 3) errs.push(`Europa ${f0.t}: nur ${r.charts} Kennzahl-Grafiken mit Linien`);
            if (!r.ins.includes('nur für US-Börsen')) errs.push(`Europa ${f0.t}: Insider-Hinweis fehlt`);
          }
          if (probe.length < 2) errs.push('Europa: keine Stichprobe (London und Zürich) gefunden');
        }
        if ((FI.indices || []).length) { await p.selectOption('#fiIdx', 'SPX'); await p.waitForTimeout(300); }
        if (fvc[1] < nFirms / 2) errs.push(`Fairer Wert: nur ${fvc[1]} Einordnungen`);
        if (!fvc[2] || fvc[3] !== 4) errs.push('Fairer Wert: Band-Chart oder Karten fehlen');
        // Piotroski F-Score: Feld im Kopf der Firma und Tabelle der 9 Fragen (Punkte + nicht gemeldete = 9)
        const fsc = await p.evaluate(() => [document.querySelectorAll('#fiFs .fs-tab tbody tr').length, document.querySelectorAll('#fiFs .fs-pt').length,
          document.querySelectorAll('#fiFs .fs-tab td:last-child > span.dim').length, !!document.querySelector('#fiFs .fs-tab'), [...document.querySelectorAll('#fiHead .pill')].some(x => x.textContent.startsWith('F-Score'))]);
        const nFs = JSON.parse(fs.readFileSync(ROOT + 'output/firmen_index.json', 'utf8')).firms.filter(f => f.fs).length;
        if (nFs < nFirms * 0.8) errs.push(`F-Score: nur ${nFs} von ${nFirms} Firmen mit Wert`);
        if (fsc[3] && (fsc[0] !== 12 || fsc[1] + fsc[2] !== 9 || !fsc[4])) errs.push(`F-Score: Fragentabelle oder Feld unvollständig (${fsc[0]} Zeilen, ${fsc[1]}+${fsc[2]} Fragen)`);
        // Altman Z-Score: Feld im Kopf der Firma und Tabelle der 5 Kennzahlen + Summe; Wert = Summe der Beitraege
        const azc = await p.evaluate(() => [document.querySelectorAll('#fiAz .az-tab tbody tr').length, !!document.querySelector('#fiAz .az-tab'),
          [...document.querySelectorAll('#fiHead .pill')].some(x => x.textContent.startsWith('Z-Score'))]);
        const nAz = JSON.parse(fs.readFileSync(ROOT + 'output/firmen_index.json', 'utf8')).firms.filter(f => f.az).length;
        if (nAz < nFirms * 0.7) errs.push(`Z-Score: nur ${nAz} von ${nFirms} Firmen mit Wert`);
        if (azc[1] && (azc[0] !== 6 || !azc[2])) errs.push(`Z-Score: Tabelle oder Feld unvollständig (${azc[0]} Zeilen)`);
        // Beneish M-Score: Feld im Kopf der Firma und Tabelle der 8 Kennzahlen + Konstante + Summe
        const msc = await p.evaluate(() => [document.querySelectorAll('#fiMs .ms-tab tbody tr').length, !!document.querySelector('#fiMs .ms-tab'),
          [...document.querySelectorAll('#fiHead .pill')].some(x => x.textContent.startsWith('M-Score'))]);
        const nMs = JSON.parse(fs.readFileSync(ROOT + 'output/firmen_index.json', 'utf8')).firms.filter(f => f.ms).length;
        if (nMs < nFirms * 0.7) errs.push(`M-Score: nur ${nMs} von ${nFirms} Firmen mit Wert`);
        if (msc[1] && (msc[0] !== 10 || !msc[2])) errs.push(`M-Score: Tabelle oder Feld unvollständig (${msc[0]} Zeilen)`);
        await p.click('#fvMeth button[data-v="gz"]'); await p.waitForTimeout(300);
        if (!(await p.evaluate(() => document.querySelector('#fiFair .fv-card[data-v="gz"]').getAttribute('aria-pressed') === 'true'))) errs.push('Fairer Wert: Methodenwahl wirkt nicht auf die Firma');
        await p.click('#fvMeth button[data-v="kgv"]'); await p.waitForTimeout(300);
        // Audit 2: "aktuell" nur mit heutigem Wert und Status ok; ohne heutigen Wert nie "aktuell" (Stichprobe)
        if (name === 'Desktop') {
          const idx = JSON.parse(fs.readFileSync(ROOT + 'output/firmen_index.json', 'utf8'));
          const kind = Object.fromEntries(idx.metrics.map(m => [m.id, m.kind]));
          for (const t of ['VRSN', 'GM', 'DVN', 'BRK.B', 'V', 'AAPL', 'TKO']) {
            const f0 = idx.firms.find(x => x.t === t); if (!f0) continue;
            const rec = JSON.parse(fs.readFileSync(ROOT + `output/firmen/${f0.c}.json`, 'utf8')).firms.find(x => x.t === t);
            await p.fill('#fiSearch', t); await p.dispatchEvent('#fiSearch', 'change'); await p.waitForTimeout(700);
            const labs = await p.evaluate(() => Object.fromEntries([...document.querySelectorAll('#fiCharts section[data-k]')].map(s => [s.dataset.k, (s.querySelector('.fi-st') || {}).textContent || ''])));
            if (t === 'AAPL') {   // Bilanzqualitaet: Accruals nach Sloan und Dechow F-Score als Kennzahl-Charts mit Linie
              const bq = await p.evaluate(() => ['acc', 'dscore'].map(k => !!document.querySelector(`#fiCharts section[data-k="${k}"] svg path[d^="M"]`)));
              if (bq.includes(false)) errs.push(`Kennzahl-Charts Accruals/Dechow fehlen für AAPL (${bq})`);
            }
            for (const [k, txt] of Object.entries(labs)) {
              if (kind[k] === 'jahr') continue;
              const now = rec.now && rec.now[k] != null, mt = rec.meta && rec.meta[k], ok = now && (!mt || mt.st === 'ok');
              if (txt.startsWith('aktuell') && !ok) errs.push(`Unternehmen ${t}/${k}: "aktuell" ohne gültigen heutigen Wert`);
              if (ok && !txt.startsWith('aktuell')) errs.push(`Unternehmen ${t}/${k}: heutiger Wert nicht als aktuell gezeigt`);
              if (!now && mt && mt.st !== 'ok' && !txt.startsWith(mt.st)) errs.push(`Unternehmen ${t}/${k}: Status "${mt.st}" fehlt (${txt})`);
            }
          }
          // Heimatboersen: Kurschart in Heimatwaehrung mit eigener Zeitachse (Europa, Tokio, Hongkong), Kennzahlen vorhanden
          for (const [t, cur] of [['SIE.DE', '€'], ['7203.T', '¥'], ['0700.HK', 'HK$']]) {
            if (!idx.firms.find(x => x.t === t)) { errs.push(`Unternehmen ${t}: fehlt in der Liste`); continue; }
            await p.fill('#fiSearch', t); await p.dispatchEvent('#fiSearch', 'change'); await p.waitForTimeout(900);
            const r = await p.evaluate(() => ({ px: !!document.querySelector('#fi_px svg path[d^="M"]'), head: (document.querySelector('#fiPxHead') || {}).textContent || '',
              ivs: document.querySelectorAll('#fiIv button').length, charts: document.querySelectorAll('#fiCharts .chartbox[data-fi] svg path[d^="M"]').length }));
            if (!r.px || !r.head.includes(cur)) errs.push(`Unternehmen ${t}: Kurschart fehlt oder nicht in ${cur} (${r.head.slice(0, 40)})`);
            if (r.ivs < 5) errs.push(`Unternehmen ${t}: nur ${r.ivs} Zeiteinheiten im Kurschart`);
            if (r.charts < 5) errs.push(`Unternehmen ${t}: nur ${r.charts} Kennzahl-Grafiken mit Linien`);
            for (const iv of ['1h', '1D']) {
              if (!(await p.$(`#fiIv button[data-v="${iv}"]`))) { errs.push(`Unternehmen ${t}: Zeiteinheit ${iv} fehlt`); continue; }
              await p.click(`#fiIv button[data-v="${iv}"]`); await p.waitForTimeout(250);
              if (!(await p.evaluate(() => !!document.querySelector('#fi_px svg path[d^="M"]')))) errs.push(`Unternehmen ${t}: Kurschart ${iv} leer`);
            }
          }
          await p.click('#fiIv button[data-v="1D"]').catch(() => {});
        }
      }
      if (tab === 'insider') {
        // Insider & Superinvestoren: Ranglisten, Depot, Monatslisten, neueste Meldungen; Zahlen wie in den Dateien
        const IN = JSON.parse(fs.readFileSync(ROOT + 'output/insider.json', 'utf8')), SI = JSON.parse(fs.readFileSync(ROOT + 'output/superinvestoren.json', 'utf8'));
        const c = await p.evaluate(() => ({ grids: [...document.querySelectorAll('#inView .sig-grid')].map(g => g.querySelectorAll('tbody tr').length),
          pos: document.querySelectorAll('#siPos tbody tr').length, list: document.querySelectorAll('#inList tbody tr').length,
          art: !document.querySelector('#fiArtBar') || document.querySelector('#fiArtBar').offsetParent === null }));
        if (c.grids.length !== 2) errs.push(`Insider: ${c.grids.length} Ranglisten-Blöcke statt 2`);
        else if (c.grids[0] < 3 * Math.min(20, SI.kaeufe.length, SI.verkaeufe.length, SI.meist.length)) errs.push(`Insider: 13F-Ranglisten unvollständig (${c.grids[0]} Zeilen)`);
        const m0 = SI.manager.find(m => m.id === 'berkshire') || SI.manager[0];
        if (c.pos !== m0.pos.length) errs.push(`Insider: Depot ${m0.person} zeigt ${c.pos} statt ${m0.pos.length} Positionen`);
        if (c.list !== Math.min(100, IN.neueste.length) + 1) errs.push(`Insider: Liste zeigt ${c.list - 1} Meldungen`);
        if (!c.art) errs.push('Insider: Umschalter Unternehmen/Anleihen sichtbar');
        if (SI.manager.length < 40) errs.push(`Insider: nur ${SI.manager.length} Superinvestoren`);
        await p.click('#inF button[data-v="P"]'); await p.waitForTimeout(150);
        const nP = await p.evaluate(() => [...document.querySelectorAll('#inList tbody tr')].filter(r => r.textContent.includes('Verkauf')).length);
        if (nP) errs.push('Insider: Filter "Käufe" zeigt Verkäufe');
        await p.fill('#inQ', 'AAPL'); await p.waitForTimeout(800);
        if (!(await p.evaluate(() => /Letzte 12 Monate/.test(document.querySelector('#inFirma').textContent)))) errs.push('Insider: Firmenansicht (AAPL) fehlt');
        const last = IN.monate[IN.monate.length - 1].monat;
        await p.click(`#inMon button[data-v="${last}"]`); await p.waitForTimeout(150);
        const t1 = await p.evaluate(() => (document.querySelector('#inTop tbody tr td:nth-child(2)') || {}).textContent);
        const soll = (IN.monate[IN.monate.length - 1].kauf[0] || [])[0];
        if (soll && t1 !== soll) errs.push(`Insider: Monat ${last} größter Kauf ${t1} statt ${soll}`);
        if (await p.evaluate(() => document.documentElement.scrollWidth) > vp.width + 1) errs.push('Insider: Seite breiter als der Bildschirm nach Bedienung');
      }
      if (tab === 'sentiment') {
        // Sentiment Overall: Ring, je Quelle ein Balken, Gesamtchart, Einzelcharts, Backtest-Tabelle; Werte wie in der Datei
        const S = JSON.parse(fs.readFileSync(ROOT + 'output/sentiment.json', 'utf8'));
        const sc = await p.evaluate(() => ({ ring: document.querySelectorAll('#seRing path').length, bars: document.querySelectorAll('#seBars .se-bar').length,
          small: document.querySelectorAll('#seSmall .se-card svg').length, main: !!document.querySelector('#seMain svg'),
          bt: document.querySelectorAll('#seBt tbody tr').length, big: (document.querySelector('#seHead .se-big') || {}).textContent }));
        if (!sc.ring) errs.push('Sentiment: Ring-Diagramm fehlt');
        if (sc.bars !== S.sources.length || sc.small !== S.sources.length) errs.push(`Sentiment: ${sc.bars} Balken / ${sc.small} Einzelcharts für ${S.sources.length} Quellen`);
        if (!sc.main) errs.push('Sentiment: Gesamtchart fehlt');
        if (sc.bt < 6) errs.push(`Sentiment: Backtest-Tabelle mit nur ${sc.bt} Zeilen`);
        if (sc.big !== String(Math.round(S.now.score))) errs.push(`Sentiment: Kopfwert ${sc.big} statt ${Math.round(S.now.score)}`);
        if (S.sources.filter(s => s.in_consensus).length < 4) errs.push('Sentiment: weniger als 4 Quellen im Gesamtwert');
        await p.click('#sePer button[data-v="max"]'); await p.waitForTimeout(200);
        await p.click('#seH button[data-v="26"]'); await p.waitForTimeout(200);
        if (!(await p.evaluate(() => /26 Wochen/.test(document.querySelector('#seBtNote').textContent)))) errs.push('Sentiment: Horizont-Wahl wirkt nicht');
      }
      if (tab === 'krypto') {
        // Krypto: Konsens-Chart, Ring, sechs Grafen, Backtest; Kopfzahl wie in der Datei
        const KI = fs.existsSync(ROOT + 'output/krypto/index.json') ? JSON.parse(fs.readFileSync(ROOT + 'output/krypto/index.json', 'utf8')).assets : [{ id: 'btc' }];
        // jede Krypto der Liste einmal waehlen (Desktop), auf dem Handy nur die erste
        const iR = KI.findIndex(a => a.gruppe === 'rohstoffe');   // Handy: erste Krypto und erster Rohstoff
        for (const [ai, A] of KI.entries()) {
        if (ai > 0 && name !== 'Desktop' && ai !== iR) continue;
        const grp = A.gruppe || 'krypto';
        const cur = await p.evaluate(() => { const b = document.querySelector('#krGrp button[aria-pressed="true"]'); return b ? b.dataset.v : 'krypto'; });
        if (grp !== cur) { await p.click(`#krGrp button[data-v="${grp}"]`); await p.waitForFunction(g => document.querySelector(`#krGrp button[data-v="${g}"]`)?.getAttribute('aria-pressed') === 'true' && document.querySelector('#krC_kons svg'), grp, { timeout: 10000 }).catch(() => errs.push(`Krypto/Rohstoffe: Umschalten auf ${grp} wirkt nicht`)); await p.waitForTimeout(300); }
        if (ai > 0 && (await p.evaluate(() => document.querySelector('#krAsset').value)) !== A.id) { await p.selectOption('#krAsset', A.id); await p.waitForFunction(id => document.querySelector('#krAsset') && document.querySelector('#krAsset').value === id && document.querySelector('#krC_kons svg'), A.id, { timeout: 10000 }).catch(() => errs.push(`Krypto ${A.id}: Auswahl laedt nicht`)); await p.waitForTimeout(300); }
        const K = JSON.parse(fs.readFileSync(ROOT + `output/krypto/${fs.existsSync(ROOT + 'output/krypto/index.json') ? A.id : 'bitcoin'}.json`, 'utf8'));
        const kc = await p.evaluate(() => ({ kons: document.querySelectorAll('#krC_kons svg path').length, ring: document.querySelectorAll('#krDonut circle').length,
          six: [...document.querySelectorAll('.kr-g2 .kr-fig svg')].length, bt: document.querySelectorAll('.kr-bt tbody tr').length,
          h: (document.querySelector('.kr-h') || {}).textContent || '' }));
        if (PROF) {   // Kurzinfo je Krypto/Rohstoff
          const soll = (PROF[A.gruppe === 'rohstoffe' ? 'rohstoffe' : 'krypto'] || {})[A.id];
          if (!soll) errs.push(`Krypto/Rohstoffe ${A.id}: kein Erklärungstext in info_texte.json`);
          else { await p.waitForTimeout(200); const ki = await p.evaluate(() => (document.querySelector('#krInfo') || {}).textContent || '');
            if (!ki.includes(soll.text.slice(0, 40))) errs.push(`Krypto/Rohstoffe ${A.id}: Kurzinfo wird nicht angezeigt`); }
        }
        const nb = K.n[K.n.length - 1];
        if (!kc.kons) errs.push(`Krypto ${A.id}: Konsens-Chart fehlt`);
        const nz = await p.evaluate(() => document.querySelectorAll('.kr-g3 .kr-fig svg path').length);
        if (nz < (K.zusatz || []).length) errs.push(`Krypto ${A.id}: ${nz} Zusatzgrafen für ${(K.zusatz || []).length} Reihen`);
        if (!kc.ring) errs.push(`Krypto ${A.id}: Ring fehlt`);
        if (kc.six !== 6) errs.push(`Krypto ${A.id}: ${kc.six} statt 6 Einzelgrafen`);
        if (kc.bt !== 8) errs.push(`Krypto ${A.id}: Backtest-Tabelle mit ${kc.bt} statt 8 Zeilen`);
        if (!kc.h.includes(`${nb} von 6`)) errs.push(`Krypto ${A.id}: Kopfzeile "${kc.h}" passt nicht zu ${nb} von 6`);
        const txt = await p.evaluate(() => document.querySelector('#krView').textContent);
        if (grp === 'rohstoffe' && (!txt.includes('vorderster Future') || txt.includes('Crypto Fear & Greed (') || !txt.trim().startsWith('Rohstoffe'))) errs.push(`Rohstoff ${A.id}: Texte passen nicht zum Rohstoff`);
        if (grp === 'krypto' && !txt.includes('Crypto Fear & Greed (')) errs.push(`Krypto ${A.id}: Fear & Greed fehlt`);
        if (A.id === 'gold' || (name !== 'Desktop' && ai === iR)) {   // "Ins Portfolio" schreibt das Yahoo-Symbol
          await p.click('#krPf'); await p.waitForTimeout(100);
          const st = await p.evaluate(() => JSON.parse(localStorage.getItem('mlc_pf') || '{}'));
          if (!(st.sel || []).some(x => x.t === K.yahoo)) errs.push(`Rohstoff ${A.id}: "Ins Portfolio" speichert nichts`);
          await p.click('#krPf');
        }
        await p.click('#krRange button[data-v="0"]'); await p.waitForTimeout(200);
        if (!(await p.evaluate(() => document.querySelector('#krRange button[data-v="0"]').getAttribute('aria-pressed') === 'true'))) errs.push(`Krypto ${A.id}: Zeitraum-Wahl wirkt nicht`);
        if ((K.zusatz || []).length) {
          await p.click('#krZRange button[data-v="1"]'); await p.waitForTimeout(200);
          if (!(await p.evaluate(() => document.querySelector('#krZRange button[data-v="1"]').getAttribute('aria-pressed') === 'true'))) errs.push(`Krypto ${A.id}: Zeitraum Zusatzdaten wirkt nicht`);
          const nz1 = await p.evaluate(() => document.querySelectorAll('.kr-g3 .kr-fig svg path').length);
          if (nz1 < K.zusatz.length) errs.push(`Krypto ${A.id}: Zusatzgrafen bei 1 Monat leer`);
          await p.click('#krZRange button[data-v="0"]'); await p.waitForTimeout(150);
        }
                }
      }
      if (tab === 'portfolio') {  // leere Auswahl -> Hinweis; "Groesste 10" -> alle Teile mit Grafiken; Suche fuegt Aktien anderer Indizes hinzu
        const ev = q => p.evaluate(q);
        if (!(await ev(() => document.querySelector('#pfOut').textContent)).includes('Noch keine Aktie gewählt')) errs.push('Portfolio: Hinweis bei leerer Auswahl fehlt');
        await p.click('#pfTop10'); await p.waitForTimeout(2500);
        const r = await ev(() => ({ cards: document.querySelectorAll('#pfOut .pf-card').length, sel: document.querySelectorAll('#pfSel tbody tr').length,
          rows: document.querySelectorAll('#pfOut .pf-tbl')[0]?.querySelectorAll('tbody tr').length || 0, dots: document.querySelectorAll('#pfDots circle').length,
          sec: document.querySelectorAll('#pfSec rect').length, sim: document.querySelectorAll('#pfSim svg path[d^="M"]').length,
          bt: document.querySelectorAll('#pfBt svg path[d^="M"]').length, warn: (document.querySelector('#pfBtBox .pf-warn') || {}).textContent || '',
          simTxt: document.querySelector('#pfSimBox').textContent, st: JSON.parse(localStorage.getItem('mlc_pf') || '{}') }));
        if (r.sel !== 10 || (r.st.sel || []).length !== 10) errs.push(`Portfolio: ${r.sel} statt 10 Aktien übernommen`);
        if (r.cards !== 8) errs.push(`Portfolio: ${r.cards} statt 8 Prüfkarten`);
        if (r.rows !== 10) errs.push(`Portfolio: Gewichtstabelle mit ${r.rows} statt 10 Zeilen`);
        if (r.dots < 40) errs.push(`Portfolio: Punktgrafik mit ${r.dots} Punkten`);
        if (r.sec < 3) errs.push('Portfolio: Sektorgrafik leer');
        if (r.sim < 6) errs.push(`Portfolio: Simulation mit ${r.sim} statt 6 Linien (${r.simTxt.slice(0, 120)})`);
        if (r.bt < 4) errs.push(`Portfolio: Rückblick mit ${r.bt} Linien`);
        const rr = await ev(() => [document.querySelectorAll('#pfRr .pf-pt').length, document.querySelectorAll('#pfHist rect').length, !!document.querySelector('#pfHist path')]);
        if (rr[0] < 15 || rr[1] < 5 || !rr[2]) errs.push(`Portfolio: Rendite-Risiko (${rr[0]} Punkte) oder Häufigkeit (${rr[1]} Balken) fehlt`);
        await p.locator('#pfRr .pf-pt').first().click({ force: true }); await p.waitForTimeout(150);
        if (!(await ev(() => document.querySelector('#pfRrInfo').textContent)).includes('Risiko')) errs.push('Portfolio: Antippen eines Punkts zeigt nichts');
        // Zinslinie, Effizienzlinie mit MVP und Tangente, Markowitz-Test gegen 1/N, Wertpapierlinie mit Test seit 1990
        await p.waitForTimeout(3000);
        const mv = await ev(() => ({ path: [...document.querySelectorAll('#pfRr svg path')].length, m: [...document.querySelectorAll('#pfRr svg text')].filter(t => /^(MVP|Tangente)$/.test(t.textContent)).length,
          zins: [...document.querySelectorAll('#pfRr svg text')].some(t => /^Zins \d/.test(t.textContent)), txt: document.querySelector('#pfRrMv').textContent,
          bt: document.querySelectorAll('#pfMvBt tbody tr').length, btTxt: document.querySelector('#pfMvBt').textContent,
          sml: document.querySelectorAll('#pfSml .pf-sp').length, smlTxt: document.querySelector('#pfSmlTxt').textContent,
          wpl: document.querySelectorAll('#pfWpl tbody tr').length, wplTxt: document.querySelector('#pfWpl').textContent }));
        if (mv.path < 1 || mv.m !== 2) errs.push(`Portfolio: Effizienzlinie (${mv.path} Kurven, ${mv.m} von 2 Marken MVP/Tangente)`);
        if (!mv.zins || !/Sharpe Ratio = \(Rendite − Zins\)/.test(mv.txt) || /Zinsreihe fehlt/.test(mv.txt)) errs.push('Portfolio: Zinslinie / Sharpe mit Zins fehlt');
        if (mv.bt !== 4 || !/DeMiguel/.test(mv.btTxt) || /NaN|undefined/.test(mv.btTxt)) errs.push(`Portfolio: Markowitz-Test mit ${mv.bt} statt 4 Zeilen (${mv.btTxt.slice(0, 120)})`);
        if (mv.sml !== 10 || !/Alpha/.test(mv.smlTxt) || /NaN|undefined/.test(mv.smlTxt)) errs.push(`Portfolio: Wertpapierlinie mit ${mv.sml} statt 10 Punkten`);
        if (mv.wpl < 3 || !/Frazzini/.test(mv.wplTxt) || /NaN|undefined/.test(mv.wplTxt)) errs.push(`Portfolio: Test der Wertpapierlinie seit 1990 fehlt (${mv.wpl} Zeilen)`);
        await p.locator('#pfSml .pf-sp').first().click({ force: true }); await p.waitForTimeout(150);
        if (!(await ev(() => document.querySelector('#pfSmlInfo').textContent)).includes('Beta')) errs.push('Portfolio: Antippen in der Wertpapierlinie zeigt nichts');
        if (!r.warn.includes('Backtest-Illusion') || !r.warn.includes('Überlebende')) errs.push('Portfolio: Warnhinweis Rückblick fehlt');
        await p.fill('#pfSearch', 'SAP'); await p.click('#pfAdd'); await p.fill('#pfSearch', '7203.T'); await p.press('#pfSearch', 'Enter'); await p.waitForTimeout(2000);
        const c2 = await ev(() => [document.querySelectorAll('#pfSel tbody tr').length, [...document.querySelectorAll('#pfOut .pf-card')].find(x => x.textContent.startsWith('Länder'))?.textContent || '']);
        if (c2[0] !== 12 || !/3 Länder/.test(c2[1])) errs.push(`Portfolio: Suche/Länder falsch (${c2[0]} Aktien, "${c2[1].slice(0, 60)}")`);
        await p.click('#pfSimD button[data-v="gew"]'); await p.waitForTimeout(1500);
        if ((await ev(() => document.querySelectorAll('#pfSim svg path[d^="M"]').length)) < 6) errs.push('Portfolio: Simulation mit Gewinnen leer');
        await p.click('#pfRef button[data-v="div"]'); await p.waitForTimeout(1500);
        if ((await ev(() => document.querySelector('#pfRef button[data-v="div"]').getAttribute('aria-pressed'))) !== 'true') errs.push('Portfolio: Bezug λ* Dividenden wirkt nicht');
        if (await p.locator('#pfSim svg').count()) {
          const bb = await p.locator('#pfSim svg').boundingBox();
          await p.locator('#pfSim svg').hover({ position: { x: bb.width * 0.4, y: bb.height / 2 } }); await p.waitForTimeout(150);
          if (await ev(() => document.querySelector('#pfSim .tip').hidden)) errs.push('Portfolio: Tooltip der Simulation fehlt');
        } else errs.push('Portfolio: Simulation fehlt');
        // Krypto und Rohstoffe: eigene Liste, Kennzahlen, lambda* 0 %, Simulation und Rueckblick laufen weiter
        if (fs.existsSync(ROOT + 'output/krypto/index.json') && JSON.parse(fs.readFileSync(ROOT + 'output/krypto/index.json', 'utf8')).assets.some(a => a.gruppe === 'rohstoffe')) {
          await p.selectOption('#pfIdx', 'ROH'); await p.waitForTimeout(300);
          const nR = await ev(() => document.querySelectorAll('#pfTable tbody tr').length);
          if (nR !== 23) errs.push(`Portfolio: Rohstoff-Liste mit ${nR} statt 23 Einträgen`);
          await ev(() => document.querySelector('#pfTable tr[data-t="GC=F"]').click()); await p.waitForTimeout(300);
          await p.fill('#pfSearch', 'Bitcoin'); await p.click('#pfAdd'); await p.waitForTimeout(3000);
          const x = await ev(() => { const pan = [...document.querySelectorAll('#pfOut .panel')].find(e => e.textContent.startsWith('Krypto, Rohstoffe und Anleihen: Kennzahlen'));
            const wt = [...document.querySelectorAll('#pfOut .pf-tbl')][0], row = t => [...wt.querySelectorAll('tbody tr')].find(r => r.cells[0].textContent === t);
            return { sel: document.querySelectorAll('#pfSel tbody tr').length, rows: pan ? pan.querySelectorAll('tbody tr').length : 0, kons: pan ? pan.textContent.includes('von 6') : false,
              lam: row('BTC-USD') ? row('BTC-USD').cells[8].textContent : '', card: [...document.querySelectorAll('#pfOut .pf-card')].find(c => c.textContent.startsWith('Anlageklassen'))?.textContent || '',
              sim: document.querySelectorAll('#pfSim svg path[d^="M"]').length, bt: document.querySelectorAll('#pfBt svg path[d^="M"]').length, btTxt: document.querySelector('#pfBtBox').textContent.slice(0, 120),
              pts: [...document.querySelectorAll('#pfRr .pf-pt')].length }; });
          if (x.sel !== 14 || x.rows !== 2 || !x.kons) errs.push(`Portfolio: Krypto/Rohstoffe nicht übernommen (${x.sel} Werte, ${x.rows} Kennzahl-Zeilen)`);
          if (!/^0,0\s?%/.test(x.lam)) errs.push(`Portfolio: λ* für Bitcoin "${x.lam}" statt 0 %`);
          if (!x.card.includes('Krypto') || !x.card.includes('Rohstoffe')) errs.push('Portfolio: Karte Anlageklassen fehlt');
          if (x.sim < 6 || x.bt < 4) errs.push(`Portfolio mit Krypto/Gold: Simulation ${x.sim} oder Rückblick ${x.bt} Linien (${x.btTxt})`);
          await p.selectOption('#pfIdx', 'SPX'); await p.waitForTimeout(200);
        }
        // Anleihe-ETFs: eigene Liste, Rendite und Duration in den Kennzahlen, lambda* 0 %
        if (fs.existsSync(ROOT + 'output/anleihen/index.json')) {
          const nE = JSON.parse(fs.readFileSync(ROOT + 'output/anleihen/index.json', 'utf8')).items.filter(i => i.gruppe === 'etf' && i.yahoo).length;
          await p.selectOption('#pfIdx', 'ANL'); await p.waitForTimeout(300);
          const nA = await ev(() => document.querySelectorAll('#pfTable tbody tr').length);
          if (nA !== nE) errs.push(`Portfolio: Anleihe-Liste mit ${nA} statt ${nE} ETFs`);
          await ev(() => document.querySelector('#pfTable tr[data-t="HYG"]').click()); await p.waitForTimeout(3000);
          const y = await ev(() => { const pan = [...document.querySelectorAll('#pfOut .panel')].find(e => e.textContent.startsWith('Krypto, Rohstoffe und Anleihen: Kennzahlen'));
            const r = pan ? [...pan.querySelectorAll('tbody tr')].find(x => x.textContent.includes('HYG')) : null;
            return { txt: r ? r.textContent : '', card: [...document.querySelectorAll('#pfOut .pf-card')].find(c => c.textContent.startsWith('Anlageklassen'))?.textContent || '',
              sim: document.querySelectorAll('#pfSim svg path[d^="M"]').length }; });
          if (!/% · [\d,]+ J\./.test(y.txt)) errs.push(`Portfolio: Anleihe-ETF HYG ohne Rendite/Duration ("${y.txt.slice(0, 120)}")`);
          if (!y.card.includes('Anleihen')) errs.push('Portfolio: Anlageklasse Anleihen fehlt');
          if (y.sim < 6) errs.push(`Portfolio mit Anleihe-ETF: Simulation ${y.sim} Linien`);
          await p.selectOption('#pfIdx', 'SPX'); await p.waitForTimeout(200);
        }
        const w2 = await ev(() => document.documentElement.scrollWidth);
        if (w2 > vp.width) errs.push(`Portfolio: mit Inhalt seitlich verschiebbar (${w2}px)`);
        await p.click('#pfClear'); await p.waitForTimeout(500);
        if (!(await ev(() => document.querySelector('#pfOut').textContent)).includes('Noch keine Aktie gewählt')) errs.push('Portfolio: "Alle entfernen" wirkt nicht');
      }
      if (tab === 'anleihen') {  // Umschalter, je Bereich Kacheln + Verlauf, Zinskurve, Tabelle; Desktop: jede Anleihe einmal gewaehlt; ETF ins Portfolio
        const AI = JSON.parse(fs.readFileSync(ROOT + 'output/anleihen/index.json', 'utf8')).items;
        const ev = q => p.evaluate(q);
        const zust = () => ev(() => ({ an: !document.querySelector('#anView').hidden, fi: !document.querySelector('#fiView').hidden,
          art: (document.querySelector('#fiArt button[aria-pressed="true"]') || {}).dataset?.v, tiles: document.querySelectorAll('#anTiles .tile').length,
          hist: [...document.querySelectorAll('#anHist path')].some(x => (x.getAttribute('d') || '').length > 50), kurve: document.querySelectorAll('#anKurve path').length,
          rows: document.querySelectorAll('#anTab tbody tr').length, sel: (document.querySelector('#anSel') || {}).value, txt: document.querySelector('#anView').textContent }));
        let z = await zust();
        if (!z.an || z.fi || z.art !== 'anleihen') errs.push(`Anleihen: Umschalter wirkt nicht (Ansicht ${z.an}, Firmen ${z.fi}, ${z.art})`);
        for (const [g, n] of [['staat', 'Staatsanleihen'], ['unternehmen', 'Unternehmensanleihen'], ['etf', 'Anleihe-ETFs']]) {
          await p.click(`#anGrp button[data-v="${g}"]`); await p.waitForTimeout(600); z = await zust();
          const soll = AI.filter(i => i.gruppe === g).length;
          if (z.rows !== soll) errs.push(`Anleihen ${n}: Tabelle mit ${z.rows} statt ${soll} Zeilen`);
          if (z.tiles < (g === 'unternehmen' ? 5 : 8)) errs.push(`Anleihen ${n}: nur ${z.tiles} Kacheln`);
          if (!z.hist) errs.push(`Anleihen ${n}: Verlauf ohne Linie`);
          if (g === 'staat' && (z.kurve < 2 || !z.txt.includes('Modified Duration'))) errs.push('Anleihen: Zinskurve oder Duration fehlt');
          if (!z.txt.includes('Begriffe kurz erklärt')) errs.push(`Anleihen ${n}: Erklärungen fehlen`);
          if (name === 'Desktop') for (const it of AI.filter(i => i.gruppe === g)) {
            await p.selectOption('#anSel', it.id); await p.waitForTimeout(250); const q = await zust();
            if (q.sel !== it.id || q.tiles < 4 || !q.hist) errs.push(`Anleihen ${it.id}: Auswahl/Kacheln/Verlauf fehlen (${q.tiles} Kacheln)`);
            if (PROF) {   // Kurzinfo je Anleihe (Staaten je Land, sonst je id)
              const soll = (PROF.anleihen || {})[it.id] || (g === 'staat' ? (PROF.anleihen_land || {})[it.land] : null);
              const ai2 = await p.evaluate(() => (document.querySelector('#anInfo') || {}).textContent || '');
              if (!soll || !ai2.includes(soll.text.slice(0, 40))) errs.push(`Anleihen ${it.id}: Kurzinfo fehlt`);
            }
          }
          if (g === 'etf') {
            await p.selectOption('#anSel', 'etf_hyg'); await p.waitForTimeout(400);
            await p.click('#anPf'); await p.waitForTimeout(150);
            const st = await ev(() => JSON.parse(localStorage.getItem('mlc_pf') || '{}'));
            if (!(st.sel || []).some(x => x.t === 'HYG')) errs.push('Anleihen: "Ins Portfolio" speichert HYG nicht');
            await p.click('#anPf');
          }
        }
        if (await p.locator('#anHist svg').count()) {
          const bb = await p.locator('#anHist svg').boundingBox();
          await p.locator('#anHist svg').hover({ position: { x: bb.width * 0.6, y: bb.height / 2 } }); await p.waitForTimeout(150);
          if (await ev(() => document.querySelector('#anHist .kr-tip').hidden)) errs.push('Anleihen: Tooltip im Verlauf fehlt');
        }
        // Positionen aus der SEC-Meldung (N-PORT): Emittenten, Suche, Sprung in die Unternehmensbewertung
        for (const sym of ['lqd', 'hyg', 'usHY'.toLowerCase(), 'emb', 'mub']) {
          const f = ROOT + `output/anleihen/etf_${sym}.json`;
          if (!fs.existsSync(f) || !JSON.parse(fs.readFileSync(f, 'utf8')).positionen) continue;
          await p.click('#anGrp button[data-v="etf"]'); await p.waitForTimeout(300);
          await p.selectOption('#anSel', 'etf_' + sym); await p.waitForTimeout(500);
          const P = JSON.parse(fs.readFileSync(f, 'utf8')).positionen;
          const q = await ev(() => [document.querySelectorAll('#anTop tbody tr').length, document.querySelectorAll('#anPos tbody tr').length]);
          if (q[0] !== Math.min(30, P.top.length) || q[1] < 10) errs.push(`Anleihen ${sym}: Emittenten ${q[0]} / Positionen ${q[1]} Zeilen`);
          const such = P.top[0].name.split(' ')[0];
          await p.fill('#anPosQ', such); await p.waitForTimeout(200);
          const hit = await ev(() => [...document.querySelectorAll('#anPos tbody tr')].slice(0, -1).map(r => r.cells[0].textContent));
          const soll = P.pos.filter(x => [x[0], x[1], x[5]].some(v => String(v || '').toLowerCase().includes(such.toLowerCase()))).length;
          if (hit.length !== Math.min(50, soll)) errs.push(`Anleihen ${sym}: Suche „${such}“ ${hit.length} statt ${Math.min(50, soll)} Treffer`);
        }
        const lqd = ROOT + 'output/anleihen/etf_lqd.json';
        const tk = fs.existsSync(lqd) && (JSON.parse(fs.readFileSync(lqd, 'utf8')).positionen || { top: [] }).top.find(e => e.ticker);
        if (tk && name === 'Desktop') {
          await p.selectOption('#anSel', 'etf_lqd'); await p.waitForTimeout(500);
          await p.click(`#anTop button[data-fi="${tk.ticker}"]`); await p.waitForTimeout(3000);
          const fz = await ev(() => [!document.querySelector('#fiView').hidden, (document.querySelector('#fiHead') || {}).textContent || '']);
          if (!fz[0] || !fz[1].includes(`(${tk.ticker})`)) errs.push(`Anleihen: Sprung zu ${tk.ticker} in die Unternehmensbewertung wirkt nicht`);
          await p.click('#fiArt button[data-v="anleihen"]'); await p.waitForTimeout(2500);
        }
        await p.click('#anGrp button[data-v="staat"]'); await p.waitForTimeout(400);
        const lageAn = await ev(() => { const b = document.querySelector('#fiArtBar').getBoundingClientRect(), v = document.querySelector('#anView').getBoundingClientRect(); return [b.height > 0, b.bottom <= v.top + 1, b.top + scrollY]; });
        if (!lageAn[0] || !lageAn[1] || lageAn[2] > 400) errs.push(`Anleihen: Umschalter nicht sichtbar über den Anleihen (oben ${Math.round(lageAn[2])} px)`);
        await p.click('#fiArt button[data-v="firmen"]'); await p.waitForTimeout(2500);
        const lageFi = await ev(() => { const b = document.querySelector('#fiArtBar').getBoundingClientRect(), v = document.querySelector('#fiView').getBoundingClientRect(); return [b.height > 0, b.bottom <= v.top + 1, b.top + scrollY]; });
        if (!lageFi[0] || !lageFi[1] || lageFi[2] > 400) errs.push(`Anleihen: Umschalter nicht sichtbar über den Firmen (oben ${Math.round(lageFi[2])} px)`);
        z = await zust();
        if (z.an || !z.fi) errs.push('Anleihen: Zurückschalten auf Unternehmen wirkt nicht');
      }
      if (tab === 'firmen') {  // Knopf "Ins Portfolio" schreibt in den gemeinsamen Speicher
        await p.click('#fiPf'); await p.waitForTimeout(150);
        const st = await p.evaluate(() => JSON.parse(localStorage.getItem('mlc_pf') || '{}'));
        if (!(st.sel || []).length) errs.push('Unternehmen: "Ins Portfolio" speichert nichts');
        await p.click('#fiPf');
      }
      const ok = !errs.length && w <= vp.width;
      if (!ok) bad++;
      console.log(`${ok ? 'OK    ' : 'FEHLER'} ${tab0.padEnd(11)} ${name.padEnd(8)}${errs.length ? ' JS: ' + errs.join(' | ') : ''}${w > vp.width ? ` seitlich verschiebbar (${w}px)` : ''}`);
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
      const file = f === 'index.html' ? ROOT + 'cockpit.html' : f === 'strategie.js' || f === 'portfolio.js' ? ROOT + f : ROOT + 'output/' + f;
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
  if (GZ_FEHLER.length) { bad++; console.log(`FEHLER gepackte Dateien: ${GZ_FEHLER.length} (${GZ_FEHLER.slice(0, 5).join(' | ')})`); }
  console.log(bad ? `GESAMT: ${bad} FEHLER` : 'GESAMT: ALLES OK');
  process.exit(bad ? 1 : 0);
})();
