"""Backtest the paper desk's exact rules on daily data, 2021 -> today.

Follows the backtesting-frameworks skill: point-in-time data only (signals from completed candles,
entry at the NEXT day's open), realistic costs, no parameter tuning, survivorship check with a
wider universe that includes coins that crashed or were delisted, per-period stability, Monte Carlo.

Market filter: the crypto-regime-analyzer skill's own calculators, run on each historical day
(funding and dominance aren't available historically, so they're left out and the scorer
redistributes their weight, as it does live when they're missing).

Prices: Binance public market-data mirror (data-api.binance.vision), USDT pairs. Read-only data.
Run via: python tools/run.py tools/backtest.py
"""
import datetime as dt
import json
import os
import random
import sys
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import paper as P  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, ".claude", "skills", "crypto-regime-analyzer", "scripts"))
from calculators.alt_breadth_calculator import calculate_alt_breadth  # noqa: E402
from calculators.btc_trend_calculator import calculate_btc_trend  # noqa: E402
from calculators.drawdown_vol_calculator import calculate_drawdown_vol  # noqa: E402
from calculators.funding_calculator import calculate_funding_regime  # noqa: E402
from calculators.dominance_calculator import calculate_dominance_regime  # noqa: E402
from calculators.momentum_thrust_calculator import calculate_momentum_thrust  # noqa: E402
from scorer import calculate_composite_score  # noqa: E402

DESK = ["BTC", "ETH", "SOL", "XRP", "ADA", "AVAX", "LINK", "DOT", "LTC", "DOGE", "NEAR", "SUI"]
WIDER = DESK + ["MATIC", "FTT", "ATOM", "FIL", "UNI", "BCH", "ICP", "ETC", "XLM", "TRX"]
START = dt.date(2021, 1, 1)
DATA_FROM = dt.datetime(2019, 9, 1, tzinfo=dt.timezone.utc)
CACHE = os.path.join(ROOT, "data", "binance")
R = P.RULES
START_CASH = 500.0


