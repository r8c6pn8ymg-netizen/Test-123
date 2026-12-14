import pickle,numpy as np,pandas as pd,warnings; warnings.filterwarnings('ignore')
from feats import ema
D=pickle.load(open('prep.pkl','rb'))
pd.set_option('display.width',250)
COST={'gold':0.0005,'silver':0.001}
def evaluate(px,pos,cost,periods,ppy):
    """pos: 0/1 Position am Bar-Schluss t -> Rendite t..t+1"""
    r=px.close.pct_change().shift(-1).fillna(0); p=pos.astype(float)
    tr=p.diff().abs().fillna(p.iloc[0])
    sr=p*r-tr*cost/2
    out={}
    for nm,(lo,hi) in periods.items():
        m=(px.index>lo)&(px.index<=hi); s=sr[m]; b=r[m]
        def met(x):
            eq=(1+x).cumprod(); yrs=len(x)/ppy
            return dict(CAGR=eq.iloc[-1]**(1/yrs)-1, Sharpe=x.mean()/x.std()*np.sqrt(ppy) if x.std()>0 else 0, MaxDD=(eq/eq.cummax()-1).min())
        a,bb=met(s),met(b)
        out[nm]=dict(CAGR=a['CAGR'],BH_CAGR=bb['CAGR'],Sharpe=a['Sharpe'],BH_Sh=bb['Sharpe'],MaxDD=a['MaxDD'],BH_DD=bb['MaxDD'],Expo=p[m].mean(),Trades=int(tr[m].sum()/2))
    return pd.DataFrame(out).T
def hold(sig,h):  # nach Signal h Bars halten
    s=sig.astype(int).values; p=np.zeros(len(s)); k=0
    while k<len(s):
        if s[k]: p[k:k+h]=1; k+=h
        else: k+=1
    return pd.Series(p,index=sig.index)
