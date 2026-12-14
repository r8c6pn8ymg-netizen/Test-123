from strat import *
from data import oanda,macro_daily
md=macro_daily()
def asof(idx,col): return md[col].reindex(md.index.union(idx)).ffill().reindex(idx)
for a,f in [('gold','XAUUSD__1D'),('silver','XAGUSD__1D')]:
    px=oanda(f); px.index=px.index+pd.Timedelta(days=1); px=px[px.index.dayofweek<5]
    P={'OANDA Spot gesamt':(str(px.index[0].date()),'2027'),'nur 2024-26':('2023-12-31','2027')}
    ibs=(px.close-px.low)/(px.high-px.low); t=asof(px.index,'tnx')
    for nm,pos in {'IBS<0.2 ->1 Tag':ibs<.2,'10J fällt(2) ->1 Tag':t<t.shift(2),'IBS<0.2 & 10J fällt(2)':(ibs<.2)&(t<t.shift(2))}.items():
        print(f'--- {a} {nm}'); print(evaluate(px,pos,COST[a],P,252).round(3).to_string())
