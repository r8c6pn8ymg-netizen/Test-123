import pandas as pd,numpy as np
pd.set_option('display.width',250); pd.set_option('display.max_colwidth',70)
for tf in 'DWM':
  for a in ['gold','silver']:
    R=pd.read_pickle(f'res_{tf}_{a}.pkl'); L=R[(R.sign==1)&(R.n_IS>=10)]
    print(f'\n=== {tf} {a}: Long-Kandidaten {len(L)}')
    for h,g in L.groupby('h'):
        g=g.sort_values('t_is',ascending=False).head(100)
        o1=g[g.n_O1>=5]; o2=g[g.n_O2>=5]
        print(f' h={h:>2}: IS-Excess {g.IS.mean()*100:6.2f}%  | OOS1 Excess {o1.O1.mean()*100:6.2f}% pos {(o1.O1>0).mean()*100:3.0f}%  | OOS2 Excess {o2.O2.mean()*100:6.2f}% pos {(o2.O2>0).mean()*100:3.0f}%')
