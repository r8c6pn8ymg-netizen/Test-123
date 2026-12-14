from extra import *
def ev(px,pos,a,P,ppy,short=False):
    if short:  # Long wenn grün, sonst Short
        r=px.close.pct_change().shift(-1).fillna(0); p=pos.astype(float)*2-1
        tr=p.diff().abs().fillna(1)/2; sr=p*r-tr*COST[a]/2; out={}
        for nm,(lo,hi) in P.items():
            m=(px.index>lo)&(px.index<=hi); x=sr[m]; eq=(1+x).cumprod()
            out[nm]=dict(CAGR=eq.iloc[-1]**(ppy/len(x))-1,Sharpe=x.mean()/x.std()*np.sqrt(ppy),MaxDD=(eq/eq.cummax()-1).min())
        return pd.DataFrame(out).T
    return evaluate(px,pos,COST[a],P,ppy)
ppy,P,_=CF['W']
for a in ['gold','silver']:
    px,_=D[('W',a)]; ix=px.index; c=px.close
    y={k:asof(ix,k) for k in ['tnx','y2','y1','irx','fvx']}
    base=y['tnx']<y['tnx'].shift(26)
    print(f'\n======== {a.upper()} Woche | Sharpe je Periode IS/O1/O2 (Buy&Hold in Klammern), CAGR gesamt')
    def line(nm,pos,short=False):
        e=ev(px,pos,a,P,ppy,short); g=ev(px,pos,a,{'ALL':('1900','2027')},ppy,short)
        bh=evaluate(px,pos,COST[a],P,ppy)['BH_Sh'] 
        print(f'{nm:42}'+' '.join(f"{e.loc[p,'Sharpe']:5.2f}({bh[p]:.2f})" for p in P)+f" | CAGR {g.loc['ALL','CAGR']*100:5.1f}%  MaxDD {g.loc['ALL','MaxDD']*100:4.0f}%")
    for k,nm in [('tnx','10J'),('fvx','5J'),('y2','2J (Näherung)'),('y1','1J (Näherung)'),('irx','3M')]:
        line(f'{nm}-Zins < vor 26W',y[k]<y[k].shift(26))
    s=y['tnx']-y['y2']; line('Spread 10J-2J steiler als vor 26W',s>s.shift(26))
    line('Buy & Hold',pd.Series(True,index=ix))
    line('10J-Regel: Long grün / SHORT sonst',base,short=True)
    m=ema(c,12)-ema(c,26); si=ema(m,9)
    line('10J-Regel UND MACD>Signal',base&(m>si))
    line('10J-Regel ODER MACD>Signal',base|(m>si))
    mb=c.rolling(20).mean(); line('10J-Regel UND Kurs>BB-Mitte(20)',base&(c>mb))
    line('10J-Regel ODER Kurs>EMA ~10M',base|(c>ema(c,43)))
