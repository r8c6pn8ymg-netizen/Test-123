from strat import *
from data import macro_daily
md=macro_daily()
def asof(idx,col): return md[col].reindex(md.index.union(idx)).ffill().reindex(idx)
PW={'IS 1988-07':('1900','2007-12-31'),'OOS1 08-16':('2007-12-31','2016-12-31'),'OOS2 17-26':('2016-12-31','2027')}
PM={'IS 1971-99':('1900','1999-12-31'),'OOS1 00-12':('1999-12-31','2012-12-31'),'OOS2 13-26':('2012-12-31','2027')}
for tf,P,ppy in [('W',PW,52),('M',PM,12)]:
  for a in ['gold','silver']:
    px,A=D[(tf,a)]; c=px.close; ix=px.index
    tnx=asof(ix,'tnx'); dxy=asof(ix,'dxy')
    k=1 if tf=='W' else 4.33   # Wochen pro Bar
    n=lambda w: max(2,int(round(w/k)))
    trend=c>ema(c,n(43))           # ~10 Monate
    mom=c>c.shift(n(52))           # 12-Monats-Momentum
    yfall=tnx<tnx.shift(n(26))     # 10J-Zins tiefer als vor 6 Monaten
    dweak=dxy<ema(dxy,n(26))       # Dollar unter 6M-EMA
    score=trend.astype(int)+yfall.astype(int)+dweak.astype(int)
    tests={'Trend (C>EMA ~10M)':trend,'12M-Momentum>0':mom,'10J-Zins < vor 6M':yfall,'Dollar < EMA 6M':dweak,
           'Score>=2 (Trend/Zins/Dollar)':score>=2,'Trend UND (Zins fällt ODER Dollar schwach)':trend&(yfall|dweak)}
    for nm,pos in tests.items():
        print(f'\n--- {tf} {a.upper()} | {nm}'); print(evaluate(px,pos,COST[a],P,ppy).round(3).to_string())
