"""Bitcoin trend sleeve (paper, $500): hold BTC while it closes above its 50-day average, else cash.

Research (tools/research_inverse.py + delay check): checked daily with a one-day delay and Kraken costs,
50-day was +126% on 2021-23 and +69% on 2024-today, vs buy-and-hold +44% / +35%, with smaller
drops (-36% vs -53% on 2024-today). Checked weekly it failed, so this runs every day.
Prices: Kraken public daily candles (completed days only). Fees 0.26% + slippage 0.10% per trade.
State: state/btc_trend.json.  Run via: python tools/run.py tools/btc_trend.py <init|daily|status>
"""
import argparse
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paper as P  # noqa: E402

STATE = os.path.join(P.ROOT, "state", "btc_trend.json")
N = 50
COST = (P.RULES["fee_pct"] + P.RULES["slippage_pct"]) / 100


def load():
    if not os.path.exists(STATE):
        sys.exit("No Bitcoin trend sleeve yet. Run: python tools/run.py tools/btc_trend.py init")
    return json.load(open(STATE, encoding="utf-8"))


def save(s):
    tmp = STATE + ".tmp"
    json.dump(s, open(tmp, "w", encoding="utf-8"), indent=2)
    os.replace(tmp, STATE)


def signal():
    candles = P.kraken_ohlc("XBTUSD", 1440)
    done = candles[:-1]
    closes = [c[4] for c in done]
    avg = sum(closes[-N:]) / N
    return dict(price=candles[-1][4], last_close=closes[-1], avg=avg, above=closes[-1] > avg,
                close_day=dt.datetime.fromtimestamp(done[-1][0], dt.timezone.utc).strftime("%Y-%m-%d"))


def value(s, price):
    return s["cash"] + s["btc"] * price


def cmd_init(a):
    if os.path.exists(STATE) and not a.force:
        sys.exit("Sleeve exists. Use --force to start over.")
    sig = signal()
    save(dict(started=P.now().isoformat(), start_cash=a.cash, cash=a.cash, btc=0.0, btc_start=sig["price"],
              trades=[], history=[dict(time=P.now().isoformat(), value=a.cash, btc_price=sig["price"])], rule=f"BTC above {N}-day average"))
    print(f"Bitcoin trend sleeve started with ${a.cash:,.2f}.")


def cmd_daily(a):
    s = load()
    sig = signal()
    px = sig["price"]
    holding = s["btc"] > 0
    msg = f"BTC close {sig['last_close']:,.0f} vs {N}-day average {sig['avg']:,.0f} ({'above' if sig['above'] else 'below'})."
    import risk as RISK
    alloc = RISK.settings("crypto")["trend_alloc_pct"] / 100
    if sig["above"] and not holding:
        fill = px * (1 + P.RULES["slippage_pct"] / 100)
        spend = s["cash"] * alloc
        qty = spend * (1 - P.RULES["fee_pct"] / 100) / fill
        s["trades"].append(dict(time=P.now().isoformat(), side="Buy", price=fill, qty=qty, value=spend,
                                why=f"Bitcoin closed above its {N}-day average ({sig['last_close']:,.0f} vs {sig['avg']:,.0f}). "
                                    f"Uptrend: invest {alloc * 100:.0f}% of the sleeve."))
        s["btc"], s["cash"] = qty, s["cash"] - spend
        msg += f" BOUGHT {qty:.6f} BTC at {fill:,.0f}."
    elif not sig["above"] and holding:
        fill = px * (1 - P.RULES["slippage_pct"] / 100)
        proceeds = s["btc"] * fill * (1 - P.RULES["fee_pct"] / 100)
        buy = next((t for t in reversed(s["trades"]) if t["side"] == "Buy"), None)
        s["trades"].append(dict(time=P.now().isoformat(), side="Sell", price=fill, qty=s["btc"], value=proceeds,
                                pnl=proceeds - (buy["value"] if buy else proceeds),
                                why=f"Bitcoin closed below its {N}-day average ({sig['last_close']:,.0f} vs {sig['avg']:,.0f}). Downtrend: cash."))
        s["cash"], s["btc"] = s["cash"] + proceeds, 0.0
        msg += f" SOLD at {fill:,.0f}."
    else:
        msg += " Holding Bitcoin." if holding else " Staying in cash."
    s["last"] = dict(time=P.now().isoformat(), **sig, note=msg)
    s["history"].append(dict(time=P.now().isoformat(), value=round(value(s, px), 2), btc_price=px))
    save(s)
    print(msg, f"Sleeve value ${value(s, px):,.2f}.")


def cmd_status(a):
    s = load()
    print(json.dumps(s.get("last", {}), indent=1), f"cash {s['cash']:.2f} btc {s['btc']:.6f}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--cash", type=float, default=500); i.add_argument("--force", action="store_true")
    sub.add_parser("daily"); sub.add_parser("status")
    a = ap.parse_args()
    {"init": cmd_init, "daily": cmd_daily, "status": cmd_status}[a.cmd](a)


if __name__ == "__main__":
    main()
