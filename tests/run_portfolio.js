// Hilfsprogramm fuer tests/test_portfolio.py: liest {op, ...} von stdin, rechnet mit makro_ml/portfolio.js, gibt JSON aus.
const path = require('path');
const P = require(path.join(__dirname, '..', 'makro_ml', 'portfolio.js'));
let buf = '';
process.stdin.on('data', d => (buf += d));
process.stdin.on('end', () => {
  const inp = JSON.parse(buf);
  let out;
  try {
    if (inp.op === 'weights') out = P.weights(inp.firms, inp.own);
    else if (inp.op === 'ehsh') out = P.ehsh(inp.D, inp.S, inp.lambda0);
    else if (inp.op === 'simulate') out = P.simulate(inp.o);
    else if (inp.op === 'backtest') out = P.backtest(inp.o);
    else if (inp.op === 'risk') out = { rr: P.riskReturn(inp.o), hist: inp.r ? P.histogram(inp.r, inp.bins) : null, cdf: (inp.z || []).map(P.normCdf) };
    else if (inp.op === 'stats') out = { as: P.activeShare(inp.a, inp.b), corr: P.corr(inp.a, inp.b), hhi: P.hhi(inp.a), effN: P.effN(inp.a),
      country: inp.t.map(([t, x]) => P.country(t, x)), groups: P.groupShares(inp.a, inp.keys), checks: inp.c ? P.checks(inp.c) : null };
    else if (inp.op === 'mv') {
      const R = inp.R, mc = R ? P.meanCov(R) : null;
      if (inp.op2 === 'proj') out = P.projSimplex(inp.v);
      else if (inp.op2 === 'mvp') out = P.optLong(mc.mu, mc.S, Infinity, 20000);
      else if (inp.op2 === 'tan') out = P.tangency(mc.mu, mc.S, inp.rf);
      else if (inp.op2 === 'frontier') out = P.frontier(R, inp.rf);
      else if (inp.op2 === 'sml') out = P.sml(R, inp.mkt, inp.rf);
      else if (inp.op2 === 'rf') out = P.rfMonthly(inp.t, inp.y, inp.months);
      else if (inp.op2 === 'bt') out = P.mvBacktest(R, inp.rf, inp.own, 60, inp.cost);
      else throw new Error('op2');
    }
    else throw new Error('op');
  } catch (e) { out = { error: String(e.message || e) }; }
  process.stdout.write(JSON.stringify(out));
});
