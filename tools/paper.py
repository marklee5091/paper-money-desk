"""Paper crypto trading engine. Fake money only - never connects to an exchange account.

Prices: Kraken public market data (no key, no account).
State:  state/portfolio.json
Run via: python tools/run.py tools/paper.py <command>

Commands
  init [--cash 10000]   start a fresh paper portfolio
  daily                 update open trades -> check risk limits -> scan -> open new paper trades
  update                check open trades against hourly highs/lows since entry
  scan                  list setups only (no trades)
  status                portfolio, open trades, and performance stats
"""
import argparse
import datetime as dt
import glob
import json
import math
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state", "portfolio.json")
REPORTS = os.path.join(ROOT, "reports")

# Coins to trade: liquid, large-cap spot pairs on Kraken (USD).
UNIVERSE = {
    "BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD", "XRP": "XRPUSD",
    "ADA": "ADAUSD", "AVAX": "AVAXUSD", "LINK": "LINKUSD", "DOT": "DOTUSD",
    "LTC": "LTCUSD", "DOGE": "XDGUSD", "NEAR": "NEARUSD", "SUI": "SUIUSD",
}

RULES = {
    "risk_pct": 1.0,              # % of equity lost if a stop is hit
    "risk_pct_neutral": 0.5,      # halved when market regime is NEUTRAL
    "max_position_pct": 25.0,     # max % of equity in one coin
    "max_total_risk_pct": 6.0,    # no fixed trade count; all open stops together can lose at most 6%
    "reentry_cooldown_h": 24,     # no re-buying a coin within 24h of being stopped out of it
    "pullbacks_enabled": False,   # backtest: pullback entries lost money 2021-23 and 2024-26
    "stop_atr": 2.0,             # stop = entry - 2 x ATR
    "target_r": 2.0,              # target = 2x the risk (reward:risk 2:1)
    "max_hold_days": 14,
    "fee_pct": 0.26,              # Kraken spot taker fee, Starter tier (per kraken-cli docs; maker is 0.16%)
    "slippage_pct": 0.10,
    "max_daily_loss_pct": 2.0,
    "max_weekly_loss_pct": 5.0,
    "max_monthly_loss_pct": 8.0,
    "loss_streak_cooldown": 2,    # after 2 losses in a row, pause 24h
}


# ---------------------------------------------------------------- data
def kraken_ohlc(pair, interval):
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval}"
    req = urllib.request.Request(url, headers={"User-Agent": "paper-trader/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    if data.get("error"):
        raise RuntimeError(f"Kraken {pair}: {data['error']}")
    key = next(k for k in data["result"] if k != "last")
    # [time, open, high, low, close, vwap, volume, count]
    return [[int(c[0])] + [float(x) for x in c[1:7]] for c in data["result"][key]]


def sma(xs, n):
    return sum(xs[-n:]) / n if len(xs) >= n else None


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains, losses = 0.0, 0.0
    for i in range(1, n + 1):  # Wilder smoothing seed
        d = closes[i] - closes[i - 1]
        gains += max(d, 0); losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    return 100.0 if al == 0 else 100 - 100 / (1 + ag / al)


def atr(highs, lows, closes, n=14):
    trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
           for i in range(1, len(closes))]
    return sum(trs[-n:]) / n if len(trs) >= n else None


# ---------------------------------------------------------------- state
def now():
    return dt.datetime.now(dt.timezone.utc)


def load():
    if not os.path.exists(STATE):
        sys.exit("No portfolio yet. Run: python tools/run.py tools/paper.py init")
    with open(STATE, encoding="utf-8") as f:
        return json.load(f)


def save(p):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2)
    os.replace(tmp, STATE)


def latest_regime():
    files = sorted(glob.glob(os.path.join(REPORTS, "*", "crypto_regime.json")))
    if not files:
        return None, None
    with open(files[-1], encoding="utf-8") as f:
        c = json.load(f).get("composite", {})
    return c.get("zone"), c.get("score")


# ---------------------------------------------------------------- scan
def analyze(sym, pair):
    candles = kraken_ohlc(pair, 1440)
    return evaluate(sym, pair, candles[:-1], candles[-1][4])  # completed daily candles only


