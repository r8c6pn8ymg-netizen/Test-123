import pickle,numpy as np,pandas as pd,warnings; warnings.filterwarnings('ignore')
from strat import evaluate
from feats import ema,rsi
from data import yh
D=pickle.load(open('prep_sp.pkl','rb'))
P={'1990-2007':('1900','2007-12-31'),'2008-2016':('2007-12-31','2016-12-31'),'2017-2026':('2016-12-31','2027')}
def exit_rule(entry,c,h,maxd=5):  # rein bei Signal, raus wenn Schluss > Vortageshoch oder nach maxd Tagen
    p=np.zeros(len(c)); k=0; e=entry.values; cl=c.close.values; hi=c.high.values
    while k<len(cl):
        if e[k]:
            j=k
            while j<len(cl)-1 and j-k<maxd:
                p[j]=1; j+=1
                if cl[j]>hi[j-1]: break
            k=j
        else: k+=1
    return pd.Series(p,index=c.index)
for nm,px in [('S&P-Index (Kasse)',D[('D','spx')][0]),('ES-Future (handelbar)',yh('ES=F'))]:
    px=px[px.high>px.low]; c=px.close; r2=rsi(c,2); ibs=(c-px.low)/(px.high-px.low)
    dn=(c<c.shift()).astype(int); trend=c>c.rolling(200).mean()
    T={'RSI2<10 & über 200-SMA, 1 Tag':(r2<10)&trend,
       'RSI2<10 & über 200-SMA, raus bei Schluss>Vortageshoch':exit_rule((r2<10)&trend,px,1),
       '3 rote Tage in Folge, 1 Tag':dn.rolling(3).sum()==3,
       'IBS<0.2, 1 Tag':ibs<0.2,
       'IBS<0.2 & über 200-SMA, 1 Tag':(ibs<0.2)&trend}
    print(f'\n################ {nm}  {px.index[0].date()} – {px.index[-1].date()}')
    for tn,pos in T.items():
        for cost in [0.0003,0.0006]:
            e=evaluate(px,pos,cost,P,252)
            print(f'{tn:55} Kosten {cost*100:.2f}%: '+' | '.join(f"{p}: Sh {e.loc[p,'Sharpe']:.2f} (B&H {e.loc[p,'BH_Sh']:.2f}) CAGR {e.loc[p,'CAGR']*100:4.1f}% DD {e.loc[p,'MaxDD']*100:3.0f}% Zeit {e.loc[p,'Expo']*100:2.0f}%" for p in P if e.loc[p,'Expo']>0))
