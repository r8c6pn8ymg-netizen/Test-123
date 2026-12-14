import json,pandas as pd,numpy as np,glob
U="/root/.claude/uploads/ee516aab-f771-5cec-8824-85e207d362b1/"
def oanda(pat):
    f=glob.glob(U+"*"+pat+".csv")[0]; d=pd.read_csv(f)
    d.index=pd.to_datetime(d.time,unit='s').dt.normalize(); return d[['open','high','low','close']]
def yh(s):
    d=json.load(open(f"y_{s}.json"))['chart']['result'][0]; q=d['indicators']['quote'][0]
    idx=pd.to_datetime(d['timestamp'],unit='s').normalize()
    df=pd.DataFrame({'open':q['open'],'high':q['high'],'low':q['low'],'close':q['close']},index=idx)
    df=df[~df.index.duplicated(keep='last')].dropna(subset=['close'])
    return df
MAC={'tnx':'^TNX','irx':'^IRX','fvx':'^FVX','dxy':'DX-Y.NYB','spx':'^GSPC','vix':'^VIX','oil':'CL=F','cop':'HG=F','tip':'TIP','ief':'IEF'}
def macro_daily():
    m=pd.DataFrame({k:yh(v).close for k,v in MAC.items()}).sort_index()
    m=m[m.index>='1960-01-01'].ffill()
    return m.shift(1)   # 1 Tag Verzögerung -> kein Look-ahead
def daily(asset):  # 'gold'/'silver'
    y=yh('GC=F' if asset=='gold' else 'SI=F')
    o=oanda('XAUUSD__1D' if asset=='gold' else 'XAGUSD__1D')
    return y,o
