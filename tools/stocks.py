"""Paper stock desk (CAD account): 50% Nasdaq 100 (QQQ) + 50% TSX (XIC), each held only while it closes
above its 200-day average, otherwise that half waits in cash.

Why this rule: tools/research_stocks.py tested trend, sector and asset momentum and dip-buying on 2006-2016,
then on unseen 2017-today. Nothing beat simply holding on return; this rule kept most of the gain with about
half the worst drop (test: 12.1%/yr, worst drop 18% vs 16.1%/yr and 33% for holding both).

Signals use completed daily closes (after 4:10 pm New York time). Prices: Yahoo Finance (free, no key).
QQQ is in USD and converted to CAD at the live USD/CAD rate. Fractional shares, 0.05% spread per trade.

  python tools/run.py tools/stocks.py run      (every desk check: mark prices, act once per new close)
  python tools/run.py tools/stocks.py init --cash 500
"""
import argparse
import datetime as dt
import json
import os
import sys

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state", "stocks.json")
SLEEVES = {"QQQ": dict(name="Nasdaq 100", ccy="USD", weight=0.5), "XIC.TO": dict(name="TSX (S&P/TSX Composite)", ccy="CAD", weight=0.5)}
MA = 200
COST = 0.0005


def now():
    return dt.datetime.now(dt.timezone.utc)


def ny_now():
    try:
        from zoneinfo import ZoneInfo
        return now().astimezone(ZoneInfo("America/New_York"))
    except Exception:
        return now() - dt.timedelta(hours=5)


def chart(sym, rng="2y"):
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass
    u = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval=1d"
    j = requests.get(u, headers={"User-Agent": "Mozilla/5.0"}, timeout=30).json()["chart"]["result"][0]
    tz = j["meta"].get("exchangeTimezoneName", "America/New_York")
    closes = j["indicators"]["quote"][0]["close"]
    try:
        from zoneinfo import ZoneInfo
        z = ZoneInfo(tz)
        dates = [dt.datetime.fromtimestamp(t, z).strftime("%Y-%m-%d") for t in j["timestamp"]]
    except Exception:
        dates = [dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d") for t in j["timestamp"]]
    bars = [(d, c) for d, c in zip(dates, closes) if c]
    return bars, float(j["meta"].get("regularMarketPrice") or bars[-1][1])


def usdcad():
    try:
        return chart("CAD=X", "5d")[1]
    except Exception:
        return None


def load():
    return json.load(open(STATE, encoding="utf-8"))


def save(p):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(p, open(STATE, "w", encoding="utf-8"), indent=1)


def complete_bars(bars):
    """Drop today's bar until the market has closed (4:10 pm New York)."""
    t = ny_now()
    if bars and bars[-1][0] == t.strftime("%Y-%m-%d") and (t.hour, t.minute) < (16, 10):
        return bars[:-1]
    return bars


def value(p, px, fx):
    v = p["cash"]
    for s, h in p["holdings"].items():
        v += h["qty"] * px[s] * (fx if SLEEVES[s]["ccy"] == "USD" else 1)
    return v


def cmd_init(a):
    if os.path.exists(STATE) and not a.force:
        sys.exit("Stock desk exists. Use --force to start over.")
    save(dict(started=now().isoformat(timespec="seconds"), start_cash=a.cash, cash=a.cash, holdings={}, trades=[],
              history=[], signals={}, last_close={}, bench=None))
    print(f"Paper stock account started with ${a.cash:,.2f} CAD.")


def cmd_run(a):
    p = load()
    fx = usdcad() or p.get("fx") or 1.37
    p["fx"] = round(fx, 4)
    px, info, log = {}, {}, []
    for s in SLEEVES:
        bars, last = chart(s)
        px[s] = last
        done = complete_bars(bars)
        closes = [c for _, c in done]
        ma = sum(closes[-MA:]) / MA if len(closes) >= MA else None
        info[s] = dict(date=done[-1][0], close=closes[-1], ma=ma, above=ma is not None and closes[-1] > ma)
    total = value(p, px, fx)
    for s, cfg in SLEEVES.items():
        x = info[s]
        if p["last_close"].get(s) == x["date"] or x["ma"] is None:
            continue  # already acted on this close
        p["last_close"][s] = x["date"]
        p["signals"][s] = dict(date=x["date"], close=round(x["close"], 4), ma=round(x["ma"], 4), above=x["above"])
        held = s in p["holdings"]
        conv = fx if cfg["ccy"] == "USD" else 1
        if x["above"] and not held:
            spend = min(p["cash"], total * cfg["weight"])
            if spend < 1:
                continue
            price = px[s] * (1 + COST)
            qty = spend / (price * conv)
            p["cash"] -= spend
            p["holdings"][s] = dict(qty=qty, cost=spend, since=now().isoformat(timespec="seconds"))
            p["trades"].append(dict(time=now().isoformat(timespec="seconds"), symbol=s, side="Buy", price=round(price, 4), qty=round(qty, 6),
                                    value=round(spend, 2), pnl=None, why=f"{cfg['name']} closed at {x['close']:.2f}, above its 200-day average "
                                    f"({x['ma']:.2f}). Uptrend: hold it."))
            log.append(f"Bought {s} ${spend:,.2f}")
        elif not x["above"] and held:
            h = p["holdings"].pop(s)
            price = px[s] * (1 - COST)
            got = h["qty"] * price * conv
            p["cash"] += got
            p["trades"].append(dict(time=now().isoformat(timespec="seconds"), symbol=s, side="Sell", price=round(price, 4), qty=round(h["qty"], 6),
                                    value=round(got, 2), pnl=round(got - h["cost"], 2), why=f"{cfg['name']} closed at {x['close']:.2f}, below its "
                                    f"200-day average ({x['ma']:.2f}). Downtrend: wait in cash."))
            log.append(f"Sold {s} {got - h['cost']:+,.2f}")
    v = value(p, px, fx)
    # benchmark: the same $ split 50/50 into both on day one, held no matter what
    if not p.get("bench"):
        p["bench"] = {s: p["start_cash"] * c["weight"] / (px[s] * (fx if c["ccy"] == "USD" else 1)) for s, c in SLEEVES.items()}
    bench = sum(q * px[s] * (fx if SLEEVES[s]["ccy"] == "USD" else 1) for s, q in p["bench"].items())
    p["history"].append(dict(time=now().isoformat(timespec="seconds"), value=round(v, 2), bench=round(bench, 2)))
    p["history"] = p["history"][-6000:]
    p["prices"] = {s: round(px[s], 4) for s in px}
    p["last_run"] = now().isoformat(timespec="seconds")
    save(p)
    print("\n".join(log) or "Stock desk: no change.", f"Value ${v:,.2f} CAD (hold both: ${bench:,.2f}).",
          "; ".join(f"{s} {'above' if info[s]['above'] else 'below'} 200-day ({info[s]['close']:.2f} vs {info[s]['ma']:.2f})" for s in SLEEVES))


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
    except Exception as ex:  # a price outage must not stop the crypto/sports steps in the same run
        print(f"Stock desk skipped this run: {ex}")


if __name__ == "__main__":
    main()
