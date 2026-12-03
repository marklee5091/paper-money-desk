"""Day-trading research: intraday rules on ~2 years of hourly bars (Yahoo, free). Flat every night.
Design = first half of the data, test = second half (unseen). Cost 0.01% per side (index-ETF spread; generous to day trading).
Rules tested (all enter and exit the same day):
  - Intraday momentum: first hour up -> long the last bar to the close (down -> short / or skip)
  - Opening drive: first hour up -> long 10:30 to close
  - Gap fade: open gaps down > X% -> buy the open, sell the close (and gap-up short)
  - Buy the open / sell the close every day (baseline) and overnight hold (comparison, not day trading)
"""
import datetime as dt
import json
import os
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYMS = ["SPY", "QQQ", "IWM", "XIU.TO"]
COST = 0.0001


def bars(sym):
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=730d&interval=1h"
    j = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=30).json()["chart"]["result"][0]
    off = j["meta"].get("gmtoffset", -18000)
    q = j["indicators"]["quote"][0]
    days = {}
    for t, o, c in zip(j["timestamp"], q["open"], q["close"]):
        if o is None or c is None:
            continue
        local = dt.datetime.fromtimestamp(t + off, dt.timezone.utc)
        days.setdefault(local.strftime("%Y-%m-%d"), []).append((local.strftime("%H:%M"), o, c))
    return [(d, sorted(v)) for d, v in sorted(days.items()) if len(v) >= 6]


def trades(days, rule):
    """rule(prev_close, day_bars) -> list of (direction, entry, exit) or None. Returns daily returns (0 when flat)."""
    out, prev = [], None
    for d, b in days:
        r = 0.0
        if prev is not None:
            t = rule(prev, b)
            if t:
                side, a, z = t
                r = side * (z / a - 1) - 2 * COST
        out.append((d, r))
        prev = b[-1][2]
    return out


def stats(rs):
    n = len(rs)
    active = [r for r in rs if r != 0]
    tot = 1.0
    peak = mdd = 0
    for r in rs:
        tot *= 1 + r
        peak = max(peak, tot); mdd = max(mdd, 1 - tot / peak)
    yrs = n / 252
    wins = sum(1 for r in active if r > 0)
    return dict(ret=round((tot ** (1 / yrs) - 1) * 100, 1) if yrs else 0, max_dd=round(mdd * 100, 1),
                trades=len(active), win=round(wins / len(active) * 100) if active else None)


def main():
    rules = {
        "Intraday momentum, long+short (first hour sets direction of the last bar)":
            lambda p, b: ((1 if b[0][2] > p else -1), b[-2][2], b[-1][2]),
        "Intraday momentum, long only":
            lambda p, b: (1, b[-2][2], b[-1][2]) if b[0][2] > p else None,
        "Opening drive: first hour up -> hold to close":
            lambda p, b: (1, b[0][2], b[-1][2]) if b[0][2] > b[0][1] else None,
        "Opening drive, long+short":
            lambda p, b: ((1 if b[0][2] > b[0][1] else -1), b[0][2], b[-1][2]),
        "Gap down over 0.5%: buy open, sell close":
            lambda p, b: (1, b[0][1], b[-1][2]) if b[0][1] < p * 0.995 else None,
        "Gap up over 0.5%: short open, cover close":
            lambda p, b: (-1, b[0][1], b[-1][2]) if b[0][1] > p * 1.005 else None,
        "Every day: buy open, sell close (baseline)":
            lambda p, b: (1, b[0][1], b[-1][2]),
    }
    res = []
    print(f"{'rule':72} {'sym':6} | design: yr% maxDD trades win% | test: yr% maxDD trades win%")
    for sym in SYMS:
        days = bars(sym)
        half = len(days) // 2
        split = days[half][0]
        for name, fn in rules.items():
            rs = [r for _, r in trades(days, fn)]
            a, t = stats(rs[:half]), stats(rs[half:])
            res.append(dict(rule=name, sym=sym, split=split, design=a, test=t))
            print(f"{name[:72]:72} {sym:6} | {a['ret']:6.1f} {a['max_dd']:5.1f} {a['trades']:4} {a['win']}% | {t['ret']:6.1f} {t['max_dd']:5.1f} {t['trades']:4} {t['win']}%")
        # comparison: hold overnight only, and just holding
        on = []
        for k in range(1, len(days)):
            on.append(days[k][1][0][1] / days[k - 1][1][-1][2] - 1 - 2 * COST)
        a, t = stats(on[:half]), stats(on[half:])
        print(f"{'(not day trading) hold overnight only':72} {sym:6} | {a['ret']:6.1f} {a['max_dd']:5.1f} | {t['ret']:6.1f} {t['max_dd']:5.1f}")
        hold = [days[k][1][-1][2] / days[k - 1][1][-1][2] - 1 for k in range(1, len(days))]
        a, t = stats(hold[:half]), stats(hold[half:])
        print(f"{'(not day trading) just hold':72} {sym:6} | {a['ret']:6.1f} {a['max_dd']:5.1f} | {t['ret']:6.1f} {t['max_dd']:5.1f}   split {split}")
    os.makedirs(os.path.join(ROOT, "reports", "stocks"), exist_ok=True)
    json.dump(res, open(os.path.join(ROOT, "reports", "stocks", "daytrade_research.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
