// Rechenkern fuer den Cockpit-Reiter "Portfolio-Zusammensetzung".
// Grundlage: Hens & Schenk-Hoppe (2026), "Evolutionaere Finanzmarktforschung": EHSH-Modell Gl. (16)-(25),
// lambda* = erwartete relative Dividenden, GPO-Regel Eigenkapitalrendite x Marktkapitalisierung (S. 11),
// Abbildung 2 (Mittel ueber 30 Simulationen, Dividenden zufaellig aus der Historie gezogen).
// Laeuft im Browser (window.Portfolio) und in Node (module.exports); Gegenrechnung: portfolio_ref.py.
// Reine Funktionen ohne Seiteneffekte; Zufall nur ueber einen festen Startwert (reproduzierbar).
(function (root) {
  'use strict';

  // ---------------------------------------------------------------- Hilfen
  const sum = a => a.reduce((s, v) => s + v, 0);
  const ok = v => v != null && isFinite(v);
  // Anlagen ohne Zahlungen (Krypto, Rohstoffe): kein Gewinn, keine Dividende, kein Boersenwert im Datensatz.
  // lambda* gibt ihnen 0 % (Paper: lambda* ist fuer Anlagen ohne Zahlungen nicht anwendbar).
  const noPay = f => !!(f && f.kind && f.kind !== 'aktie');
  // positive Teile auf Summe 1; null, wenn nichts Positives da ist
  function norm(v) {
    const p = v.map(x => (ok(x) && x > 0 ? x : 0)), s = sum(p);
    return s > 0 ? p.map(x => x / s) : null;
  }
  const SUF = { T: 'Japan', HK: 'Hongkong', DE: 'Deutschland', PA: 'Frankreich', AS: 'Niederlande', MI: 'Italien',
    MC: 'Spanien', BR: 'Belgien', HE: 'Finnland' };
  // Land der Boersennotierung aus dem Ticker-Kuerzel; ohne Kuerzel USA (SAP: US-Bericht, aber DAX-Firma)
  function country(t, x) {
    const m = /\.([A-Z]{1,2})$/.exec(String(t));
    if (m && SUF[m[1]]) return SUF[m[1]];
    if ((x || []).includes('DAX')) return 'Deutschland';
    return 'USA';
  }
  // Monatsschluessel 'YYYY-MM' um n Monate verschieben
  function addM(m, n) {
    let y = +m.slice(0, 4), mo = +m.slice(5, 7) - 1 + n;
    y += Math.floor(mo / 12); mo = ((mo % 12) + 12) % 12;
    return `${y}-${String(mo + 1).padStart(2, '0')}`;
  }
  // kompakte Monatsreihe {m0, v} -> Map Monat -> Wert (null = Luecke, wird ausgelassen)
  function monthMap(s) {
    const out = new Map();
    if (!s || !s.m0 || !s.v) return out;
    s.v.forEach((x, i) => { if (ok(x)) out.set(addM(s.m0, i), x); });
    return out;
  }

  // ---------------------------------------------------------------- 1. Gewichte heute
  // F: [{t, mcap (Mrd. $), roe (%), dy (% Dividendenrendite 12 Monate)}], own: eigene Rohgewichte (beliebige Skala)
  function weights(F, own) {
    const K = F.length;
    const ow = norm(own && own.length === K ? own : F.map(() => 1)) || F.map(() => 1 / K);
    const gewRaw = F.map(f => (noPay(f) ? 0 : ok(f.roe) && ok(f.mcap) ? f.roe / 100 * f.mcap : null));   // Paper S. 11: ROE x Marktkap.
    const divRaw = F.map(f => (noPay(f) ? 0 : ok(f.dy) && ok(f.mcap) ? f.dy / 100 * f.mcap : null));     // heutige Dividendensumme
    return {
      own: ow, eq: F.map(() => 1 / K), mkt: norm(F.map(f => f.mcap)), gew: norm(gewRaw), div: norm(divRaw), gewRaw, divRaw,
      flags: {
        gewNeg: F.filter((f, i) => !noPay(f) && ok(gewRaw[i]) && gewRaw[i] <= 0).map(f => f.t),   // Verlust -> Gewicht 0
        gewNA: F.filter((f, i) => !ok(gewRaw[i])).map(f => f.t),
        roeHigh: F.filter(f => ok(f.roe) && f.roe > 100).map(f => f.t),              // ROE ueber 100 %: kleines Eigenkapital
        div0: F.filter((f, i) => !noPay(f) && ok(divRaw[i]) && divRaw[i] <= 0).map(f => f.t),
        divNA: F.filter((f, i) => !ok(divRaw[i])).map(f => f.t),
        mktNA: F.filter(f => !noPay(f) && (!ok(f.mcap) || f.mcap <= 0)).map(f => f.t),
        noPay: F.filter(noPay).map(f => f.t),
      },
    };
  }

  // ---------------------------------------------------------------- 2. Kennzahlen der Streuung
  const hhi = w => sum(w.map(x => x * x));
  const effN = w => 1 / hhi(w);
  const activeShare = (a, b) => 0.5 * sum(a.map((x, i) => Math.abs(x - b[i])));
  function groupShares(w, keys) {
    const m = new Map();
    keys.forEach((k, i) => m.set(k, (m.get(k) || 0) + w[i]));
    return [...m.entries()].map(([k, v]) => ({ k, w: v })).sort((a, b) => b.w - a.w || (a.k < b.k ? -1 : 1));
  }
  function corr(x, y) {
    const P = x.map((v, i) => [v, y[i]]).filter(([a, b]) => ok(a) && ok(b));
    if (P.length < 3) return null;
    const mx = sum(P.map(p => p[0])) / P.length, my = sum(P.map(p => p[1])) / P.length;
    let sxy = 0, sxx = 0, syy = 0;
    for (const [a, b] of P) { sxy += (a - mx) * (b - my); sxx += (a - mx) ** 2; syy += (b - my) ** 2; }
    return sxx > 0 && syy > 0 ? sxy / Math.sqrt(sxx * syy) : null;
  }

  // ---------------------------------------------------------------- 3. EHSH-Modell (Gl. 16-25)
  // lineares Gleichungssystem A x = b (Gauss mit Spaltenpivot)
  function solve(A, b) {
    const n = b.length, M = A.map((r, i) => [...r, b[i]]);
    for (let c = 0; c < n; c++) {
      let p = c;
      for (let r = c + 1; r < n; r++) if (Math.abs(M[r][c]) > Math.abs(M[p][c])) p = r;
      [M[c], M[p]] = [M[p], M[c]];
      if (Math.abs(M[c][c]) < 1e-300) throw new Error('Gleichungssystem singulär');
      for (let r = c + 1; r < n; r++) {
        const f = M[r][c] / M[c][c];
        if (f) for (let k = c; k <= n; k++) M[r][k] -= f * M[c][k];
      }
    }
    const x = Array(n).fill(0);
    for (let r = n - 1; r >= 0; r--) {
      let s = M[r][n];
      for (let k = r + 1; k < n; k++) s -= M[r][k] * x[k];
      x[r] = s / M[r][r];
    }
    return x;
  }
  // D: Dividenden T x K; S: Strategien [{type:'fixed', w}|{type:'market'}|{type:'momentum'}];
  // lambda0: Konsumrate (gleich fuer alle, wie im Paper). Rueckgabe: relative Vermoegen (T+1) x I, Preise.
  // Ablauf wie ehsh_simulation.py: w(t+1) = (I - B)^-1 a, a = theta D(t+1), B = theta Lambda(t+1)^T.
  function ehsh(D, S, lambda0 = 0.05, w0 = null) {
    const T = D.length, K = D[0].length, I = S.length;
    let w = w0 ? w0.slice() : Array(I).fill(1 / I);
    const prices = [];
    const lam = () => S.map(s => {
      let v;
      if (s.type === 'fixed') v = s.w.slice();
      else if (s.type === 'market') v = prices.length ? prices[prices.length - 1].slice() : Array(K).fill(1 / K);
      else if (s.type === 'momentum') {
        if (prices.length < 2) v = Array(K).fill(1 / K);
        else {
          const p1 = prices[prices.length - 1], p0 = prices[prices.length - 2];
          v = p1.map((x, k) => x * Math.max(x / p0[k], 1e-6) ** 5);
        }
      } else throw new Error('Strategie unbekannt: ' + s.type);
      v = v.map(x => Math.max(x, 1e-12));
      const sm = sum(v);
      return v.map(x => (1 - lambda0) * x / sm);
    });
    const qOf = (L, w) => Array.from({ length: K }, (_, k) => sum(L.map((r, i) => r[k] * w[i])));
    let L = lam();
    let q = qOf(L, w);
    prices.push(q.slice());
    const sw = sum(w), rel = [w.map(x => x / sw)];
    for (let t = 0; t < T; t++) {
      const theta = L.map((r, i) => r.map((x, k) => x * w[i] / q[k]));
      const Dt = D[t];
      const Ln = lam();
      const a = theta.map(r => sum(r.map((x, k) => x * Dt[k])));
      const IB = theta.map((r, i) => Ln.map((rj, j) => (i === j ? 1 : 0) - sum(r.map((x, k) => x * rj[k]))));
      w = solve(IB, a);
      q = qOf(Ln, w);
      prices.push(q.slice());
      L = Ln;
      const s = sum(w);
      rel.push(w.map(x => x / s));
    }
    return { rel, prices };
  }
  // Zufall mit festem Startwert (mulberry32)
  function rng(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  // erwartete relative Dividenden aus der Historie (Schaetzung in der Stichprobe, wie im Paper-Skript)
  function expRel(o) {
    if (o.mode === 'joint') {
      const rows = o.hist.filter(r => sum(r) > 0);
      if (!rows.length) return null;
      const K = rows[0].length, e = Array(K).fill(0);
      for (const r of rows) { const s = sum(r); r.forEach((x, k) => { e[k] += x / s / rows.length; }); }
      return e;
    }
    return norm(o.perFirm.map(a => (a.length ? sum(a) / a.length : 0)));
  }
  // Abbildung 2: Mittel der relativen Vermoegen ueber `runs` Simulationen; Dividenden je Periode zufaellig
  // aus der Historie gezogen: ganze Jahre (joint, wie im Paper) oder je Firma einzeln (indep, wenn zu wenig gemeinsame Jahre).
  // fixed: weitere feste Strategien [{id, w}]; dazu immer lambda*, Markt, Momentum.
  function simulate(o) {
    const T = o.T || 100, runs = o.runs || 30, lambda0 = o.lambda0 ?? 0.05, R = rng(o.seed ?? 1);
    const e = expRel(o);
    if (!e) throw new Error('keine Dividenden in der Historie');
    const K = e.length;
    const S = [{ id: 'lam', type: 'fixed', w: e }, ...(o.fixed || []).map(f => ({ id: f.id, type: 'fixed', w: f.w })),
      { id: 'mkt', type: 'market' }, { id: 'mom', type: 'momentum' }];
    const I = S.length, acc = Array.from({ length: T + 1 }, () => Array(I).fill(0)), wins = Array(I).fill(0), fin = [];
    for (let r = 0; r < runs; r++) {
      const D = [];
      for (let t = 0; t < T; t++) {
        if (o.mode === 'joint') D.push(o.hist[Math.floor(R() * o.hist.length)].slice());
        else D.push(o.perFirm.map(a => (a.length ? a[Math.floor(R() * a.length)] : 0)));
      }
      const res = ehsh(D, S, lambda0);
      res.rel.forEach((row, t) => row.forEach((x, i) => { acc[t][i] += x / runs; }));
      const last = res.rel[T];
      wins[last.indexOf(Math.max(...last))]++;
      fin.push(last);
    }
    return { ids: S.map(s => s.id), mean: acc, wins, fin, expRel: e, K };
  }

  // ---------------------------------------------------------------- 4. Rueckblick mit echten Kursen
  // Jahreszahl {d:[Stichtag], v:[Wert]}: letzter Wert, dessen Stichtag + lag Monate <= Monat m (Veroeffentlichungsfrist)
  function usableIdx(s, m, lag) {
    let idx = -1;
    if (!s || !s.d) return -1;
    for (let i = 0; i < s.d.length; i++) if (s.d[i] && ok(s.v[i]) && addM(s.d[i].slice(0, 7), lag) <= m) idx = i;
    return idx;
  }
  const usable = (s, m, lag) => { const i = usableIdx(s, m, lag); return i < 0 ? null : s.v[i]; };
  // Dividendensumme (Mrd. $) je Geschaeftsjahr = Gewinn x Ausschuettungsquote; Firma ganz ohne Quote = zahlt nichts
  function divVolume(f, m, lag, nYears) {
    const ni = f.ni, po = f.payout;
    if (!ni || !ni.d) return null;
    const out = [];
    for (let i = 0; i < ni.d.length; i++) {
      if (!ni.d[i] || !ok(ni.v[i]) || addM(ni.d[i].slice(0, 7), lag) > m) continue;
      if (!po || !po.d || !po.d.length) { out.push(0); continue; }
      const j = po.d.indexOf(ni.d[i]);
      if (j >= 0 && ok(po.v[j])) out.push(Math.max(ni.v[i], 0) * po.v[j] / 100);
      else if (ni.d[i] < po.d[0]) out.push(0);   // vor der ersten Ausschuettung: keine Dividende
    }
    if (!out.length) return null;
    const last = out.slice(-nYears);
    return sum(last) / last.length;
  }
  // o: {firms:[{t, px:{m0,v}, dy:{m0,v}|null, roe, ni, payout, shares ({d,v}), mcap, pxNow}], own:[], reserve 0..1,
  //     costBp (je gehandeltem Betrag), rebMonth 1..12, lag (Monate nach Stichtag), ids:['own','eq','mkt','gew','div']}
  function backtest(o) {
    const F = o.firms, K = F.length, lag = o.lag ?? 4, rebM = o.rebMonth ?? 5, res = o.reserve || 0, cost = (o.costBp || 0) / 1e4;
    const ids = o.ids || ['own', 'eq', 'mkt', 'gew', 'div'];
    const PX = F.map(f => monthMap(f.px)), DY = F.map(f => monthMap(f.dy));
    const first = F.map((f, k) => [...PX[k].keys()].sort()[0]), last = F.map((f, k) => [...PX[k].keys()].sort().pop());
    if (first.some(x => !x)) throw new Error('Kursreihe fehlt: ' + F.filter((f, k) => !first[k]).map(f => f.t).join(', '));
    let m0 = first.reduce((a, b) => (a > b ? a : b)), m1 = last.reduce((a, b) => (a < b ? a : b));
    // Start: erster Umschichtungsmonat, an dem jede Firma einen Kurs und einen veroeffentlichten Jahresgewinn hat
    let start = null;
    for (let m = m0; m <= m1; m = addM(m, 1)) {
      if (+m.slice(5, 7) !== rebM) continue;
      if (F.every((f, k) => PX[k].has(m) && (noPay(f) || usableIdx(f.ni, m, lag) >= 0))) { start = m; break; }
    }
    if (!start) throw new Error('kein gemeinsamer Startmonat mit Kurs und veröffentlichtem Jahresbericht');
    const months = [];
    for (let m = start; m <= m1; m = addM(m, 1)) months.push(m);
    if (months.length < 13) throw new Error('weniger als 12 Monate gemeinsame Kurshistorie');
    const pxAt = (k, m) => { let x = PX[k].get(m), mm = m; while (x == null && mm > start) { mm = addM(mm, -1); x = PX[k].get(mm); } return x; };
    // welche Firma den Start begrenzt: spaetester Monat mit Kurs und erstem nutzbaren Jahresbericht
    const ready = F.map((f, k) => { if (noPay(f)) return first[k]; const d0 = f.ni && f.ni.d ? f.ni.d.find((d, i) => d && ok(f.ni.v[i])) : null, r = d0 ? addM(d0.slice(0, 7), lag) : '9999-12'; return r > first[k] ? r : first[k]; });
    const rMax = ready.reduce((a, b) => (a > b ? a : b));
    const flags = { mktApprox: [], gewZero: new Set(), lim: F.filter((f, k) => ready[k] === rMax).map(f => f.t) };
    const target = (id, m) => {
      if (id === 'own') return norm(o.own && o.own.length === K ? o.own : F.map(() => 1));
      if (id === 'eq') return F.map(() => 1 / K);
      const cap = F.map((f, k) => {
        if (noPay(f)) return null;
        const sh = usable(f.shares, m, lag);
        if (ok(sh) && sh > 0) return sh * pxAt(k, m);
        if (!flags.mktApprox.includes(f.t)) flags.mktApprox.push(f.t);
        return ok(f.mcap) && ok(f.pxNow) && f.pxNow > 0 ? f.mcap * pxAt(k, m) / f.pxNow : null;
      });
      if (id === 'mkt') return norm(cap);
      if (id === 'gew') {
        const g = F.map((f, k) => { if (noPay(f)) return 0; const r = usable(f.roe, m, lag); if (!(ok(r) && r > 0)) flags.gewZero.add(f.t); return ok(r) && ok(cap[k]) ? r / 100 * cap[k] : null; });
        return norm(g);
      }
      if (id === 'div') return norm(F.map(f => (noPay(f) ? 0 : divVolume(f, m, lag, 3))));
      throw new Error('Strategie unbekannt: ' + id);
    };
    const out = {};
    for (const id of ids) {
      if (!target(id, start)) { out[id] = null; continue; }   // z. B. keine Firma zahlt Dividende: Strategie nicht anwendbar
      let h = Array(K).fill(0), c = 100, turn = 0, nReb = 0;
      const V = [];
      for (let i = 0; i < months.length; i++) {
        const m = months[i];
        if (i > 0) {   // Monatsentwicklung: Kursaenderung plus Dividende (Rendite 12 Monate / 12, wiederangelegt)
          const mp = months[i - 1];
          h = h.map((x, k) => { const p0 = pxAt(k, mp), p1 = pxAt(k, m), dy = DY[k].get(mp); return x * (p1 / p0 + (ok(dy) ? dy / 1200 : 0)); });
        }
        if (+m.slice(5, 7) === rebM) {
          const w = target(id, m) || (id === 'div' || id === 'gew' ? null : F.map(() => 1 / K));
          if (w) {
            const tot = sum(h) + c, nh = w.map(x => tot * (1 - res) * x), traded = sum(nh.map((x, k) => Math.abs(x - h[k])));
            const after = tot - traded * cost;
            h = nh.map(x => x * after / tot); c = tot * res * after / tot;
            turn += traded / tot; nReb++;
          }
        }
        V.push(sum(h) + c);
      }
      const r = V.slice(1).map((v, i) => v / V[i] - 1), n = r.length, mu = sum(r) / n;
      const sd = Math.sqrt(sum(r.map(x => (x - mu) ** 2)) / (n - 1));
      let peak = -Infinity, mdd = 0;
      for (const v of V) { peak = Math.max(peak, v); mdd = Math.min(mdd, v / peak - 1); }
      out[id] = { V, metrics: { cagr: (V[V.length - 1] / V[0]) ** (12 / n) - 1, vol: sd * Math.sqrt(12), sharpe: sd > 0 ? mu * 12 / (sd * Math.sqrt(12)) : null,
        mdd, end: V[V.length - 1], turn: nReb ? turn / nReb : 0, nReb } };
    }
    return { months, start, end: m1, res: out, flags: { ...flags, gewZero: [...flags.gewZero] } };
  }

  // ---------------------------------------------------------------- 4b. Rendite und Risiko je Aktie und Portfolio
  // Monatsrendite = Kursaenderung + Dividendenrendite/12 (wie im Rueckblick). Fenster: die letzten n gemeinsamen Monate
  // (hoechstens nMax), in denen alle Firmen einen Kurs haben. Portfolio: jeden Monat auf die Gewichte zurueck (feste Mischung).
  function stats(r) {
    const n = r.length, mu = sum(r) / n, sd = Math.sqrt(sum(r.map(x => (x - mu) ** 2)) / (n - 1));
    let v = 1, peak = 1, mdd = 0;
    for (const x of r) { v *= 1 + x; peak = Math.max(peak, v); mdd = Math.min(mdd, v / peak - 1); }
    return { n, mean: mu, sd, cagr: v ** (12 / n) - 1, vol: sd * Math.sqrt(12), sharpe: sd > 0 ? mu * 12 / (sd * Math.sqrt(12)) : null, mdd };
  }
  function riskReturn(o) {
    const F = o.firms, nMax = o.nMax || 60;
    const PX = F.map(f => monthMap(f.px)), DY = F.map(f => monthMap(f.dy));
    const end = F.map((f, k) => [...PX[k].keys()].sort().pop()).reduce((a, b) => (a < b ? a : b));
    // rueckwaerts, solange alle Firmen im Monat und im Vormonat einen Kurs haben
    const months = [];
    for (let m = end; months.length < nMax; m = addM(m, -1)) {
      const p = addM(m, -1);
      if (!F.every((f, k) => PX[k].has(m) && PX[k].has(p))) break;
      months.unshift(m);
    }
    if (months.length < 24) throw new Error('weniger als 24 gemeinsame Monate mit Kurs');
    const R = F.map((f, k) => months.map(m => { const p = addM(m, -1), dy = DY[k].get(p); return PX[k].get(m) / PX[k].get(p) - 1 + (ok(dy) ? dy / 1200 : 0); }));
    const firms = F.map((f, k) => ({ t: f.t, ...stats(R[k]) }));
    const port = {};
    for (const [id, w] of Object.entries(o.weights || {})) {
      if (!w) continue;
      port[id] = { ...stats(months.map((m, i) => sum(w.map((x, k) => x * R[k][i])))), r: null };
    }
    if (port.own) port.own.r = months.map((m, i) => sum(o.weights.own.map((x, k) => x * R[k][i])));
    return { months, firms, port };
  }
  // Haeufigkeiten der Monatsrenditen gegen die Normalverteilung mit gleichem Mittel und gleicher Schwankung
  function normPdf(x, mu, sd) { return Math.exp(-0.5 * ((x - mu) / sd) ** 2) / (sd * Math.sqrt(2 * Math.PI)); }
  function normCdf(z) {   // Abramowitz-Stegun 7.1.26 ueber erf, Fehler < 1.5e-7
    const t = 1 / (1 + 0.3275911 * Math.abs(z) / Math.SQRT2);
    const e = 1 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * Math.exp(-(z * z) / 2);
    return z >= 0 ? 0.5 * (1 + e) : 0.5 * (1 - e);
  }
  function histogram(r, nBins) {
    const n = r.length, mu = sum(r) / n, sd = Math.sqrt(sum(r.map(x => (x - mu) ** 2)) / (n - 1));
    const lo = Math.min(...r), hi = Math.max(...r), k = nBins || Math.max(8, Math.min(24, Math.round(Math.sqrt(n) * 2)));
    const w = (hi - lo) / k || 1e-6, bins = Array.from({ length: k }, (_, i) => ({ a: lo + i * w, b: lo + (i + 1) * w, c: 0 }));
    for (const x of r) bins[Math.min(k - 1, Math.floor((x - lo) / w))].c++;
    // Monate unter Mittel - 2 Schwankungen: beobachtet gegen erwartet bei Normalverteilung (2,28 %)
    const tail = r.filter(x => x < mu - 2 * sd).length;
    const s0 = Math.sqrt(sum(r.map(x => (x - mu) ** 2)) / n);   // Momente wie ueblich mit der Populations-Schwankung
    const m3 = sum(r.map(x => ((x - mu) / s0) ** 3)) / n, m4 = sum(r.map(x => ((x - mu) / s0) ** 4)) / n;
    return { bins, mu, sd, n, w, tail, tailExp: n * normCdf(-2), skew: m3, exkurt: m4 - 3 };
  }

  // ---------------------------------------------------------------- 4b. Markowitz, Kapitalmarktlinie, Wertpapierlinie
  // Gemeinsame Monate aller Werte (wie riskReturn, aber bis nMax Monate) und Monatsrenditen inkl. Dividende
  function returnsMatrix(firms, nMax) {
    const PX = firms.map(f => monthMap(f.px)), DY = firms.map(f => monthMap(f.dy));
    const end = firms.map((f, k) => [...PX[k].keys()].sort().pop()).reduce((a, b) => (a < b ? a : b));
    const months = [];
    for (let m = end; months.length < nMax; m = addM(m, -1)) {
      const p = addM(m, -1);
      if (!firms.every((f, k) => PX[k].has(m) && PX[k].has(p))) break;
      months.unshift(m);
    }
    const R = firms.map((f, k) => months.map(m => { const p = addM(m, -1), dy = DY[k].get(p); return PX[k].get(m) / PX[k].get(p) - 1 + (ok(dy) ? dy / 1200 : 0); }));
    return { months, R };
  }
  // Mittelwerte und Kovarianzmatrix (Stichprobe, n-1) der Spalten von R (K Werte x T Monate)
  function meanCov(R) {
    const K = R.length, T = R[0].length, mu = R.map(r => sum(r) / T);
    const S = R.map((ri, i) => R.map((rj, j) => { let c = 0; for (let t = 0; t < T; t++) c += (ri[t] - mu[i]) * (rj[t] - mu[j]); return c / (T - 1); }));
    return { mu, S, K, T };
  }
  // Euklidische Projektion auf {w >= 0, Summe 1} (Duchi u. a. 2008)
  function projSimplex(v) {
    const u = [...v].sort((a, b) => b - a);
    let c = 0, th = 0;
    for (let i = 0; i < u.length; i++) { c += u[i]; const t = (c - 1) / (i + 1); if (u[i] - t > 0) th = t; }
    return v.map(x => Math.max(0, x - th));
  }
  const mv = (S, w) => S.map(r => sum(r.map((x, j) => x * w[j])));
  const dot = (a, b) => sum(a.map((x, i) => x * b[i]));
  function maxEig(S) {   // groesster Eigenwert (Potenzmethode), fuer die Schrittweite
    let v = S.map(() => 1), l = 0;
    for (let i = 0; i < 100; i++) { const y = mv(S, v), n = Math.sqrt(dot(y, y)); if (!(n > 0)) return 0; l = n / Math.sqrt(dot(v, v)); v = y.map(x => x / n); }
    return l;
  }
  // Long-only (keine Leerverkaeufe, Summe 1): maximiere w'mu - gamma/2 w'Sw; gamma = Infinity -> Minimum-Varianz.
  // Projizierter Gradient mit Beschleunigung (FISTA), Schrittweite 1/(gamma * groesster Eigenwert).
  function optLong(mu, S, gamma, it, L0) {
    const K = mu.length, L = L0 || maxEig(S), g = isFinite(gamma) ? gamma : 1, lin = isFinite(gamma) ? 1 : 0;
    const step = 1 / Math.max(1e-12, g * L);
    let w = new Array(K).fill(1 / K), y = w.slice(), tk = 1;
    for (let i = 0; i < (it || 3000); i++) {
      const Sy = mv(S, y), gr = y.map((_, j) => lin * mu[j] - g * Sy[j]);
      const wn = projSimplex(y.map((x, j) => x + step * gr[j]));
      const tn = (1 + Math.sqrt(1 + 4 * tk * tk)) / 2;
      y = wn.map((x, j) => x + (tk - 1) / tn * (x - w[j]));
      const d = Math.max(...wn.map((x, j) => Math.abs(x - w[j])));
      w = wn; tk = tn;
      if (d < 1e-10) break;
    }
    return w;
  }
  const sharpeW = (mu, S, w, rf) => { const v = dot(w, mv(S, w)); return v > 0 ? (dot(w, mu) - rf) / Math.sqrt(v) : -Infinity; };
  // Tangentialportfolio long-only: hoechste Sharpe Ratio (Monatswerte, rf je Monat). Die Sharpe Ratio ist auf dem
  // Simplex pseudokonkav, solange die Ueberrendite positiv ist: projizierter Gradient mit Rueckwaertssuche.
  // Liegt kein Wert ueber dem Zins, gibt es keine sinnvolle Tangente: dann Minimum-Varianz.
  function tangency(mu, S, rf, L0) {
    if (Math.max(...mu) <= rf) return optLong(mu, S, Infinity, 3000, L0);
    const K = mu.length, f = w => sharpeW(mu, S, w, rf);
    let w = new Array(K).fill(1 / K);
    if (dot(w, mu) <= rf) { w = new Array(K).fill(0); w[mu.indexOf(Math.max(...mu))] = 1; }
    let fw = f(w), st = 1;
    for (let i = 0; i < 2000; i++) {
      const Sw = mv(S, w), v = dot(w, Sw), sd = Math.sqrt(v), ex = dot(w, mu) - rf;
      const g = mu.map((m, j) => m / sd - ex * Sw[j] / (v * sd));
      let wn, fn, ok2 = false;
      for (let k = 0; k < 40; k++) { wn = projSimplex(w.map((x, j) => x + st * g[j])); fn = f(wn); if (fn >= fw - 1e-15) { ok2 = true; break; } st /= 2; }
      if (!ok2) break;
      const d = Math.max(...wn.map((x, j) => Math.abs(x - w[j])));
      w = wn; fw = fn; st *= 2;
      if (d < 1e-10) break;
    }
    return w;
  }
  // Effizienzlinie (long-only) aus den Monatsrenditen R: Gewichte entlang gamma, MVP, Tangentialportfolio.
  // Je Punkt: Kennzahlen der monatlich zurueckgesetzten Mischung ueber dieselben Monate (wie die Punkte im Diagramm).
  function frontier(R, rf) {
    const { mu, S } = meanCov(R), L = maxEig(S), T = R[0].length;
    const port = w => stats(Array.from({ length: T }, (_, t) => sum(w.map((x, k) => x * R[k][t]))));
    const ws = [];
    for (let lg = 12; lg >= -4; lg -= 0.4) ws.push(optLong(mu, S, Math.exp(lg), 3000, L));
    const mvp = optLong(mu, S, Infinity, 5000, L), tan = tangency(mu, S, rf, L);
    const pts = [mvp, ...ws].map(w => ({ w, ...port(w) })).filter(p => p.mean >= port(mvp).mean - 1e-12);
    pts.sort((a, b) => a.vol - b.vol);
    return { mu, S, mvp: { w: mvp, ...port(mvp) }, tan: { w: tan, ...port(tan) }, pts };
  }
  // Zinsreihe (Prozent p. a., Datum je Beobachtung) -> risikoloser Monatszins je Monat m = letzter Wert im Vormonat / 1200
  function rfMonthly(t, y, months) {
    const last = new Map();
    t.forEach((d, i) => { if (ok(y[i])) last.set(String(d).slice(0, 7), y[i]); });
    const ks = [...last.keys()].sort();
    return months.map(m => {
      const p = addM(m, -1);
      let v = null;
      for (const k of ks) { if (k <= p) v = last.get(k); else break; }
      return v == null ? null : v / 1200;
    });
  }
  // Rollender Test ausserhalb der Schaetzdaten: alle `every` Monate (Standard 12) neue Gewichte nur aus den win Monaten
  // davor, dazwischen monatlich auf diese Gewichte zurueckgesetzt. Strategien: Minimum-Varianz, Tangentialportfolio
  // (beide long-only), 1/N, feste eigene Gewichte; Kosten je Seite auf den umgeschichteten Anteil (mit Drift im Vormonat).
  function mvBacktest(R, rf, own, win, cost, every) {
    const K = R.length, T = R[0].length, W = win || 60, c = cost == null ? 0.001 : cost, step = every || 12;
    if (T < W + 24) return null;
    const strat = { mvp: [], tan: [], eq: [], own: [] }, prev = {}, turn = { mvp: 0, tan: 0, eq: 0, own: 0 };
    let w = null;
    for (let t = W; t < T; t++) {
      if ((t - W) % step === 0) {   // Neuschaetzung nur mit den win Monaten davor
        const est = R.map(r => r.slice(t - W, t)), { mu, S } = meanCov(est);
        const rfe = rf.slice(t - W, t).filter(ok), rfm = rfe.length ? sum(rfe) / rfe.length : 0;
        const L = maxEig(S);
        w = { mvp: optLong(mu, S, Infinity, 1500, L), tan: tangency(mu, S, rfm, L), eq: new Array(K).fill(1 / K), own: own };
      }
      for (const k of Object.keys(strat)) {
        const rp = sum(w[k].map((x, j) => x * R[j][t]));
        let tc = 0;
        if (prev[k]) { const d = prev[k]; tc = sum(w[k].map((x, j) => Math.abs(x - d[j]))); turn[k] += tc; }
        strat[k].push(rp - c * tc);
        const g = 1 + rp; prev[k] = w[k].map((x, j) => (g > 0 ? x * (1 + R[j][t]) / g : x));
      }
    }
    const n = T - W, rfo = rf.slice(W).map(x => (ok(x) ? x : 0)), rfMean = sum(rfo) / n;
    const out = {};
    for (const k of Object.keys(strat)) {
      const s = stats(strat[k]);
      out[k] = { ...s, sharpeRf: s.sd > 0 ? (s.mean - rfMean) * 12 / s.vol : null, turnPa: turn[k] / n * 12 };
    }
    return { n, win: W, every: step, res: out, series: strat };
  }
  // Wertpapierlinie (CAPM): je Wert Beta gegen den Markt, mittlere Ueberrendite und Jensens Alpha (je p. a.) mit t-Wert
  function sml(R, mkt, rf, minN) {
    const T = mkt.length, ix = Array.from({ length: T }, (_, t) => t).filter(t => ok(mkt[t]) && ok(rf[t]) && R.every(r => ok(r[t])));
    const n = ix.length;
    if (n < (minN || 24)) return null;
    const me = ix.map(t => mkt[t] - rf[t]), mm = sum(me) / n, vm = sum(me.map(x => (x - mm) ** 2));
    const one = r => {
      const e = ix.map(t => r[t] - rf[t]), em = sum(e) / n;
      const b = sum(e.map((x, i) => (x - em) * (me[i] - mm))) / vm, a = em - b * mm;
      const res = e.map((x, i) => x - a - b * me[i]), s2 = sum(res.map(x => x * x)) / (n - 2);
      const se = Math.sqrt(s2 * (1 / n + mm * mm / vm));
      return { beta: b, betaSe: Math.sqrt(s2 / vm), ex: em * 12, alpha: a * 12, alphaT: se > 0 ? a / se : null, r2: 1 - sum(res.map(x => x * x)) / sum(e.map(x => (x - em) ** 2)) };
    };
    const rfm = sum(ix.map(t => rf[t])) / n;
    return { n, rf: rfm * 12, mktEx: mm * 12, items: R.map(one) };
  }

  // ---------------------------------------------------------------- 5. Pruefungen (eigene Faustregeln, im Reiter so gekennzeichnet)
  // w: eigene Gewichte; sectors, countries: je Firma; lam: lambda* (GPO-Regel); mkt: Marktgewichte; ret12: Rendite 12 Monate je Firma
  function checks(o) {
    const { w, sectors, countries, lam, mkt, ret12 } = o, K = w.length;
    const sec = groupShares(w, sectors), cty = groupShares(w, countries);
    const maxW = Math.max(...w), big5 = sum(w.filter(x => x > 0.05));
    const out = { K, effN: effN(w), hhi: hhi(w), maxW, big5, sec, cty, nSec: sec.length, nCty: cty.length };
    out.asLam = lam ? activeShare(w, lam) : null;
    out.asMkt = mkt ? activeShare(w, mkt) : null;
    out.cMom = lam ? corr(w.map((x, i) => x - lam[i]), ret12) : null;
    return out;
  }

  const API = { sum, norm, noPay, country, addM, monthMap, weights, hhi, effN, activeShare, groupShares, corr, solve, ehsh, rng, expRel,
    simulate, usable, divVolume, backtest, checks, stats, riskReturn, normPdf, normCdf, histogram,
    returnsMatrix, meanCov, projSimplex, optLong, tangency, frontier, rfMonthly, mvBacktest, sml };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.Portfolio = API;
})(typeof window !== 'undefined' ? window : this);
