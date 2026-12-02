"""Does the breakout desk do better with more coins, or on 4-hour bars?

Pre-declared tests (no tuning): the desk's exact breakout rules on
  1. 12 desk coins, daily bars (current desk)
  2. 38 coins, daily bars (adds 24 large coins incl. delisted MATIC/FTT)
  3. 12 desk coins, 4-hour bars
  4. 38 coins, 4-hour bars
Same risk rules, fees, slippage and market filter (crypto-regime-analyzer calculators, daily).
Split: design 2021-2023 vs unseen 2024-today, reported separately.
Run via: python tools/run.py tools/research_crypto2.py
"""
import datetime as dt
import json
import os
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import backtest as B  # noqa: E402
import paper as P  # noqa: E402

R = P.RULES
MORE = ["AAVE", "ALGO", "APT", "ARB", "ATOM", "BCH", "ETC", "FIL", "GRT", "HBAR", "ICP", "INJ", "LDO", "OP",
        "SHIB", "STX", "TIA", "TRX", "UNI", "XLM", "XTZ", "SAND", "MANA", "CRV", "MATIC", "FTT"]
BIG = B.DESK + MORE


def klines_4h(sym):
    path = os.path.join(B.CACHE, f"{sym}_4h.json")
    if os.path.exists(path) and (dt.datetime.now().timestamp() - os.path.getmtime(path)) < 20 * 3600:
        return json.load(open(path))
    out, start = [], int(dt.datetime(2020, 6, 1, tzinfo=dt.timezone.utc).timestamp() * 1000)
    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    while True:
        url = f"https://data-api.binance.vision/api/v3/klines?symbol={sym}USDT&interval=4h&limit=1000&startTime={start}"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "backtest/1.0"}), timeout=30) as r:
            rows = json.load(r)
        if not rows:
            break
        out += [[k[0] // 1000, float(k[1]), float(k[2]), float(k[3]), float(k[4]), 0.0, float(k[5])] for k in rows if k[6] < now_ms]
        if len(rows) < 1000:
            break
        start = rows[-1][0] + 4 * 3600 * 1000
    json.dump(out, open(path, "w"))
    return out


def daily_regimes(daily, universe):
    """date -> zone, computed after each day's close with the skill's calculators."""
    idx = {s: {B.day(k[0]): i for i, k in enumerate(daily[s])} for s in universe if s in daily}
    out = {}
    for D in sorted(idx["BTC"]):
        if D < B.START - dt.timedelta(days=2):
            continue
        closes = {s: [k[4] for k in daily[s][max(0, idx[s][D] - 399):idx[s][D] + 1]] for s in idx if D in idx[s]}
        out[D] = B.regime(closes)[0]
    return out


def run_bars(universe, bars, regimes, bar_h):
    fee, slip = R["fee_pct"] / 100, R["slippage_pct"] / 100
    hold_bars = int(R["max_hold_days"] * 24 / bar_h)
    idx = {s: {k[0]: i for i, k in enumerate(bars[s])} for s in universe if s in bars}
    start_ts = int(dt.datetime.combine(B.START, dt.time(), dt.timezone.utc).timestamp())
    times = sorted({t for s in idx for t in idx[s] if t >= start_ts})
    last_ts = {s: max(idx[s]) for s in idx}
    cash, pos, closed, pending = B.START_CASH, [], [], []
    curve = []
    for T in times:
        Tday = B.day(T)
        for c in pending:
            i = idx[c["symbol"]].get(T)
            if i is None:
                continue
            entry = bars[c["symbol"]][i][1] * (1 + slip)
            stop = entry - R["stop_atr"] * c["atr"]
            if stop <= 0:
                continue
            rpu = entry - stop
            qty = min(c["equity"] * c["risk"] / 100 / rpu, c["equity"] * R["max_position_pct"] / 100 / entry)
            cost = qty * entry * (1 + fee)
            if cost > cash:
                qty = cash / (entry * (1 + fee)); cost = qty * entry * (1 + fee)
            if qty * entry < 10:
                continue
            cash -= cost
            pos.append(dict(symbol=c["symbol"], entry_i=i, entry=entry, stop=stop, target=entry + R["target_r"] * rpu, qty=qty, cost=cost, risk=qty * rpu))
        pending = []
        for t in list(pos):
            s = t["symbol"]; i = idx[s].get(T)
            if i is None:
                if T > last_ts[s]:
                    px, why = bars[s][idx[s][last_ts[s]]][4] * (1 - slip), "data ended"
                else:
                    continue
            else:
                _, o, h, l, c, *_ = bars[s][i]
                px = None
                if l <= t["stop"]:
                    px, why = min(o, t["stop"]) * (1 - slip), "stop"
                elif h >= t["target"]:
                    px, why = max(o, t["target"]), "target"
                elif i - t["entry_i"] >= hold_bars:
                    px, why = c * (1 - slip), "time"
                if px is None:
                    continue
            proceeds = t["qty"] * px * (1 - fee)
            cash += proceeds
            t.update(exit_day=Tday, pnl=proceeds - t["cost"], r=(proceeds - t["cost"]) / t["risk"], reason=why)
            pos.remove(t); closed.append(t)

        def lastc(s):
            i = idx[s].get(T)
            return bars[s][i][4] if i is not None else bars[s][idx[s][last_ts[s]]][4]
        equity = cash + sum(t["qty"] * lastc(t["symbol"]) for t in pos)
        curve.append((T, equity))
        # regime known only from the last fully completed day
        zone = regimes.get(Tday - dt.timedelta(days=1))
        if zone not in ("RISK_ON", "NEUTRAL"):
            continue
        risk = R["risk_pct"] if zone == "RISK_ON" else R["risk_pct_neutral"]
        wk = Tday - dt.timedelta(days=Tday.weekday()); mo = Tday.replace(day=1)
        realized = lambda since: sum(x["pnl"] for x in closed if x["exit_day"] >= since)
        if (-realized(Tday) / equity * 100 >= R["max_daily_loss_pct"] or -realized(wk) / equity * 100 >= R["max_weekly_loss_pct"]
                or -realized(mo) / equity * 100 >= R["max_monthly_loss_pct"]):
            continue
        n = R["loss_streak_cooldown"]
        if len(closed) >= n and all(x["pnl"] < 0 for x in closed[-n:]) and (Tday - closed[-1]["exit_day"]).days < 1:
            continue
        held = {x["symbol"] for x in pos}
        recent = {x["symbol"] for x in closed if x["pnl"] < 0 and (Tday - x["exit_day"]).days < 1}
        cands = []
        for s in idx:
            i = idx[s].get(T)
            if i is None or s in held or s in recent or i < 210:
                continue
            ev = P.evaluate(s, s, bars[s][max(0, i - 719):i + 1], bars[s][i][4])
            if ev and ev["setup"]:
                cands.append(ev)
        cands.sort(key=lambda x: -x["score"])
        open_risk = sum(x["risk"] for x in pos)
        for c in cands:
            if (open_risk + equity * risk / 100) / equity * 100 > R["max_total_risk_pct"] + 1e-9:
                break
            open_risk += equity * risk / 100
            pending.append(dict(symbol=c["symbol"], atr=c["atr"], risk=risk, equity=equity))
    return closed, curve


def period_stats(closed, curve, lo, hi):
    pts = [(T, e) for T, e in curve if lo <= B.day(T) <= hi]
    tr = [t for t in closed if lo <= t["exit_day"] <= hi]
    if not pts:
        return None
    eq = [e for _, e in pts]
    return dict(ret=(eq[-1] / eq[0] - 1) * 100, maxdd=B.max_dd(eq), trades=len(tr),
                win=sum(1 for t in tr if t["pnl"] > 0) / len(tr) * 100 if tr else 0,
                avg_r=sum(t["r"] for t in tr) / len(tr) if tr else 0)


def main():
    print("Loading daily data...")
    daily = {}
    for s in BIG:
        try:
            daily[s] = B.klines(s)
        except Exception as e:
            print("  no daily", s, e)
    print("Loading 4h data...")
    h4 = {}
    for s in BIG:
        try:
            h4[s] = klines_4h(s)
        except Exception as e:
            print("  no 4h", s, e)
    print(f"  {len(daily)} coins daily, {len(h4)} coins 4h")
    reg12 = daily_regimes(daily, B.DESK)
    reg38 = daily_regimes(daily, list(daily))
    tests = [("12 coins, daily bars (current desk)", [s for s in B.DESK if s in daily], daily, reg12, 24),
             (f"{len(daily)} coins, daily bars", list(daily), daily, reg38, 24),
             ("12 coins, 4-hour bars", [s for s in B.DESK if s in h4], h4, reg12, 4),
             (f"{len(h4)} coins, 4-hour bars", list(h4), h4, reg38, 4)]
    L = ["# Breakout desk: more coins and faster bars", "",
         "Desk breakout rules unchanged. Pre-declared tests, no tuning. Fees 0.26% + slippage 0.1% per side.", "",
         "| Test | 2021-23 return | 2021-23 worst drop | 2021-23 avg R | 2024-today return | 2024-today worst drop | 2024-today trades | 2024-today avg R |",
         "|---|---|---|---|---|---|---|---|"]
    rows = []
    for label, uni, data, reg, bh in tests:
        closed, curve = run_bars(uni, data, reg, bh)
        a = period_stats(closed, curve, dt.date(2021, 1, 1), dt.date(2023, 12, 31))
        b = period_stats(closed, curve, dt.date(2024, 1, 1), dt.date(2099, 1, 1))
        L.append(f"| {label} | {a['ret']:+.0f}% | -{a['maxdd']:.0f}% | {a['avg_r']:+.2f}R | {b['ret']:+.0f}% | -{b['maxdd']:.0f}% | {b['trades']} | {b['avg_r']:+.2f}R |")
        rows.append(dict(label=label, design=a, test=b))
        print(L[-1])
    text = "\n".join(L)
    d = os.path.join(B.ROOT, "reports", "backtest")
    open(os.path.join(d, "more_coins_4h.md"), "w", encoding="utf-8").write(text)
    json.dump(rows, open(os.path.join(d, "more_coins_4h.json"), "w"), indent=1)
    print(text)


if __name__ == "__main__":
    main()
