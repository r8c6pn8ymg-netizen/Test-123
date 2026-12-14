import pandas as pd,numpy as np
def ema(x,n): return x.ewm(span=n,adjust=False,min_periods=n).mean()
def rsi(c,n):
    d=c.diff(); up=d.clip(lower=0).ewm(alpha=1/n,adjust=False).mean(); dn=(-d.clip(upper=0)).ewm(alpha=1/n,adjust=False).mean()
    return 100-100/(1+up/dn)
def prank(x,w):  # Perzentil-Rang im rollierenden Fenster (nur Vergangenheit)
    return x.rolling(w,min_periods=w//2).rank(pct=True)
def build(px,mac,other,tf):
    """px: open/high/low/close des Assets; mac: Makro (bereits verzögert, gleicher Index); other: Close des anderen Metalls"""
    c,h,l=px.close,px.high,px.low
    F={}
    if tf=='D': Ls=[3,5,10,20,50,100,200]; R=[1,2,3,5,10,20,60]; W=756; rs=[2,3,5,14]
    elif tf=='W': Ls=[4,8,13,26,52,104]; R=[1,2,4,8,13,26,52]; W=260; rs=[2,3,5,14]
    else: Ls=[3,6,10,12,24,36]; R=[1,3,6,12,24]; W=120; rs=[3,6,14]
    def add(n,s): F[n]=s.fillna(False).astype(bool) if s.dtype==bool else s
    for n in Ls:
        e=ema(c,n); add(f'C>EMA{n}',c>e); add(f'C<EMA{n}',c<e)
    for i,a in enumerate(Ls):
        for b in Ls[i+1:]:
            ea,eb=ema(c,a),ema(c,b); add(f'EMA{a}>EMA{b}',ea>eb); add(f'EMA{a}<EMA{b}',ea<eb)
            add(f'XUP EMA{a}/{b}',(ea>eb)&(ea.shift()<=eb.shift())); add(f'XDN EMA{a}/{b}',(ea<eb)&(ea.shift()>=eb.shift()))
    for n in rs:
        r=rsi(c,n)
        for t in [10,20,30,40]: add(f'RSI{n}<{t}',r<t)
        for t in [60,70,80,90]: add(f'RSI{n}>{t}',r>t)
    for n in R:
        pr=prank(np.log(c/c.shift(n)),W)
        for q in [.05,.1,.2,.33]: add(f'Ret{n} Rang<{int(q*100)}%',pr<q)
        for q in [.67,.8,.9,.95]: add(f'Ret{n} Rang>{int(q*100)}%',pr>q)
    for n in Ls:
        add(f'Neues {n}-Hoch',c>=h.rolling(n).max()); add(f'Neues {n}-Tief',c<=l.rolling(n).min())
    dn=(c<c.shift()).astype(int); up=(c>c.shift()).astype(int)
    for k in [2,3,4,5]:
        add(f'{k}x rot in Folge',dn.rolling(k).sum()==k); add(f'{k}x grün in Folge',up.rolling(k).sum()==k)
    ibs=(c-l)/(h-l).replace(0,np.nan)
    if tf!='M': add('IBS<0.2',ibs<.2); add('IBS>0.8',ibs>.8)
    lr=np.log(c).diff(); vol=lr.rolling(20 if tf=='D' else 13 if tf=='W' else 6).std(); vr=prank(vol,W)
    add('Vola hoch (>80%)',vr>.8); add('Vola tief (<20%)',vr<.2)
    dist=prank(c/ema(c,Ls[-2])-1,W); add('Weit unter EMA (Rang<10%)',dist<.1); add('Weit über EMA (Rang>90%)',dist>.9)
    # ---------- Makro ----------
    m=mac
    curve=m.tnx-m.irx
    MR=R[1:5]
    for n in MR:
        d=m.tnx-m.tnx.shift(n); add(f'10J-Zins fällt ({n})',d<0); add(f'10J-Zins steigt ({n})',d>0)
        p=prank(d,W); add(f'10J-Zins stark fallend ({n})',p<.2); add(f'10J-Zins stark steigend ({n})',p>.8)
        dc=curve-curve.shift(n); add(f'Kurve steiler ({n})',dc>0); add(f'Kurve flacher ({n})',dc<0)
        dd=np.log(m.dxy/m.dxy.shift(n)); add(f'Dollar fällt ({n})',dd<0); add(f'Dollar steigt ({n})',dd>0)
        pd_=prank(dd,W); add(f'Dollar stark fallend ({n})',pd_<.2); add(f'Dollar stark steigend ({n})',pd_>.8)
        sr=np.log(m.spx/m.spx.shift(n)); add(f'S&P fällt ({n})',sr<0); add(f'S&P steigt ({n})',sr>0)
        o=np.log(m.oil/m.oil.shift(n)); add(f'Öl steigt ({n})',o>0); add(f'Öl fällt ({n})',o<0)
        be=np.log(m.tip/m.ief); dbe=be-be.shift(n); add(f'Inflationserw. steigt ({n})',dbe>0); add(f'Inflationserw. fällt ({n})',dbe<0)
        r3=m.irx-m.irx.shift(n); add(f'3M-Zins fällt ({n})',r3<0); add(f'3M-Zins steigt ({n})',r3>0)
        cg=np.log(m.cop/c); dcg=cg-cg.shift(n); add(f'Kupfer/Gold steigt ({n})',dcg>0); add(f'Kupfer/Gold fällt ({n})',dcg<0)
        oth=np.log(other/other.shift(n)); add(f'Anderes Metall steigt ({n})',oth>0); add(f'Anderes Metall fällt ({n})',oth<0)
    add('Kurve invertiert (10J<3M)',curve<0); add('Kurve normal (>0)',curve>0); add('Kurve steil (>1.5)',curve>1.5)
    for n in Ls[2:5]:
        add(f'Dollar<EMA{n}',m.dxy<ema(m.dxy,n)); add(f'Dollar>EMA{n}',m.dxy>ema(m.dxy,n))
        add(f'10J<EMA{n}',m.tnx<ema(m.tnx,n)); add(f'10J>EMA{n}',m.tnx>ema(m.tnx,n))
        add(f'S&P<EMA{n}',m.spx<ema(m.spx,n)); add(f'S&P>EMA{n}',m.spx>ema(m.spx,n))
    dd=m.spx/m.spx.cummax()-1; add('S&P >10% unter Hoch',dd<-.1); add('S&P >20% unter Hoch',dd<-.2)
    add('VIX>25',m.vix>25); add('VIX>30',m.vix>30); add('VIX<15',m.vix<15)
    vk=prank(m.vix,W); add('VIX Rang>90%',vk>.9)
    add('Realzins-Proxy: 10J - 3M <0 & Zins fällt', (curve<0)&(m.tnx<m.tnx.shift(MR[1])))
    gsr=c/other if c.mean()>other.mean() else other/c
    g=prank(gsr,W); add('Gold/Silber-Ratio hoch (>80%)',g>.8); add('Gold/Silber-Ratio tief (<20%)',g<.2)
    g2=gsr/gsr.shift(MR[1]); add('Gold/Silber-Ratio steigt',g2>1); add('Gold/Silber-Ratio fällt',g2<1)
    idx=c.index
    if tf=='D':
        for d,nm in enumerate(['Mo','Di','Mi','Do','Fr']): add(f'Wochentag {nm}',pd.Series(idx.dayofweek==d,index=idx))
    for mo in range(1,13): add(f'Monat {mo}',pd.Series(idx.month==mo,index=idx))
    out=pd.DataFrame({k:(v.fillna(False) if v.dtype==object else v) for k,v in F.items()},index=idx)
    return out.fillna(False).astype(bool)
