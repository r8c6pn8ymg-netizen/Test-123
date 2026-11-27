"""Backtest der Pivotal-Points-Logik (identisch zu pivotal_points.pine).

Aufruf:  python3 research/pivotal_backtest.py <ordner mit Tages-CSVs aus TradingView>
CSV-Spalten: time, open, high, low, close, Volume  (TradingView-Export, Tageschart)

Ausgabe: je Signaltyp (1 Gap-Tag, 2 Linientest, 3 Base-Ausbruch) die Rendite nach
20/60/120 Handelstagen im Vergleich zu allen Tagen, Trefferquote, Trades mit Stopp
unter der Pivotal Price Line, plus Parameter-Vergleich (Gap-Größe, Volumen-Faktor).
"""
import glob
import os
import sys

import numpy as np
import pandas as pd

HORIZONS = (20, 60, 120)


def load(path):
    d = pd.read_csv(path)
    d.columns = [c.lower() for c in d.columns]
    d["date"] = pd.to_datetime(d["time"], unit="s") if np.issubdtype(d["time"].dtype, np.number) else pd.to_datetime(d["time"])
    d = d.sort_values("date").reset_index(drop=True)
    if "volume" not in d:
        d["volume"] = np.nan
    return d[["date", "open", "high", "low", "close", "volume"]]


def signals(d, gap=6.0, vol=1.5, vol_len=100, line_src="low", test_tol=2.0, min_test=3,
            min_base=5, max_base=60, fail=3.0, hold=False, true_gap=False):
    o, h, l, c, v = (d[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    avg = pd.Series(v).rolling(vol_len).mean().shift(1).to_numpy()
    out = []  # (index, type, line)
    active = False
    for i in range(1, len(d)):
        g = (o[i] / c[i - 1] - 1) * 100
        is_pp = (g >= gap and (not true_gap or l[i] > h[i - 1])
                 and avg[i] > 0 and v[i] / avg[i] >= vol and (not hold or c[i] > h[i - 1]))
        if is_pp:
            line = l[i] if line_src == "low" else c[i - 1] if line_src == "prevclose" else o[i]
            base_hi, pp_i, active, tested, broke = h[i], i, True, False, False
            out.append((i, 1, line))
            continue
        if not active:
            continue
        bars = i - pp_i
        if c[i] < line * (1 - fail / 100):
            active = False
            continue
        if not tested and bars >= min_test and l[i] <= line * (1 + test_tol / 100) and c[i] >= line:
            tested = True
            out.append((i, 2, line))
        if not broke and bars >= min_base and c[i] > base_hi:
            broke = True
            out.append((i, 3, line))
        if not broke:
            base_hi = max(base_hi, h[i])
        if bars >= max_base:
            active = False
    return out


def evaluate(datasets, **kw):
    rows, base = [], {H: [] for H in HORIZONS}
    for name, d in datasets.items():
        c, l = d.close.to_numpy(float), d.low.to_numpy(float)
        n = len(c)
        for H in HORIZONS:
            r = c[H:] / c[:-H] - 1
            base[H].extend(r[100:] * 100)
        for i, typ, line in signals(d, **kw):
            rec = {"asset": name, "date": d.date.iloc[i], "typ": typ}
            for H in HORIZONS:
                rec[f"r{H}"] = (c[i + H] / c[i] - 1) * 100 if i + H < n else np.nan
            # Trade: Einstieg Schluss Signaltag, Stopp Schluss unter Linie −fail %, sonst Ausstieg nach 60 Tagen
            stop = line * (1 - kw.get("fail", 3.0) / 100)
            exit_r = np.nan
            for j in range(i + 1, min(i + 61, n)):
                if c[j] < stop:
                    exit_r = (c[j] / c[i] - 1) * 100
                    break
            else:
                j = min(i + 60, n - 1)
                exit_r = (c[j] / c[i] - 1) * 100 if j > i else np.nan
            rec["trade"] = exit_r
            rows.append(rec)
    return pd.DataFrame(rows), {H: float(np.nanmean(base[H])) for H in HORIZONS}


def summary(sig, base):
    names = {1: "1 Gap-Tag", 2: "2 Linientest", 3: "3 Base-Ausbruch"}
    out = []
    for t in (1, 2, 3):
        s = sig[sig.typ == t]
        if s.empty:
            continue
        row = {"Signal": names[t], "Anzahl": len(s)}
        for H in HORIZONS:
            row[f"Ø {H}T %"] = round(s[f"r{H}"].mean(), 1)
            row[f"Edge {H}T"] = round(s[f"r{H}"].mean() - base[H], 1)
        row["Treffer 60T %"] = round((s.r60 > 0).mean() * 100)
        row["Trade Ø %"] = round(s.trade.mean(), 1)
        row["Trade Treffer %"] = round((s.trade > 0).mean() * 100)
        out.append(row)
    return pd.DataFrame(out)


def main(folder):
    files = sorted(glob.glob(os.path.join(folder, "*.csv")))
    data = {os.path.basename(f).rsplit(".", 1)[0]: load(f) for f in files}
    data = {k: v for k, v in data.items() if v.volume.notna().sum() > 200}
    print(f"{len(data)} Datensätze mit Volumen")
    sig, base = evaluate(data)
    print("Basis (alle Tage):", {f"{H}T": round(v, 1) for H, v in base.items()})
    print(summary(sig, base).to_string(index=False))
    print("\nParameter-Vergleich (Signal 1, Edge nach 60 Tagen):")
    for gap in (4, 6, 8, 10):
        line = []
        for vol in (1.5, 2.0, 3.0):
            s, b = evaluate(data, gap=gap, vol=vol)
            s1 = s[s.typ == 1]
            line.append(f"Vol≥{vol}×: n={len(s1):4} Edge {s1.r60.mean() - b[60]:+5.1f}")
        print(f"Gap≥{gap:>2}%  " + " | ".join(line))
    sig.to_csv(os.path.join(folder, "_pivotal_signals.csv"), index=False)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "pivotal_data"))