# ---------------------------------------------------------------- data
def klines(sym):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, f"{sym}.json")
    if os.path.exists(path) and (dt.datetime.now().timestamp() - os.path.getmtime(path)) < 20 * 3600:
        return json.load(open(path))
    out, start = [], int(DATA_FROM.timestamp() * 1000)
    now_ms = int(dt.datetime.now(dt.timezone.utc).timestamp() * 1000)
    while True:
        url = f"https://data-api.binance.vision/api/v3/klines?symbol={sym}USDT&interval=1d&limit=1000&startTime={start}"
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "backtest/1.0"}), timeout=30) as r:
            rows = json.load(r)
        if not rows:
            break
        for k in rows:
            if k[6] < now_ms:  # completed candles only
                # -> paper.py format [time_s, open, high, low, close, vwap(unused), volume]
                out.append([k[0] // 1000, float(k[1]), float(k[2]), float(k[3]), float(k[4]), 0.0, float(k[5])])
        if len(rows) < 1000:
            break
        start = rows[-1][0] + 86400000
    json.dump(out, open(path, "w"))
    return out


def day(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).date()


# ---------------------------------------------------------------- regime (skill calculators)
def regime(closes_by_sym):
    btc = closes_by_sym["BTC"][-400:]
    series = {s: c[-400:] for s, c in closes_by_sym.items() if len(c) >= 31}
    alts = {s: c for s, c in series.items() if s != "BTC"}
    bt = calculate_btc_trend(btc)
    comps = {
        "btc_trend": bt,
        "alt_breadth": calculate_alt_breadth(alts),
        "dominance": calculate_dominance_regime([], False),
        "funding": calculate_funding_regime({}),
        "drawdown_vol": calculate_drawdown_vol(btc),
        "momentum_thrust": calculate_momentum_thrust(series),
    }
    c = calculate_composite_score(comps)
    return c.get("zone"), c.get("score")


# ---------------------------------------------------------------- simulation
def run(universe, data, use_filter, label):
    fee, slip = R["fee_pct"] / 100, R["slippage_pct"] / 100
    by_date = {s: {day(k[0]): i for i, k in enumerate(data[s])} for s in universe if s in data}
    dates = sorted({d for s in by_date for d in by_date[s] if d >= START})
    cash, pos, closed, pending = START_CASH, [], [], []
    equity_curve, fees_paid, days_in_mkt = [], 0.0, 0
    regime_log = {}
    btc_idx = by_date["BTC"]

    for D in dates:
        # 1) fill entries planned last night at today's open
        for cand in pending:
            s = cand["symbol"]
            i = by_date[s].get(D)
            if i is None:
                continue
            o = data[s][i][1]
            entry = o * (1 + slip)
            stop = entry - R["stop_atr"] * cand["atr"]
            if stop <= 0:
                continue
            rpu = entry - stop
            qty = min(cand["equity"] * cand["risk"] / 100 / rpu, cand["equity"] * R["max_position_pct"] / 100 / entry)
            cost = qty * entry * (1 + fee)
            if cost > cash:
                qty = cash / (entry * (1 + fee))
                cost = qty * entry * (1 + fee)
            if qty * entry < 10:
                continue
            cash -= cost
            fees_paid += qty * entry * fee
            pos.append(dict(symbol=s, setup=cand["setup"], entry_date=D, entry=entry, stop=stop,
                            target=entry + R["target_r"] * rpu, qty=qty, cost=cost, risk=qty * rpu))
        pending = []

        # 2) exits on today's candle (stop first if both touched: conservative)
        for t in list(pos):
            s = t["symbol"]
            i = by_date[s].get(D)
            if i is None:
                last = max(d for d in by_date[s])
                if D > last:  # delisted / data ended: sell at last close
                    px, why = data[s][by_date[s][last]][4] * (1 - slip), "data ended"
                else:
                    continue
            else:
                _, o, h, l, c, *_ = data[s][i]
                px = None
                if l <= t["stop"]:
                    px, why = min(o, t["stop"]) * (1 - slip), "stop"
                elif h >= t["target"]:
                    px, why = max(o, t["target"]), "target"
                elif (D - t["entry_date"]).days >= R["max_hold_days"]:
                    px, why = c * (1 - slip), "time"
                if px is None:
                    continue
            proceeds = t["qty"] * px * (1 - fee)
            fees_paid += t["qty"] * px * fee
            cash += proceeds
            t.update(exit_date=D, exit=px, reason=why, pnl=proceeds - t["cost"], r=(proceeds - t["cost"]) / t["risk"])
            pos.remove(t)
            closed.append(t)

        # 3) mark to market at today's close
        def last_close(s):
            i = by_date[s].get(D)
            if i is None:
                i = by_date[s][max(d for d in by_date[s] if d <= D)]
            return data[s][i][4]
        equity = cash + sum(t["qty"] * last_close(t["symbol"]) for t in pos)
        equity_curve.append((D, equity, data["BTC"][btc_idx[D]][4] if D in btc_idx else None))
        days_in_mkt += 1 if pos else 0

        # 4) after the close: risk checks, regime, signals -> orders for tomorrow's open
        if use_filter:
            closes = {s: [k[4] for k in data[s][:by_date[s][D] + 1]] for s in by_date if D in by_date[s]}
            zone, score = regime(closes)
        else:
            zone, score = "RISK_ON", None
        regime_log[D] = zone
        if zone not in ("RISK_ON", "NEUTRAL"):
            continue
        risk = R["risk_pct"] if zone == "RISK_ON" else R["risk_pct_neutral"]
        wk = D - dt.timedelta(days=D.weekday())
        mo = D.replace(day=1)
        realized = lambda since: sum(t["pnl"] for t in closed if t["exit_date"] >= since)
        if (-realized(D) / equity * 100 >= R["max_daily_loss_pct"] or
                -realized(wk) / equity * 100 >= R["max_weekly_loss_pct"] or
                -realized(mo) / equity * 100 >= R["max_monthly_loss_pct"]):
            continue
        n = R["loss_streak_cooldown"]
        if len(closed) >= n and all(t["pnl"] < 0 for t in closed[-n:]) and closed[-1]["exit_date"] == D:
            continue
        held = {t["symbol"] for t in pos}
        stopped = {t["symbol"] for t in closed if t["pnl"] < 0 and t["exit_date"] == D}
        cands = []
        for s in by_date:
            i = by_date[s].get(D)
            if i is None or s in held or s in stopped or i < 210:
                continue
            ev = P.evaluate(s, s, data[s][max(0, i - 719):i + 1], data[s][i][4])
            if ev and ev["setup"]:
                cands.append(ev)
        cands.sort(key=lambda x: -x["score"])
        open_risk = sum(t["risk"] for t in pos)
        for cnd in cands:
            if (open_risk + equity * risk / 100) / equity * 100 > R["max_total_risk_pct"] + 1e-9:
                break
            open_risk += equity * risk / 100
            pending.append(dict(symbol=cnd["symbol"], setup=cnd["setup"], atr=cnd["atr"], risk=risk, equity=equity))

    return dict(label=label, closed=closed, curve=equity_curve, fees=fees_paid,
                in_market=days_in_mkt / max(1, len(dates)), regime=regime_log)


# ---------------------------------------------------------------- reporting
def max_dd(values):
    peak, worst = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        worst = max(worst, (peak - v) / peak * 100)
    return worst


def summarize(res):
    cl, curve = res["closed"], res["curve"]
    eq = [e for _, e, _ in curve]
    years = (curve[-1][0] - curve[0][0]).days / 365.25
    wins = [t for t in cl if t["pnl"] > 0]
    gross_w = sum(t["pnl"] for t in wins)
    gross_l = -sum(t["pnl"] for t in cl if t["pnl"] <= 0)
    final = eq[-1]
    by_year = {}
    for D, e, _ in curve:
        by_year.setdefault(D.year, [e, e])[1] = e
    prev = START_CASH
    yr = {}
    for y in sorted(by_year):
        yr[y] = (by_year[y][1] / prev - 1) * 100
        prev = by_year[y][1]
    return dict(
        label=res["label"], final=final, ret=(final / START_CASH - 1) * 100,
        cagr=((final / START_CASH) ** (1 / years) - 1) * 100 if final > 0 else -100,
        maxdd=max_dd(eq), trades=len(cl), win=len(wins) / len(cl) * 100 if cl else 0,
        avg_r=sum(t["r"] for t in cl) / len(cl) if cl else 0,
        pf=gross_w / gross_l if gross_l else float("inf"), fees=res["fees"], in_mkt=res["in_market"] * 100,
        years=yr, exits={k: sum(1 for t in cl if t["reason"] == k) for k in ("target", "stop", "time", "data ended")},
        setups={k: (sum(1 for t in cl if t["setup"] == k), sum(t["r"] for t in cl if t["setup"] == k) / max(1, sum(1 for t in cl if t["setup"] == k))) for k in ("breakout", "pullback")})


def btc_hold(curve):
    first = next(b for _, _, b in curve if b)
    vals = [START_CASH * b / first for _, _, b in curve if b]
    return dict(final=vals[-1], ret=(vals[-1] / START_CASH - 1) * 100, maxdd=max_dd(vals))


def monte_carlo(rs, n_trades=100, sims=10000, risk=0.01):
    random.seed(42)
    finals = []
    for _ in range(sims):
        eq = 1.0
        for _ in range(n_trades):
            eq *= 1 + risk * random.choice(rs)
        finals.append((eq - 1) * 100)
    finals.sort()
    pick = lambda q: finals[int(q * (sims - 1))]
    return dict(p5=pick(.05), p50=pick(.5), p95=pick(.95), p_loss=sum(1 for f in finals if f < 0) / sims * 100)


def main():
    print("Downloading daily prices (cached for 20h)...")
    data = {}
    for s in WIDER:
        try:
            data[s] = klines(s)
        except Exception as e:
            print(f"  {s}: no data ({e})")
    print("  " + ", ".join(f"{s} from {day(data[s][0][0])}" for s in data))

    runs = [run(DESK, data, True, "A. Desk rules, today's 12 coins"),
            run(DESK, data, False, "B. No market filter, 12 coins"),
            run(WIDER, data, True, "C. Desk rules, 22 coins incl. crashed/delisted")]
    sums = [summarize(r) for r in runs]
    hold = btc_hold(runs[0]["curve"])
    first, last = runs[0]["curve"][0][0], runs[0]["curve"][-1][0]

    L = [f"# Backtest: paper desk rules, {first} to {last}", "",
         f"Start ${START_CASH:,.0f}. Entry next day's open, fees {R['fee_pct']}%/side, slippage {R['slippage_pct']}%. "
         "Same-day stop+target counts as a stop. No parameters tuned on this data.", "",
         "| Version | End value | Total return | Per year | Worst drop | Trades | Win rate | Avg R | Profit factor | Time in market |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for s in sums:
        L.append(f"| {s['label']} | ${s['final']:,.0f} | {s['ret']:+.0f}% | {s['cagr']:+.1f}% | -{s['maxdd']:.0f}% | {s['trades']} | "
                 f"{s['win']:.0f}% | {s['avg_r']:+.2f}R | {s['pf']:.2f} | {s['in_mkt']:.0f}% |")
    L.append(f"| Buy and hold Bitcoin | ${hold['final']:,.0f} | {hold['ret']:+.0f}% | | -{hold['maxdd']:.0f}% | 1 | | | | 100% |")
    L += ["", "## Return by calendar year", "", "| Year | " + " | ".join(s["label"][:2] for s in sums) + " |",
          "|---|" + "---|" * len(sums)]
    for y in sorted(sums[0]["years"]):
        L.append(f"| {y} | " + " | ".join(f"{s['years'].get(y, 0):+.1f}%" for s in sums) + " |")
    L += ["", "## How trades ended and which setup worked"]
    for s in sums:
        L.append(f"- {s['label']}: exits {s['exits']}; breakout {s['setups']['breakout'][0]} trades avg "
                 f"{s['setups']['breakout'][1]:+.2f}R, pullback {s['setups']['pullback'][0]} trades avg {s['setups']['pullback'][1]:+.2f}R; fees ${s['fees']:,.0f}")
    rs = [t["r"] for t in runs[0]["closed"]]
    if len(rs) >= 10:
        mc = monte_carlo(rs)
        L += ["", "## Monte Carlo (version A trades reshuffled 10,000 times, next 100 trades at 1% risk)",
              f"- Middle outcome {mc['p50']:+.1f}%, bad case (5th pct) {mc['p5']:+.1f}%, good case (95th pct) {mc['p95']:+.1f}%",
              f"- Chance the next 100 trades lose money: {mc['p_loss']:.0f}%"]
    reg = runs[0]["regime"]
    L += ["", "## Market filter", f"- Days risk-on {sum(1 for z in reg.values() if z == 'RISK_ON')}, "
          f"neutral {sum(1 for z in reg.values() if z == 'NEUTRAL')}, risk-off {sum(1 for z in reg.values() if z == 'RISK_OFF')}, "
          f"other {sum(1 for z in reg.values() if z not in ('RISK_ON', 'NEUTRAL', 'RISK_OFF'))}"]
    text = "\n".join(L)
    out_dir = os.path.join(ROOT, "reports", "backtest")
    os.makedirs(out_dir, exist_ok=True)
    open(os.path.join(out_dir, "backtest.md"), "w", encoding="utf-8").write(text)
    json.dump([dict(symbol=t["symbol"], setup=t["setup"], entry_date=str(t["entry_date"]), exit_date=str(t["exit_date"]),
                    entry=t["entry"], exit=t["exit"], reason=t["reason"], pnl=round(t["pnl"], 2), r=round(t["r"], 3))
               for t in runs[0]["closed"]], open(os.path.join(out_dir, "trades_A.json"), "w"), indent=1)
    json.dump(dict(versions=[{k: v for k, v in x.items() if k not in ("years", "setups", "exits")} for x in sums],
                   btc_hold=hold, first=str(first), last=str(last)),
              open(os.path.join(out_dir, "backtest_summary.json"), "w"), indent=1)
    json.dump([dict(date=str(D), equity=round(e, 2), btc=b) for D, e, b in runs[0]["curve"]],
              open(os.path.join(out_dir, "curve_A.json"), "w"))
    print(text)


if __name__ == "__main__":
    main()