def evaluate(sym, pair, done, live_price):
    """Entry rules on completed daily candles [time, o, h, l, c, vwap, volume]. Shared with the backtest."""
    o, h, l, c, v = ([x[i] for x in done] for i in (1, 2, 3, 4, 6))
    if len(c) < 200:
        return None
    s20, s50, s200 = sma(c, 20), sma(c, 50), sma(c, 200)
    s200_prev = sum(c[-210:-10]) / 200
    r = rsi(c)
    a = atr(h, l, c)
    hi20 = max(h[-21:-1])
    vol_ratio = v[-1] / (sum(v[-21:-1]) / 20)
    info = dict(symbol=sym, pair=pair, price=live_price, sma20=s20, sma50=s50, sma200=s200,
                rsi=r, atr=a, high20=hi20, vol_ratio=vol_ratio, setup=None, score=0, why="")
    uptrend = c[-1] > s50 > s200 and s200 > s200_prev
    if uptrend and c[-1] > hi20 and vol_ratio >= 1.3 and r < 75:
        info.update(setup="breakout", score=60 + min(vol_ratio, 3) * 10,
                    why=f"closed above 20-day high on {vol_ratio:.1f}x volume, trend up")
    elif RULES.get("pullbacks_enabled") and uptrend and 40 <= r <= 55 and abs(c[-1] - s20) / s20 < 0.03:
        # Off since 2026-12-02: lost money in both halves of the 2021-2026 backtest (-0.06R, -0.16R).
        info.update(setup="pullback", score=55 + (55 - r),
                    why=f"pulled back to 20-day avg in an uptrend, RSI {r:.0f}")
    else:
        reasons = []
        if not uptrend:
            reasons.append("not in an uptrend (price/50d/200d)")
        elif r > 75:
            reasons.append(f"overbought RSI {r:.0f}")
        else:
            reasons.append("no entry trigger today")
        info["why"] = "; ".join(reasons)
    return info


def scan():
    out = []
    for sym, pair in UNIVERSE.items():
        try:
            res = analyze(sym, pair)
            if res:
                out.append(res)
        except Exception as e:  # one bad coin shouldn't stop the scan
            out.append(dict(symbol=sym, setup=None, score=0, why=f"data error: {e}"))
    out.sort(key=lambda x: -x["score"])
    return out


# ---------------------------------------------------------------- risk
def closed_since(p, since):
    return [t for t in p["closed"] if dt.datetime.fromisoformat(t["exit_time"]) >= since]


def circuit_breaker(p):
    eq = p["equity_mark"]
    t = now()
    day = t.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - dt.timedelta(days=day.weekday())
    month = day.replace(day=1)
    for label, since, lim in (("daily", day, RULES["max_daily_loss_pct"]),
                              ("weekly", week, RULES["max_weekly_loss_pct"]),
                              ("monthly", month, RULES["max_monthly_loss_pct"])):
        pnl = sum(x["pnl"] for x in closed_since(p, since))
        if pnl < 0 and -pnl / eq * 100 >= lim:
            return False, f"{label} loss limit hit ({pnl:,.2f})"
    n = RULES["loss_streak_cooldown"]
    last = p["closed"][-n:]
    if len(last) == n and all(x["pnl"] < 0 for x in last):
        until = dt.datetime.fromisoformat(last[-1]["exit_time"]) + dt.timedelta(hours=24)
        if t < until:
            return False, f"{n} losses in a row - cooling off until {until:%Y-%m-%d %H:%M} UTC"
    return True, "ok"


# ---------------------------------------------------------------- trades
def open_trade(p, cand, risk_pct):
    fee, slip = RULES["fee_pct"] / 100, RULES["slippage_pct"] / 100
    entry = cand["price"] * (1 + slip)
    stop = entry - RULES["stop_atr"] * cand["atr"]
    if stop <= 0:
        return None, "stop below zero"
    risk_per_unit = entry - stop
    target = entry + RULES["target_r"] * risk_per_unit
    equity = p["equity_mark"]
    qty = equity * risk_pct / 100 / risk_per_unit
    qty = min(qty, equity * RULES["max_position_pct"] / 100 / entry)
    cost = qty * entry * (1 + fee)
    if cost > p["cash"]:
        qty = p["cash"] / (entry * (1 + fee))
        cost = qty * entry * (1 + fee)
    if qty * entry < 10:  # roughly Kraken's minimum order size
        return None, "position too small"
    p["cash"] -= cost
    t = dict(id=f"{cand['symbol']}-{now():%Y%m%d%H%M}", symbol=cand["symbol"], pair=cand["pair"],
             setup=cand["setup"], why=cand["why"], entry_time=now().isoformat(), entry=entry,
             stop=stop, target=target, qty=qty, cost=cost,
             risk_dollars=qty * risk_per_unit, last_price=cand["price"], risk_level=RULES.get("_level", 5))
    p["open"].append(t)
    return t, "opened"


