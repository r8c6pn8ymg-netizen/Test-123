from data import *
from feats import build
import pickle
md=macro_daily()
def asof(idx): return md.reindex(md.index.union(idx)).ffill().reindex(idx)
out={}
# Tag
gy,_=daily('gold'); sy,_=daily('silver')
ix=gy.index.intersection(sy.index); ix=ix[ix>='2000-09-01']
for a,(p,o) in {'gold':(gy,sy),'silver':(sy,gy)}.items():
    p=p.loc[ix]; o=o.loc[ix]; out[('D',a)]=(p,build(p,asof(ix),o.close,'D'))
# Woche (OANDA, Label Sonntag -> Freitag)
for a,(f1,f2) in {'gold':('XAUUSD__1W','XAGUSD__1W'),'silver':('XAGUSD__1W','XAUUSD__1W')}.items():
    p=oanda(f1); o=oanda(f2); p.index=p.index+pd.Timedelta(days=5); o.index=o.index+pd.Timedelta(days=5)
    ix=p.index.intersection(o.index); ix=ix[ix<'2026-12-12']
    p=p.loc[ix]; o=o.loc[ix]; out[('W',a)]=(p,build(p,asof(ix),o.close,'W'))
# Monat (Label = Vortag des Monatsbeginns -> Monatsende)
for a,(f1,f2) in {'gold':('XAUUSD__1M','XAGUSD__1M'),'silver':('XAGUSD__1M','XAUUSD__1M')}.items():
    p=oanda(f1); o=oanda(f2)
    for d in (p,o): d.index=(d.index+pd.Timedelta(days=1))+pd.offsets.MonthEnd(0)
    p=p[~p.index.duplicated()]; o=o[~o.index.duplicated()]
    ix=p.index.intersection(o.index); ix=ix[(ix>='1971-01-01')&(ix<'2026-12-01')]
    p=p.loc[ix]; o=o.loc[ix]; out[('M',a)]=(p,build(p,asof(ix),o.close,'M'))
for k,(p,A) in out.items(): print(k,p.index[0].date(),p.index[-1].date(),len(p),A.shape[1],'Bedingungen')
pickle.dump(out,open('prep.pkl','wb'))
