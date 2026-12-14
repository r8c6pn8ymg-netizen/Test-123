import json,pickle,pandas as pd,numpy as np,warnings; warnings.filterwarnings('ignore')
from data import yh,macro_daily
from feats import build
md=macro_daily(); gold=yh('GC=F').close
def asof(s,idx): return s.reindex(s.index.union(idx)).ffill().reindex(idx)
out={}
sp=yh('^GSPC'); sp=sp[sp.index>='1990-01-01']; sp=sp[sp.high>sp.low]
ix=sp.index; out[('D','spx')]=(sp,build(sp,md.reindex(md.index.union(ix)).ffill().reindex(ix),asof(gold.shift(1),ix).bfill(),'D'))
w=sp.resample('W-FRI').agg({'open':'first','high':'max','low':'min','close':'last'}).dropna(); w=w[w.index<'2026-12-12']
out[('W','spx')]=(w,build(w,md.reindex(md.index.union(w.index)).ffill().reindex(w.index),asof(gold.shift(1),w.index).bfill(),'W'))
d=json.load(open('h_ES=F.json'))['chart']['result'][0]; q=d['indicators']['quote'][0]
h=pd.DataFrame({k:q[k] for k in ['open','high','low','close']},index=pd.to_datetime(d['timestamp'],unit='s')).dropna()
h4=h.resample('4h').agg({'open':'first','high':'max','low':'min','close':'last'}).dropna()
day=h4.index.normalize()
ud=day.unique(); m_=md.reindex(md.index.union(ud)).ffill().reindex(ud); mac=m_.reindex(day); mac.index=h4.index
g=asof(gold.shift(1),ud).reindex(day); g.index=h4.index
out[('4H','spx')]=(h4,build(h4,mac,g.bfill(),'D'))
for k,(p,A) in out.items(): print(k,p.index[0],p.index[-1],len(p),A.shape[1])
pickle.dump(out,open('prep_sp.pkl','wb'))
