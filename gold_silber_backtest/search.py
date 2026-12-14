import pickle,numpy as np,pandas as pd,itertools,time,sys
import os
D=pickle.load(open(os.environ.get('PREP','prep.pkl'),'rb'))
CFG={'D':dict(H=[1,2,3,5,10,20],split=('2013-12-31','2019-12-31'),minn=40),
     'W':dict(H=[1,2,4,8,13,26],split=('2007-12-31','2016-12-31'),minn=25),
     'M':dict(H=[1,2,3,6,12],split=('1999-12-31','2012-12-31'),minn=15),
     '4H':dict(H=[1,2,3,6,12,30],split=('2025-07-31','2026-03-31'),minn=30)}
CFG['1H']=dict(H=[1,2,4,8,24,48],split=('2025-07-31','2026-03-31'),minn=30)
CFG['30M']=dict(H=[1,2,4,8,16,48],split=('2026-11-05','2026-11-27'),minn=20)
if os.environ.get('PREP')=='prep_sp.pkl': CFG['D']['split']=('2007-12-31','2016-12-31'); CFG['W']['split']=('2007-12-31','2016-12-31')
COST={'gold':0.0005,'silver':0.001,'spx':0.0003}
def run(tf,asset):
    px,A=D[(tf,asset)]; cfg=CFG[tf]; c=px.close.values; T=len(c); lc=np.log(c)
    names=np.array(A.columns); X=A.values.astype(np.float32); K=X.shape[1]
    isr=(px.index<=cfg['split'][0])
    res=[]; ncomb=0
    for h in cfg['H']:
        f=np.full(T,np.nan); f[:-h]=lc[h:]-lc[:-h]
        m=isr&~np.isnan(f); fi=np.where(m,f,0).astype(np.float64); mu=f[m].mean()
        Xm=X*m[:,None]
        # Einzel + Paare (Matrix): n, Summe, Quadratsumme
        N=Xm.T@X; S=(Xm*fi[:,None]).T@X; Q=(Xm*(fi**2)[:,None]).T@X
        with np.errstate(all='ignore'):
            mean=S/N; sd=np.sqrt(Q/N-mean**2); neff=N/h
            t=(mean-mu)/(sd/np.sqrt(neff))
        t[neff<cfg['minn']]=np.nan
        iu=np.triu_indices(K)  # i<=j, i==j = Einzelbedingung
        tv=t[iu]; ok=~np.isnan(tv); ncomb+=ok.sum()
        for sign in (1,-1):
            sc=np.where(ok,sign*tv,-np.inf); top=np.argsort(sc)[::-1][:150]
            for k in top: res.append((h,sign,iu[0][k],iu[1][k],-1,tv[k],N[iu[0][k],iu[1][k]],mean[iu[0][k],iu[1][k]]-mu))
        # Tripel: Top-200 Paare (lang) x alle dritten Bedingungen
        sc=np.where(ok,tv,-np.inf); top=np.argsort(sc)[::-1][:200]
        for k in top:
            i,j=iu[0][k],iu[1][k]; pm=Xm[:,i]*X[:,j]
            n3=pm@X; s3=(pm*fi)@X; q3=(pm*fi**2)@X
            with np.errstate(all='ignore'):
                me=s3/n3; sd3=np.sqrt(q3/n3-me**2); t3=(me-mu)/(sd3/np.sqrt(n3/h))
            t3[n3/h<cfg['minn']]=np.nan; ncomb+=(~np.isnan(t3)).sum()
            for l in np.argsort(np.nan_to_num(t3,nan=-1e9))[::-1][:5]:
                res.append((h,1,i,j,l,t3[l],n3[l],me[l]-mu))
    R=pd.DataFrame(res,columns=['h','sign','i','j','l','t_is','n_is','ex_is'])
    R=R.sort_values('t_is',key=abs,ascending=False).drop_duplicates(['h','sign','i','j','l'])
    return R,names,ncomb
def sim(px,sig,h,cost,split):
    c=px.close.values; idx=px.index; trades=[]; k=0; T=len(c)
    while k<T-h:
        if sig[k]: trades.append((idx[k],c[k+h]/c[k]-1-cost)); k+=h
        else: k+=1
    tr=pd.DataFrame(trades,columns=['d','r'])
    def st(lo,hi):
        x=tr[(tr.d>lo)&(tr.d<=hi)].r; per=(idx>lo)&(idx<=hi)
        cc=px.close[per]; bh=(cc.shift(-h)/cc-1).mean()
        return len(x),x.mean() if len(x) else np.nan,(x>0).mean() if len(x) else np.nan,bh
    s0,s1=split
    return st(pd.Timestamp('1900'),pd.Timestamp(s0)),st(pd.Timestamp(s0),pd.Timestamp(s1)),st(pd.Timestamp(s1),pd.Timestamp('2100'))
if __name__=='__main__':
    tf,asset=sys.argv[1],sys.argv[2]; t0=time.time()
    R,names,ncomb=run(tf,asset)
    px,A=D[(tf,asset)]; X=A.values; cfg=CFG[tf]; rows=[]
    for r in R.itertuples():
        sig=X[:,r.i]&X[:,r.j]&(X[:,r.l] if r.l>=0 else True)
        (n0,m0,w0,b0),(n1,m1,w1,b1),(n2,m2,w2,b2)=sim(px,sig,r.h,COST[asset],cfg['split'])
        nm=' & '.join(dict.fromkeys([names[r.i],names[r.j]]+([names[r.l]] if r.l>=0 else [])))
        rows.append(dict(name=nm,h=r.h,sign=r.sign,t_is=r.t_is,n_IS=n0,IS=m0-b0,win_IS=w0,n_O1=n1,O1=m1-b1,win_O1=w1,n_O2=n2,O2=m2-b2,win_O2=w2,
                         rawIS=m0,rawO1=m1,rawO2=m2,bhO1=b1,bhO2=b2))
    out=pd.DataFrame(rows); out.to_pickle(f'res_{tf}_{asset}.pkl')
    print(tf,asset,'getestete Kombinationen:',ncomb,'Zeit %.0fs'%(time.time()-t0))
