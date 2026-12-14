import json,pickle,pandas as pd,warnings; warnings.filterwarnings('ignore')
from data import yh,macro_daily
from feats import build
md=macro_daily(); gold=yh('GC=F').close.shift(1)
out={}
for key,f,rule in [('1H','h_ES=F.json',None),('30M','m30_ES=F.json',None)]:
    d=json.load(open(f))['chart']['result'][0]; q=d['indicators']['quote'][0]
    h=pd.DataFrame({k:q[k] for k in ['open','high','low','close']},index=pd.to_datetime(d['timestamp'],unit='s')).dropna()
    h=h[~h.index.duplicated()]; h=h[h.high>h.low]
    day=h.index.normalize(); ud=day.unique()
    mac=md.reindex(md.index.union(ud)).ffill().reindex(ud).reindex(day); mac.index=h.index
    g=gold.reindex(gold.index.union(ud)).ffill().reindex(ud).reindex(day); g.index=h.index
    out[(key,'spx')]=(h,build(h,mac,g.bfill(),'D'))
    print(key,h.index[0],h.index[-1],len(h))
pickle.dump(out,open('prep_sp2.pkl','wb'))
