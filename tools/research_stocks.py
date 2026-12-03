"""Stock strategy research: walk-forward test (design 2006-2016, unseen test 2017-today).

Daily adjusted closes from Yahoo Finance (free, no key). ETFs mainly, so the test isn't flattered by
picking today's winners (survivorship bias). Costs: 0.05% per buy or sell (spread; Canadian brokers
like Wealthsimple charge no commission). Canadian assets are in CAD, US in USD (no FX modelled).
Writes reports/stocks/research.json and prints a table.
"""
import json
import math
import os
import time
import datetime as dt

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "reports", "stocks", "prices.json")
SECTORS = ["XLK", "XLF", "XLV", "XLE", "XLI", "XLY", "XLP", "XLU", "XLB"]
ASSETS = ["SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "GLD", "XIU.TO", "XIC.TO"]
CASH = "SHY"
ALL = sorted(set(SECTORS + ASSETS + [CASH]))
COST = 0.0005
SPLIT = "2017-01-01"


def fetch(sym):
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1=1104537600&period2={int(time.time())}&interval=1d&includeAdjustedClose=true"
    j = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=30).json()["chart"]["result"][0]
    adj = j["indicators"]["adjclose"][0]["adjclose"]
    return {dt.datetime.utcfromtimestamp(t).strftime("%Y-%m-%d"): a for t, a in zip(j["timestamp"], adj) if a}


def prices():
    if os.path.exists(CACHE) and time.time() - os.path.getmtime(CACHE) < 86400:
        return json.load(open(CACHE))
    out = {}
    for s in ALL:
        out[s] = fetch(s)
        time.sleep(0.4)
    json.dump(out, open(CACHE, "w"))
    return out


def sma(xs, n, i):
    return sum(xs[i - n + 1:i + 1]) / n if i >= n - 1 else None


def rsi2(xs, i):
    g = l = 0.0
    for k in range(i - 1, i + 1):
        d = xs[k] - xs[k - 1]
        g += max(d, 0); l += max(-d, 0)
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def run(P, days, weights_fn):
    """weights_fn(i) -> {sym: weight}; rebalanced daily when weights change; equity curve with costs."""
    eq, w, curve = 1.0, {}, []
    for i in range(1, len(days)):
        d0, d1 = days[i - 1], days[i]
        r = sum(wt * (P[s][d1] / P[s][d0] - 1) for s, wt in w.items() if d0 in P[s] and d1 in P[s])
        eq *= 1 + r
        nw = weights_fn(i)
        if nw is not None and nw != w:
            turn = sum(abs(nw.get(s, 0) - w.get(s, 0)) for s in set(nw) | set(w))
            eq *= 1 - turn * COST
            w = nw
        curve.append((d1, eq))
    return curve


def stats(curve, a, b):
    pts = [(d, e) for d, e in curve if a <= d < b]
    if len(pts) < 50:
        return None
    yrs = (dt.date.fromisoformat(pts[-1][0]) - dt.date.fromisoformat(pts[0][0])).days / 365.25
    cagr = (pts[-1][1] / pts[0][1]) ** (1 / yrs) - 1
    peak, mdd = 0, 0
    for _, e in pts:
        peak = max(peak, e); mdd = max(mdd, 1 - e / peak)
    rets = [pts[k][1] / pts[k - 1][1] - 1 for k in range(1, len(pts))]
    mu = sum(rets) / len(rets); sd = math.sqrt(sum((x - mu) ** 2 for x in rets) / len(rets))
    return dict(cagr=round(cagr * 100, 1), max_dd=round(mdd * 100, 1), sharpe=round(mu / sd * math.sqrt(252), 2) if sd else 0)