def close_trade(p, t, price, when, reason):
    fee = RULES["fee_pct"] / 100
    proceeds = t["qty"] * price * (1 - fee)
    p["cash"] += proceeds
    t.update(exit_time=when.isoformat(), exit=price, reason=reason, pnl=proceeds - t["cost"],
             r_multiple=(proceeds - t["cost"]) / t["risk_dollars"])
    p["open"].remove(t)
    p["closed"].append(t)


def update(p):
    slip = RULES["slippage_pct"] / 100
    events = []
    for t in list(p["open"]):
        hourly = kraken_ohlc(t["pair"], 60)
        entry_t = dt.datetime.fromisoformat(t["entry_time"])
        start = int(entry_t.timestamp()) // 3600 * 3600 + 3600  # only candles fully after entry
        deadline = entry_t + dt.timedelta(days=RULES["max_hold_days"])
        closed = False
        for ts, o, h, l, c, *_ in hourly:
            if ts < start:
                continue
            when = dt.datetime.fromtimestamp(ts, dt.timezone.utc)
            if l <= t["stop"]:  # stop checked first: if both hit in one hour, assume the worse
                fill = min(o, t["stop"]) * (1 - slip)
                close_trade(p, t, fill, when, "stop hit"); closed = True; break
            if h >= t["target"]:
                close_trade(p, t, max(o, t["target"]), when, "target hit"); closed = True; break
            if when >= deadline:
                close_trade(p, t, c * (1 - slip), when, f"time exit ({RULES['max_hold_days']}d)")
                closed = True; break
        if closed:
            events.append(f"CLOSED {t['symbol']}: {t['reason']}, P&L {t['pnl']:+,.2f} ({t['r_multiple']:+.2f}R)")
        else:
            t["last_price"] = hourly[-1][4]
    mark(p)
    return events


def mark(p):
    p["equity_mark"] = p["cash"] + sum(t["qty"] * t["last_price"] for t in p["open"])
    p["peak_equity"] = max(p.get("peak_equity", p["start_cash"]), p["equity_mark"])
    p["max_drawdown_pct"] = max(p.get("max_drawdown_pct", 0.0),
                                (p["peak_equity"] - p["equity_mark"]) / p["peak_equity"] * 100)
    p["history"].append(dict(time=now().isoformat(), equity=round(p["equity_mark"], 2)))


# ---------------------------------------------------------------- reports
def stats(p):
    cl = p["closed"]
    wins = [t for t in cl if t["pnl"] > 0]
    btc_now = kraken_ohlc("XBTUSD", 1440)[-1][4]
    btc_ret = (btc_now / p["btc_start"] - 1) * 100
    ret = (p["equity_mark"] / p["start_cash"] - 1) * 100
    return dict(
        equity=p["equity_mark"], return_pct=ret, btc_hold_pct=btc_ret, trades=len(cl),
        win_rate=len(wins) / len(cl) * 100 if cl else None,
        avg_r=sum(t["r_multiple"] for t in cl) / len(cl) if cl else None,
        max_dd=p.get("max_drawdown_pct", 0.0), open=len(p["open"]))


def fmt_status(p):
    s = stats(p)
    lines = [f"Paper equity: ${s['equity']:,.2f}  ({s['return_pct']:+.2f}% since {p['started'][:10]})",
             f"BTC buy-and-hold over same period: {s['btc_hold_pct']:+.2f}%",
             f"Cash ${p['cash']:,.2f} | open {s['open']} | closed {s['trades']} | max drawdown {s['max_dd']:.2f}%"]
    if s["trades"]:
        lines.append(f"Win rate {s['win_rate']:.0f}% | avg {s['avg_r']:+.2f}R per trade "
                     "(above 0 = system makes money)")
    for t in p["open"]:
        upl = t["qty"] * t["last_price"] - t["cost"]
        lines.append(f"  OPEN {t['symbol']:5} {t['setup']:8} entry {t['entry']:.4g} stop {t['stop']:.4g} "
                     f"target {t['target']:.4g} now {t['last_price']:.4g} ({upl:+,.2f})")
    for t in p["closed"][-10:]:
        lines.append(f"  DONE {t['symbol']:5} {t['reason']:16} {t['pnl']:+,.2f} ({t['r_multiple']:+.2f}R)")
    return "\n".join(lines)


def write_report(name, text):
    d = os.path.join(REPORTS, now().strftime("%Y-%m-%d"))
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name), "w", encoding="utf-8") as f:
        f.write(text)
    return os.path.join(d, name)


