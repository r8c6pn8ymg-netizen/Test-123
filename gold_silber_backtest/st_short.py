from strat import *
P={'IS 2000-13':('1999','2013-12-31'),'OOS1 14-19':('2013-12-31','2019-12-31'),'OOS2 20-26':('2019-12-31','2027')}
for a in ['gold','silver']:
    px,A=D[('D',a)]; ibs=(px.close-px.low)/(px.high-px.low)
    tests={
     'IBS<0.2, 1 Tag':hold(A['IBS<0.2'],1),
     'IBS<0.2, 2 Tage':hold(A['IBS<0.2'],2),
     'Ret1 Rang<20%, 1 Tag':hold(A['Ret1 Rang<20%'],1),
     '10J-Zins fällt(2), 1 Tag':hold(A['10J-Zins fällt (2)'],1),
     'IBS<0.2 & 10J fällt(2), 1 Tag':hold(A['IBS<0.2']&A['10J-Zins fällt (2)'],1),
     'IBS<0.2 & C>EMA200, 1 Tag':hold(A['IBS<0.2']&A['C>EMA200'],1),
     'RSI2<10, 3 Tage':hold(A['RSI2<10'],3),
    }
    for nm,pos in tests.items():
        print(f'\n--- {a.upper()} | {nm}'); print(evaluate(px,pos,COST[a],P,252).round(3).to_string())
