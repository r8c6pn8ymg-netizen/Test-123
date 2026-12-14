from strat import *
from data import macro_daily,oanda
md=macro_daily()
def asof(idx,col): return md[col].reindex(md.index.union(idx)).ffill().reindex(idx)
PD={'IS':('1999','2013-12-31'),'O1':('2013-12-31','2019-12-31'),'O2':('2019-12-31','2027')}
print('Kurzfrist-Regel mit DOPPELTEN Kosten (Gold 0.10%, Silber 0.20% pro Round-Trip):')
for a in ['gold','silver']:
    px,_=D[('D',a)]; t=asof(px.index,'tnx'); e=evaluate(px,t<t.shift(2),COST[a]*2,PD,252)
    print(' ',a,e[['CAGR','BH_CAGR','Sharpe','BH_Sh','MaxDD','BH_DD']].round(3).to_string().replace('\n','\n   '))
print('\nWoche 10J < vor 26W, gesamte Historie 1988-2026:')
for a in ['gold','silver']:
    px,_=D[('W',a)]; t=asof(px.index,'tnx'); e=evaluate(px,t<t.shift(26),COST[a],{'1988-2026':('1900','2027')},52)
    print(' ',a,e.round(3).to_string().replace('\n','\n   '))
print('\nAktueller Stand:'); t=md.tnx.dropna(); print(' 10J (Vortag):',round(t.iloc[-1],3),' vor 2 Tagen:',round(t.iloc[-3],3),' vor ~26 Wochen:',round(t.asof(t.index[-1]-pd.Timedelta(weeks=26)),3))
