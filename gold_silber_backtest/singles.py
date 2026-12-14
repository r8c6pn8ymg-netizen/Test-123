import pickle,numpy as np,pandas as pd
from search import D,CFG
pd.set_option('display.width',250)
def single_stats(tf,asset):
    px,A=D[(tf,asset)]; c=np.log(px.close.values); X=A.values; cfg=CFG[tf]; idx=px.index
    s0,s1=pd.Timestamp(cfg['split'][0]),pd.Timestamp(cfg['split'][1])
    pers={'IS':idx<=s0,'O1':(idx>s0)&(idx<=s1),'O2':idx>s1}
    rows=[]
    for h in cfg['H']:
        f=np.full(len(c),np.nan); f[:-h]=c[h:]-c[:-h]
        for p,m in pers.items():
            m=m&~np.isnan(f); mu=f[m].mean(); sd=f[m].std()
            n=X[m].sum(0); s=(X[m]*f[m][:,None]).sum(0)
            with np.errstate(all='ignore'): ex=s/n-mu; t=ex/(sd/np.sqrt(n/h))
            for k,nm in enumerate(A.columns): rows.append((nm,h,p,n[k],ex[k],t[k]))
    R=pd.DataFrame(rows,columns=['name','h','per','n','ex','t'])
    return R.pivot_table(index=['name','h'],columns='per',values=['ex','t','n'])
if __name__=='__main__':
  out={}
  for tf in 'DWM':
    for a in ['gold','silver']:
        P=single_stats(tf,a); out[(tf,a)]=P
        ok=P[(P['n']['IS']>=CFG[tf]['minn'])&(P['n']['O1']>=10)&(P['n']['O2']>=10)]
        s=[]
        for h,g in ok.groupby(level='h'):
            s.append(f"h{h}: IS→O1 {g['ex']['IS'].corr(g['ex']['O1'],method='spearman'):+.2f} IS→O2 {g['ex']['IS'].corr(g['ex']['O2'],method='spearman'):+.2f}")
        print(tf,a,' | '.join(s))
  pickle.dump(out,open('singles.pkl','wb'))
