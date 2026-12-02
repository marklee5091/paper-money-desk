"""Bitcoin trend on daily vs 4-hour bars (one-bar delay, 0.36% per switch). Picked: daily 50-day."""
import sys, json, os, datetime as dt
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest as B, research_crypto2 as R2
h4 = R2.klines_4h("BTC"); d1 = B.klines("BTC")
def run(bars, n, lo, hi, cost=0.0036):
    c = [b[4] for b in bars]; t = [B.day(b[0]) for b in bars]
    val, pos, curve, pend, sw = 1.0, 0, [], None, 0
    for i in range(1, len(c)):
        if lo <= t[i] <= hi and pos: val *= c[i] / c[i-1]
        if pend is not None:                      # act one bar after the signal
            if pend != pos:
                if lo <= t[i] <= hi: val *= 1 - cost; sw += 1
                pos = pend
            pend = None
        if lo <= t[i] <= hi: curve.append(val)
        if i >= n: pend = 1 if c[i] > sum(c[i-n+1:i+1]) / n else 0
    return (curve[-1]-1)*100, B.max_dd([1.0]+curve), sw
D = (dt.date(2021,1,1), dt.date(2023,12,31)); T = (dt.date(2024,1,1), dt.date(2099,1,1))
print("bars   N     ~days | 2021-23           | 2024-now (unseen)")
for name, bars, ns, per_day in (("daily", d1, (20, 50, 100), 1), ("4-hour", h4, (60, 120, 300, 600), 6), ("hourly-ish via 4h N=30", h4, (30,), 6)):
    for n in ns:
        a = run(bars, n, *D); b = run(bars, n, *T)
        print(f"{name:7} {n:4} {n/per_day:6.0f}d | {a[0]:+5.0f}% dd -{a[1]:.0f}% sw {a[2]:4} | {b[0]:+5.0f}% dd -{b[1]:.0f}% sw {b[2]}")
