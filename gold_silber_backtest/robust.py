import pickle,pandas as pd,numpy as np
pd.set_option('display.width',250); pd.set_option('display.max_rows',200)
S=pickle.load(open('singles.pkl','rb'))
def rob(tf,a,hs,tmin=1.0,nmin=10):
    P=S[(tf,a)]; P=P[P.index.get_level_values('h').isin(hs)]
    ok=(P['n'].min(1)>=nmin)&(P['ex'].min(1)>0)&(P['t'].min(1)>tmin)
    r=P[ok].copy(); r[('score','')]=r['t'].min(1); return r.sort_values(('score',''),ascending=False)
for tf,hs in [('D',[1,2,3,5,10,20]),('W',[4,8,13,26]),('M',[3,6,12])]:
    for a in ['gold','silver']:
        r=rob(tf,a,hs)
        print(f'\n##### {tf} {a}: {len(r)} robuste Long-Einzelsignale (Excess>0 & t>1 in IS, OOS1, OOS2)')
        if len(r): print((r[['ex']]*100).round(2).join(r[['t']].round(1)).join(r[['n']].astype(int)).head(25).to_string())
