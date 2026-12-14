import pandas as pd,numpy as np,sys
for tf in sys.argv[1:]:
    R=pd.read_pickle(f'res_{tf}_spx.pkl')
    for sign,nm in [(1,'LONG'),(-1,'SHORT')]:
        L=R[(R.sign==sign)&(R.n_IS>=10)]
        print(f'\n=== S&P {tf} {nm}: Top-100 IS je Haltedauer -> Vorteil ggü. Basis (je Trade, nach Kosten) in %')
        for h,g in L.groupby('h'):
            g=g.sort_values('t_is',ascending=(sign==-1)).head(100); o1=g[g.n_O1>=5]; o2=g[g.n_O2>=5]
            f=lambda x: sign*x
            print(f' h={h:>2}: IS {f(g.IS).mean()*100:6.2f} | OOS1 {f(o1.O1).mean()*100:6.2f} pos {(f(o1.O1)>0).mean()*100:3.0f}% | OOS2 {f(o2.O2).mean()*100:6.2f} pos {(f(o2.O2)>0).mean()*100:3.0f}%')
