"""Day-trading EXPERIMENT (paper, $500 CAD). Mark asked for day trading; the research says it doesn't pay.

tools/research_daytrade.py tested intraday momentum, opening drive, gap fades and buy-open/sell-close on two
years of hourly bars for SPY, QQQ, IWM and XIU. On the unseen year nearly every rule lost money, while simply
holding made 16-22%. This runs the least-bad rule so the results can be judged live:

  At the first check after the open (9:45-11:00 New York time): for each of SPY, QQQ, IWM and XIU, if it opened
  more than 0.5% below yesterday's close, buy it (cash split across the ones that qualify).
  At the last check of the day (from 3:30 pm) - or the first check after the close - sell everything. Flat every night.

Costs 0.01% per side. USD funds are converted to CAD at the live rate.
  python tools/run.py tools/daytrade.py run      (every desk check)
"""
import argparse
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stocks as SK  # noqa: E402

ROOT = SK.ROOT
STATE = os.path.join(ROOT, "state", "daytrade.json")
SYMS = {"SPY": ("S&P 500", "USD"), "QQQ": ("Nasdaq 100", "USD"), "IWM": ("Russell 2000", "USD"), "XIU.TO": ("TSX 60", "CAD")}
GAP = 0.005
COST = 0.0001


def load():
    return json.load(open(STATE, encoding="utf-8"))


def save(p):
    json.dump(p, open(STATE, "w", encoding="utf-8"), indent=1)


def today_bars(sym):
    """(today's date in New York, today's open, previous close, last price) from 5-minute bars."""
    import requests
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1d&interval=5m"
    j = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=30).json()["chart"]["result"][0]
    m = j["meta"]
    opens = [o for o in (j["indicators"]["quote"][0].get("open") or []) if o]
    ts = j.get("timestamp") or []
    day = dt.datetime.fromtimestamp(ts[0] + m.get("gmtoffset", -18000), dt.timezone.utc).strftime("%Y-%m-%d") if ts else None
    return day, (opens[0] if opens else None), m.get("chartPreviousClose") or m.get("previousClose"), float(m["regularMarketPrice"])


def value(p, px, fx):
    return p["cash"] + sum(h["qty"] * px.get(s, h["entry"]) * (fx if SYMS[s][1] == "USD" else 1) for s, h in p["holdings"].items())


def cmd_init(a):
    if os.path.exists(STATE) and not a.force:
        sys.exit("Day-trading account exists. Use --force.")
    save(dict(started=SK.now().isoformat(timespec="seconds"), start_cash=a.cash, cash=a.cash, holdings={}, trades=[], history=[], days={}))
    print(f"Day-trading experiment started with ${a.cash:,.2f} CAD.")


def cmd_run(a):
    p = load()
    fx = SK.usdcad() or p.get("fx") or 1.37
    p["fx"] = round(fx, 4)
    t = SK.ny_now()
    today, hm = t.strftime("%Y-%m-%d"), (t.hour, t.minute)
    info = {s: today_bars(s) for s in SYMS}
    px = {s: v[3] for s, v in info.items()}
    log = []
    now = SK.now().isoformat(timespec="seconds")
    # 1) close everything from the last check of the day, or from any earlier day still open
    late = hm >= (15, 30)
    for s in list(p["holdings"]):
        h = p["holdings"][s]
        if late or h["day"] != today:
            price = px[s] * (1 - COST)
            got = h["qty"] * price * (fx if SYMS[s][1] == "USD" else 1)
            p["cash"] += got
            p["holdings"].pop(s)
            p["trades"].append(dict(time=now, symbol=s, side="Sell", price=round(price, 4), value=round(got, 2), pnl=round(got - h["cost"], 2),
                                    why="End of day: day trades never stay open overnight."))
            log.append(f"Day trade: sold {s} {got - h['cost']:+.2f}")
    # 2) morning: buy the big gap-downs, once per day
    market_day = all(v[0] == today for v in info.values() if v[0]) and t.weekday() < 5
    if market_day and (9, 45) <= hm < (11, 0) and not p["days"].get(today):
        picks = []
        for s, (day, op, prev, last) in info.items():
            if op and prev and op < prev * (1 - GAP) and last < prev:
                picks.append((s, op / prev - 1))
        p["days"][today] = dict(checked=now, picks=[s for s, _ in picks])
        if picks:
            each = p["cash"] / len(picks)
            for s, gap in picks:
                price = px[s] * (1 + COST)
                conv = fx if SYMS[s][1] == "USD" else 1
                qty = each / (price * conv)
                p["cash"] -= each
                p["holdings"][s] = dict(qty=qty, cost=each, entry=price, day=today)
                p["trades"].append(dict(time=now, symbol=s, side="Buy", price=round(price, 4), value=round(each, 2), pnl=None,
                                        why=f"{SYMS[s][0]} opened {gap * 100:.1f}% below yesterday's close. Buy the dip, sell by the close."))
                log.append(f"Day trade: bought {s} (gap {gap * 100:.1f}%)")
        else:
            log.append("Day trade: no big gap-down at the open today, so no trade.")
    v = value(p, px, fx)
    p["history"].append(dict(time=now, value=round(v, 2)))
    p["history"] = p["history"][-6000:]
    p["last_run"] = now
    save(p)
    print("\n".join(log) or "Day trade: nothing to do.", f"Value ${v:,.2f} CAD.")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--cash", type=float, default=500); i.add_argument("--force", action="store_true")
    sub.add_parser("run")
    a = ap.parse_args()
    if a.cmd == "init":
        cmd_init(a)
        return
    try:
        cmd_run(a)
    except Exception as ex:  # a price outage must not stop the other steps
        print(f"Day-trading step skipped: {ex}")


if __name__ == "__main__":
    main()
