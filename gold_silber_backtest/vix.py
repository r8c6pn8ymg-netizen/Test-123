import pandas as pd,numpy as np,glob,warnings; warnings.filterwarnings('ignore')
from data import yh
U="/root/.claude/uploads/ee516aab-f771-5cec-8824-85e207d362b1/"
spx=yh('^GSPC').close; vix=yh('^VIX').close; gold=yh('GC=F').close; silv=yh('SI=F').close
# Abgleich mit TradingView-CSV
tv=pd.read_csv(glob.glob(U+'*TVC_VIX__1D.csv')[0]); tv.index=pd.to_datetime(tv.time,unit='s').dt.normalize()
j=pd.concat([tv.close,vix],axis=1).dropna(); print(f'VIX TradingView vs Yahoo (2019-26): mittlere Abweichung {(j.iloc[:,0]-j.iloc[:,1]).abs().mean():.3f} Punkte, Korrelation {j.corr().iloc[0,1]:.4f}')
d=pd.DataFrame({'spx':spx,'vix':vix}).dropna(); d=d[d.index>='1990-01-02']
d['ret']=d.spx.pct_change()*100; d['exp']=d.vix.shift()/16; d=d.dropna()
d['ratio']=d.ret.abs()/d.exp
print(f'\nTEIL 1 – Stimmt "VIX/16 = erwartete Tagesbewegung"?  ({d.index[0].date()} – {d.index[-1].date()}, {len(d)} Tage)')
print(f' Ø erwartete Bewegung (VIX/16): {d.exp.mean():.2f}%   Ø tatsächliche |Bewegung|: {d.ret.abs().mean():.2f}%   Median Verhältnis: {d.ratio.median():.2f}')
print(f' Tage innerhalb 1x VIX/16: {(d.ratio<=1).mean()*100:.1f}%  (Theorie bei Normalverteilung 68%)')
print(f' Tage über 2x VIX/16:     {(d.ratio>2).mean()*100:.1f}%  (Theorie 4,6%)   über 3x: {(d.ratio>3).mean()*100:.2f}% (Theorie 0,27%)')
for lo,hi in [(0,15),(15,20),(20,30),(30,200)]:
    m=(d.vix.shift().reindex(d.index)>=lo)&(d.vix.shift().reindex(d.index)<hi)
    x=d[m]; print(f'  VIX {lo:>2}-{hi:<3}: erwartet Ø {x.exp.mean():.2f}%  tatsächlich Ø |Bew.| {x.ret.abs().mean():.2f}%  Std.abw. {x.ret.std():.2f}%  >2x: {(x.ratio>2).mean()*100:.1f}%  (n={len(x)})')
# TEIL 2: Signalwert
print('\nTEIL 2 – Was passiert NACH einem Tag mit Bewegung > 2x VIX/16?  (Ø Rendite danach, in %; Basis = alle Tage)')
F={}
for nm,s in [('S&P',spx),('Gold',gold),('Silber',silv)]:
    s=s.reindex(d.index).ffill()
    for h in [1,5,20]: F[(nm,h)]=(s.shift(-h)/s-1)*100
big_dn=(d.ratio>2)&(d.ret<0); big_up=(d.ratio>2)&(d.ret>0); abs2dn=(d.ret<-2)
for per,(lo,hi) in {'1990-2009':('1990','2009-12-31'),'2010-2026':('2010','2027')}.items():
    m=(d.index>=lo)&(d.index<=hi)
    print(f' --- {per}: großer Abwärtstag n={int((big_dn&m).sum())}, großer Aufwärtstag n={int((big_up&m).sum())}')
    for (nm,h),f in F.items():
        if nm!='S&P' and per=='1990-2009' and False: pass
        ff=f[m].dropna(); base=ff.mean()
        dn=ff[big_dn[m].reindex(ff.index)]; up=ff[big_up[m].reindex(ff.index)]; a2=ff[abs2dn[m].reindex(ff.index)]
        if len(dn)<5: continue
        t=lambda x:(x.mean()-base)/(ff.std()/np.sqrt(max(len(x)/h,1)))
        print(f'   {nm:6} +{h:>2}T: Basis {base:+.2f} | nach 2x-Abwärtstag {dn.mean():+.2f} (t={t(dn):+.1f}, Trefferq. {(dn>0).mean()*100:.0f}%) | nach 2x-Aufwärtstag {up.mean():+.2f} (t={t(up):+.1f}) | nach fixem -2%-Tag {a2.mean():+.2f}')