def main():
    P = prices()
    days = sorted(set(P["SPY"]) & set(P[CASH]))
    days = [d for d in days if d >= "2006-01-03"]
    C = {s: [P[s].get(d) for d in days] for s in ALL}
    for s in ALL:  # forward-fill gaps (TSX holidays)
        last = None
        for k, v in enumerate(C[s]):
            if v is None:
                C[s][k] = last
            else:
                last = v
        for d, v in zip(days, C[s]):
            if v is not None:
                P[s][d] = v
    month_end = {i for i in range(len(days) - 1) if days[i][:7] != days[i + 1][:7]}

    def ok(s, i, n):
        return C[s][i] is not None and C[s][i - n] is not None if i >= n else False

    def ret(s, i, n):
        return C[s][i] / C[s][i - n] - 1

    strategies = {}
    strategies["Buy and hold S&P 500 (SPY)"] = lambda i: {"SPY": 1.0}
    strategies["Buy and hold TSX (XIC)"] = lambda i: {"XIC.TO": 1.0} if C["XIC.TO"][i] else {CASH: 1.0}

    def trend(sym):
        def f(i):
            m = sma(C[sym], 200, i)
            if m is None:
                return {CASH: 1.0}
            return {sym: 1.0} if C[sym][i] > m else {CASH: 1.0}
        return f
    strategies["S&P 500 above 200-day average, else cash"] = trend("SPY")
    strategies["Nasdaq 100 above 200-day average, else cash"] = trend("QQQ")

    def sector_rot(k, look):
        state = {"w": {CASH: 1.0}}
        def f(i):
            if i not in month_end or i < 210:
                return state["w"]
            ranked = sorted((s for s in SECTORS if ok(s, i, look)), key=lambda s: -ret(s, i, look))
            pick = [s for s in ranked[:k] if C[s][i] > sma(C[s], 200, i)]
            w = {s: 1 / k for s in pick}
            if len(pick) < k:
                w[CASH] = (k - len(pick)) / k
            state["w"] = w
            return w
        return f
    for k in (2, 3):
        for look in (63, 126, 252):
            strategies[f"Sector momentum: top {k} of 9 by {look // 21}-month gain (above 200-day)"] = sector_rot(k, look)

    def dual(pool, k, look):
        state = {"w": {CASH: 1.0}}
        def f(i):
            if i not in month_end or i < 260:
                return state["w"]
            ranked = sorted((s for s in pool if ok(s, i, look)), key=lambda s: -ret(s, i, look))
            pick = [s for s in ranked[:k] if ret(s, i, look) > ret(CASH, i, look)]
            w = {s: 1 / k for s in pick}
            if len(pick) < k:
                w[CASH] = (k - len(pick)) / k
            state["w"] = w
            return w
        return f
    POOL = ["SPY", "QQQ", "IWM", "EFA", "EEM", "TLT", "GLD", "XIU.TO"]
    for k in (1, 2, 3):
        strategies[f"Asset momentum: top {k} of US/TSX/world/bonds/gold by 12-month gain"] = dual(POOL, k, 252)
        strategies[f"Asset momentum: top {k} by 6-month gain"] = dual(POOL, k, 126)

    def rsi_dip(sym):
        state = {"in": False}
        def f(i):
            m = sma(C[sym], 200, i)
            if m is None or i < 5:
                return {CASH: 1.0}
            if state["in"]:
                if C[sym][i] > sma(C[sym], 5, i):
                    state["in"] = False
            elif C[sym][i] > m and rsi2(C[sym], i) < 10:
                state["in"] = True
            return {sym: 1.0} if state["in"] else {CASH: 1.0}
        return f
    strategies["Buy dips in an uptrend (2-day RSI under 10), S&P 500"] = rsi_dip("SPY")
    strategies["Buy dips in an uptrend (2-day RSI under 10), Nasdaq 100"] = rsi_dip("QQQ")
    strategies["Buy dips in an uptrend (2-day RSI under 10), TSX 60"] = rsi_dip("XIU.TO")

    rows = []
    end = days[-1]
    for name, fn in strategies.items():
        c = run(P, days, fn)
        a, b = stats(c, "2006-01-01", SPLIT), stats(c, SPLIT, "2100-01-01")
        rows.append(dict(strategy=name, design=a, test=b))
    json.dump(dict(as_of=end, split=SPLIT, cost=COST, rows=rows), open(os.path.join(ROOT, "reports", "stocks", "research.json"), "w"), indent=1)
    print(f"{'strategy':78} | design 2006-16: yr% maxDD sharpe | test 2017-{end[:4]}: yr% maxDD sharpe")
    for r in rows:
        a, b = r["design"], r["test"]
        print(f"{r['strategy'][:78]:78} | {a['cagr']:6.1f} {a['max_dd']:6.1f} {a['sharpe']:5.2f} | {b['cagr']:6.1f} {b['max_dd']:6.1f} {b['sharpe']:5.2f}")


if __name__ == "__main__":
    main()
