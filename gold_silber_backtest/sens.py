from strat import *
from data import macro_daily
md=macro_daily()
def asof(idx,col): return md[col].reindex(md.index.union(idx)).ffill().reindex(idx)
PW={'IS':('1900','2007-12-31'),'O1':('2007-12-31','2016-12-31'),'O2':('2016-12-31','2027')}
PD={'IS':('1999','2013-12-31'),'O1':('2013-12-31','2019-12-31'),'O2':('2019-12-31','2027')}
print('WOCHE: 10J-Zins < vor N Wochen -> Long | Sharpe Strategie (Buy&Hold) je Periode')
for a in ['gold','silver']:
    px,A=D[('W',a)]; t=asof(px.index,'tnx')
    for N in [4,8,13,17,21,26,34,39,52]:
        e=evaluate(px,t<t.shift(N),COST[a],PW,52)
        print(f' {a:6} N={N:2}: '+'  '.join(f"{p} {e.loc[p,'Sharpe']:.2f}({e.loc[p,'BH_Sh']:.2f}) DD {e.loc[p,'MaxDD']*100:.0f}%" for p in PW))
print('\nTAG: 10J-Zins fällt über N Tage -> 1 Tag Long | Sharpe')
for a in ['gold','silver']:
    px,A=D[('D',a)]; t=asof(px.index,'tnx')
    for N in [1,2,3,5,10]:
        e=evaluate(px,t<t.shift(N),COST[a],PD,252)
        print(f' {a:6} N={N:2}: '+'  '.join(f"{p} {e.loc[p,'Sharpe']:.2f}({e.loc[p,'BH_Sh']:.2f})" for p in PD))
print('\nTAG: IBS<X -> 1 Tag Long | Sharpe')
for a in ['gold','silver']:
    px,A=D[('D',a)]; ibs=(px.close-px.low)/(px.high-px.low)
    for X in [.1,.15,.2,.25,.3,.4]:
        e=evaluate(px,ibs<X,COST[a],PD,252)
        print(f' {a:6} X={X}: '+'  '.join(f"{p} {e.loc[p,'Sharpe']:.2f}({e.loc[p,'BH_Sh']:.2f})" for p in PD))