def scan_table(results):
    rows = ["| Coin | Price | Setup | Score | RSI | Notes |", "|---|---|---|---|---|---|"]
    for r in results:
        rows.append(f"| {r['symbol']} | {r.get('price', 0):.4g} | {r['setup'] or '-'} | {r['score']:.0f} | "
                    f"{(r.get('rsi') or 0):.0f} | {r['why']} |")
    return "\n".join(rows)


# ---------------------------------------------------------------- commands
def cmd_init(a):
    if os.path.exists(STATE) and not a.force:
        sys.exit("Portfolio already exists. Use --force to wipe it and start over.")
    btc = kraken_ohlc("XBTUSD", 1440)[-1][4]
    p = dict(started=now().isoformat(), start_cash=a.cash, cash=a.cash, equity_mark=a.cash,
             peak_equity=a.cash, max_drawdown_pct=0.0, btc_start=btc, open=[], closed=[],
             history=[], log=[], rules=RULES)
    save(p)
    print(f"Paper portfolio started with ${a.cash:,.2f} (BTC at {btc:,.0f} for comparison).")


def cmd_daily(a):
    import risk as RISK
    lvl = RISK.level("crypto")
    RISK.apply_crypto(RULES)
    RULES["_level"] = lvl
    p = load()
    log = [f"# Daily run {now():%Y-%m-%d %H:%M} UTC", f"Risk level {lvl}: {RULES['risk_pct']}% per trade, "
           f"{RULES['max_total_risk_pct']}% max open risk, {RULES['max_position_pct']}% max per coin.", ""]
    events = update(p)
    log += ["## Open trade updates"] + (events or ["No trades closed."]) + [""]

    zone, score = latest_regime()
    ok, why = circuit_breaker(p)
    log.append(f"## Risk checks\nMarket regime: {zone or 'unknown'} ({score})\nCircuit breaker: {why}\n")

    results = scan()
    log += ["## Scan", scan_table(results), ""]

    if zone == "RISK_OFF" and not RULES.get("trade_when_risk_off"):
        log.append("No new trades: market regime is RISK_OFF.")
    elif zone is None:
        log.append("No new trades: no market regime report yet (run the regime analyzer first).")
    elif not ok:
        log.append(f"No new trades: {why}.")
    else:
        risk = RULES["risk_pct"] if zone == "RISK_ON" else RULES["risk_pct_neutral"]
        held = {t["symbol"] for t in p["open"]}
        recent_loss = {t["symbol"] for t in p["closed"] if t["pnl"] < 0 and
                       now() - dt.datetime.fromisoformat(t["exit_time"]) < dt.timedelta(hours=RULES["reentry_cooldown_h"])}
        opened = 0
        for c in results:
            if not c["setup"] or c["symbol"] in held:
                continue
            if c["symbol"] in recent_loss:
                log.append(f"Skipped {c['symbol']}: stopped out in the last {RULES['reentry_cooldown_h']}h.")
                continue
            open_risk = sum(t["risk_dollars"] for t in p["open"])
            if (open_risk + p["equity_mark"] * risk / 100) / p["equity_mark"] * 100 > RULES["max_total_risk_pct"] + 1e-9:
                log.append(f"Skipped {c['symbol']}: total open risk would pass {RULES['max_total_risk_pct']}% of the account.")
                continue
            t, msg = open_trade(p, c, risk)
            if t:
                opened += 1
                log.append(f"OPENED {t['symbol']} ({t['setup']}): entry {t['entry']:.4g}, stop {t['stop']:.4g}, "
                           f"target {t['target']:.4g}, size ${t['qty'] * t['entry']:,.2f}, "
                           f"risking ${t['risk_dollars']:,.2f} ({risk}%). Why: {t['why']}")
        if not opened:
            log.append("No new trades: no coin met the entry rules today.")
    mark(p)
    log += ["", "## Portfolio", fmt_status(p)]
    p["log"].append(dict(time=now().isoformat(), summary=log[-1]))
    save(p)
    text = "\n".join(log)
    path = write_report("daily.md", text)
    print(text)
    print(f"\nReport: {path}")


def cmd_update(a):
    p = load()
    for e in update(p) or ["No trades closed."]:
        print(e)
    save(p)
    print(fmt_status(p))


def cmd_scan(a):
    print(scan_table(scan()))


def cmd_status(a):
    p = load()
    print(fmt_status(p))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--cash", type=float, default=10000); i.add_argument("--force", action="store_true")
    for name in ("daily", "update", "scan", "status"):
        sub.add_parser(name)
    a = ap.parse_args()
    {"init": cmd_init, "daily": cmd_daily, "update": cmd_update, "scan": cmd_scan, "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    main()
