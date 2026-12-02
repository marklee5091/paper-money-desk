"""Meme-coin timing research: four pre-declared rules, picked on 2024, judged on 2025-today."""
import sys, datetime as dt
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backtest as B, research_crypto as RC
MEMES = ["DOGE", "SHIB", "PEPE", "FLOKI", "BONK", "WIF", "BOME", "PEOPLE", "MEME", "TURBO", "NEIRO", "1000SATS", "ORDI", "PNUT", "TRUMP", "PENGU"]
data = {s: B.klines(s) for s in MEMES + ["BTC"]}
rows = {}
for s, ks in data.items():
    for k in ks: rows.setdefault(B.day(k[0]), {})[s] = (k[1], k[4])
dates = sorted(rows); U = MEMES
sma = lambda c, n: sum(c[-n:]) / n
def strat(n=50, btc_filter=False, top=None, look=30):
    def f(hist, D):
        if btc_filter:
            b = hist.get("BTC", [])
            if len(b) < 50 or b[-1] <= sma(b, 50): return {}
        elig = [s for s in U if s in hist and len(hist[s]) >= max(60, n)]
        on = [s for s in elig if hist[s][-1] > sma(hist[s], n)]
        if top:
            on = sorted(on, key=lambda s: -(hist[s][-1] / hist[s][-1 - look] - 1) if len(hist[s]) > look else 0)[:top]
            return {s: 1 / top for s in on}
        return {s: 1 / len(elig) for s in on} if elig else {}
    return f
P = [("2024 (design)", dt.date(2024, 1, 1), dt.date(2024, 12, 31)), ("2025-now (unseen)", dt.date(2025, 1, 1), dt.date(2099, 1, 1))]
tests = [("A. Each coin above 50-day", strat(50)), ("B. A + only while BTC above its 50-day", strat(50, True)),
         ("C. B, top 3 by 30-day momentum", strat(50, True, 3)), ("D. Each coin above 20-day + BTC filter", strat(20, True))]
import json
out = []
for label, fn in tests:
    res, row = [], dict(label=label)
    for pl, lo, hi in P:
        c, turn = RC.simulate(dates, rows, fn, lo, hi, rebalance="daily")
        st = RC.stats(c); res.append(f"{pl}: {st['ret']:+5.0f}%  drop -{st['maxdd']:.0f}%  Sharpe {st['sharpe']:.2f}")
        row["design" if pl.startswith("2024") else "test"] = st
    out.append(row)
    print(f"{label:42} | " + " | ".join(res))
d = os.path.join(B.ROOT, "reports", "backtest")
json.dump(out, open(os.path.join(d, "memes.json"), "w"), indent=1)
