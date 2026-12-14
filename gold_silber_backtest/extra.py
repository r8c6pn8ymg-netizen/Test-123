import pickle,numpy as np,pandas as pd,warnings; warnings.filterwarnings('ignore')
from feats import ema,rsi,prank
from strat import evaluate,COST
from data import macro_daily
D=pickle.load(open('prep.pkl','rb')); md=macro_daily()
md['y2']=md.irx+(md.fvx-md.irx)*1.75/4.75; md['y1']=md.irx+(md.fvx-md.irx)*0.75/4.75
def asof(idx,col): return md[col].reindex(md.index.union(idx)).ffill().reindex(idx)
CF={'W':(52,{'IS':('1900','2007-12-31'),'O1':('2007-12-31','2016-12-31'),'O2':('2016-12-31','2027')},[4,8,13,26,52]),
    'M':(12,{'IS':('1900','1999-12-31'),'O1':('1999-12-31','2012-12-31'),'O2':('2012-12-31','2027')},[1,2,3,6,12])}
def newfeats(px,tf):
    c,h,l=px.close,px.high,px.low; ix=px.index; F={}
    for n in ([10,20,26] if tf=='W' else [6,10,12]):
        m=c.rolling(n).mean(); s=c.rolling(n).std()
        for k in [1.5,2]:
            F[f'BB{n},{k} unter unterem Band']=c<m-k*s; F[f'BB{n},{k} über oberem Band']=c>m+k*s
        F[f'BB{n} über Mittellinie']=c>m
    for a,b,sg in [(12,26,9),(6,13,5)]:
        mc=ema(c,a)-ema(c,b); si=ema(mc,sg)
        F[f'MACD{a}/{b} > Signal']=mc>si; F[f'MACD{a}/{b} > 0']=mc>0
        F[f'MACD{a}/{b} Kreuz hoch']=(mc>si)&(mc.shift()<=si.shift())
    for n in [14,5]:
        st=100*(c-l.rolling(n).min())/(h.rolling(n).max()-l.rolling(n).min())
        k=st.rolling(3).mean(); F[f'Stoch{n}<20']=k<20; F[f'Stoch{n}>80']=k>80
    y={k:asof(ix,k) for k in ['tnx','y2','y1','irx','fvx']}
    for N in ([4,8,13,26] if tf=='W' else [1,3,6]):
        for k,nm in [('y2','2J'),('y1','1J'),('fvx','5J'),('irx','3M'),('tnx','10J')]:
            F[f'{nm}-Zins < vor {N}']=y[k]<y[k].shift(N)
        s102=y['tnx']-y['y2']; F[f'Spread 10J-2J steiler ({N})']=s102>s102.shift(N); F[f'Spread 10J-2J flacher ({N})']=s102<s102.shift(N)
        s23=y['y2']-y['irx']; F[f'Spread 2J-3M fällt ({N})']=s23<s23.shift(N)
    s102=y['tnx']-y['y2']; F['10J-2J invertiert']=s102<0; F['10J-2J > 1%']=s102>1
    return pd.DataFrame(F).fillna(False).astype(bool)
for tf in 'WM':
    ppy,P,H=CF[tf]
    for a in ['gold','silver']:
        px,_=D[(tf,a)]; X=newfeats(px,tf); lc=np.log(px.close.values)
        rows=[]
        for h in H:
            f=pd.Series(np.r_[lc[h:]-lc[:-h],[np.nan]*h],index=px.index)
            for col in X:
                r={'name':col,'h':h}
                for p,(lo,hi) in P.items():
                    m=(px.index>lo)&(px.index<=hi)&f.notna(); ff=f[m]; s=X[col][m]
                    n=s.sum(); ex=ff[s].mean()-ff.mean() if n else np.nan
                    r[p+'_n']=n; r[p+'_ex']=ex; r[p+'_t']=ex/(ff.std()/np.sqrt(max(n/h,1))) if n else np.nan
                rows.append(r)
        R=pd.DataFrame(rows)
        ok=R[(R[['IS_n','O1_n','O2_n']].min(1)>=10)&(R[['IS_t','O1_t','O2_t']].min(1)>1)]
        print(f'\n### {tf} {a}: {len(R)} neue Signal/Halte-Kombis getestet, robust (t>1 in allen 3 Perioden): {len(ok)}')
        if len(ok): print(ok.assign(**{c:(ok[c]*100).round(2) for c in ['IS_ex','O1_ex','O2_ex']}).sort_values('O2_t',ascending=False)[['name','h','IS_ex','O1_ex','O2_ex','IS_t','O1_t','O2_t']].round(1).head(12).to_string(index=False))
