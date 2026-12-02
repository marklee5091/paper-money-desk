"""Meme coin sleeve (paper, $500).

Rule (picked on 2024, judged on 2025-today, tools research in reports/backtest/memes.md):
  hold a meme coin while it closes above its 20-day average AND Bitcoin closes above its 50-day average;
  otherwise cash. Each coin gets an equal slot, so the sleeve is only fully invested when every coin trends.
  2024: +103% (worst drop -44%). 2025-today: -22% (vs -89% buy-and-hold basket, -36% Bitcoin).
Universe: 18 meme coins tradable in USD on Kraken. Prices: Kraken public daily candles. Fees 0.26% + 0.10% slippage.
State: state/memes.json.  Run via: python tools/run.py tools/memes.py <init|daily|status>
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import paper as P  # noqa: E402

STATE = os.path.join(P.ROOT, "state", "memes.json")
COINS = {"DOGE": "XDGUSD", "SHIB": "SHIBUSD", "PEPE": "PEPEUSD", "BONK": "BONKUSD", "WIF": "WIFUSD", "FLOKI": "FLOKIUSD",
         "TRUMP": "TRUMPUSD", "PENGU": "PENGUUSD", "FARTCOIN": "FARTCOINUSD", "POPCAT": "POPCATUSD", "MOG": "MOGUSD",
         "SPX": "SPXUSD", "PNUT": "PNUTUSD", "NEIRO": "NEIROUSD", "TURBO": "TURBOUSD", "MEME": "MEMEUSD", "MEW": "MEWUSD",
         "GIGA": "GIGAUSD"}
COIN_N, BTC_N = 20, 50
FEE, SLIP = P.RULES["fee_pct"] / 100, P.RULES["slippage_pct"] / 100


def load():
    if not os.path.exists(STATE):
        sys.exit("No meme sleeve yet. Run: python tools/run.py tools/memes.py init")
    return json.load(open(STATE, encoding="utf-8"))


def save(s):
    tmp = STATE + ".tmp"
    json.dump(s, open(tmp, "w", encoding="utf-8"), indent=2)
    os.replace(tmp, STATE)


def signals():
    btc = P.kraken_ohlc("XBTUSD", 1440)[:-1]
    bc = [c[4] for c in btc]
    btc_avg = sum(bc[-BTC_N:]) / BTC_N
    out = {"_btc": dict(close=bc[-1], avg=btc_avg, ok=bc[-1] > btc_avg)}
    for sym, pair in COINS.items():
        try:
            cs = P.kraken_ohlc(pair, 1440)
        except Exception as ex:
            out[sym] = dict(error=str(ex))
            continue
        done = cs[:-1]
        if len(done) < COIN_N + 10:
            out[sym] = dict(error="not enough history")
            continue
        closes = [c[4] for c in done]
        avg = sum(closes[-COIN_N:]) / COIN_N
        out[sym] = dict(price=cs[-1][4], close=closes[-1], avg=avg, up=closes[-1] > avg,
                        chg30=(closes[-1] / closes[-31] - 1) * 100 if len(closes) > 31 else None)
    return out


def value(s, sig):
    return s["cash"] + sum(h["qty"] * sig.get(sym, {}).get("price", h["last"]) for sym, h in s["holdings"].items())


def cmd_init(a):
    if os.path.exists(STATE) and not a.force:
        sys.exit("Meme sleeve exists. Use --force to start over.")
    save(dict(started=P.now().isoformat(), start_cash=a.cash, cash=a.cash, holdings={}, trades=[], history=[],
              rule=f"Coin above {COIN_N}-day average and Bitcoin above {BTC_N}-day average"))
    print(f"Meme sleeve started with ${a.cash:,.2f}.")


def cmd_daily(a):
    import risk as RISK
    alloc = RISK.settings("crypto")["trend_alloc_pct"] / 100
    s = load()
    sig = signals()
    btc = sig["_btc"]
    eligible = [c for c in COINS if "price" in sig.get(c, {})]
    want = {c for c in eligible if sig[c]["up"]} if btc["ok"] else set()
    log = [f"Bitcoin {btc['close']:,.0f} vs 50-day {btc['avg']:,.0f}: " + ("meme trades allowed." if btc["ok"] else "below, so memes stay in cash.")]
    # sells first
    for sym in list(s["holdings"]):
        h = s["holdings"][sym]
        if sym in want or "price" not in sig.get(sym, {}):
            if "price" in sig.get(sym, {}):
                h["last"] = sig[sym]["price"]
            continue
        px = sig[sym]["price"] * (1 - SLIP)
        proceeds = h["qty"] * px * (1 - FEE)
        reason = (f"{sym} closed below its {COIN_N}-day average." if btc["ok"] else
                  f"Bitcoin closed below its {BTC_N}-day average; memes usually fall hardest then.")
        s["trades"].append(dict(time=P.now().isoformat(), coin=sym, side="Sell", price=px, value=proceeds,
                                pnl=proceeds - h["cost"], why=reason))
        s["cash"] += proceeds
        del s["holdings"][sym]
        log.append(f"SOLD {sym} for {proceeds:,.2f} ({proceeds - h['cost']:+,.2f}). {reason}")
    # buys: equal slot per eligible coin
    slot = value(s, sig) * alloc / max(1, len(eligible))
    for sym in sorted(want - set(s["holdings"]), key=lambda c: -(sig[c].get("chg30") or 0)):
        spend = min(slot, s["cash"])
        if spend < 5:
            break
        px = sig[sym]["price"] * (1 + SLIP)
        qty = spend * (1 - FEE) / px
        why = (f"{sym} closed above its {COIN_N}-day average ({sig[sym]['close']:.6g} vs {sig[sym]['avg']:.6g}) while Bitcoin is "
               f"in an uptrend" + (f"; up {sig[sym]['chg30']:.0f}% over 30 days." if sig[sym].get("chg30") is not None else "."))
        s["holdings"][sym] = dict(qty=qty, cost=spend, entry=px, last=sig[sym]["price"], since=P.now().isoformat())
        s["cash"] -= spend
        s["trades"].append(dict(time=P.now().isoformat(), coin=sym, side="Buy", price=px, value=spend, why=why))
        log.append(f"BOUGHT {sym} for {spend:,.2f}. {why}")
    v = value(s, sig)
    s["last"] = dict(time=P.now().isoformat(), btc_ok=btc["ok"], btc_close=btc["close"], btc_avg=btc["avg"],
                     trending=sorted(c for c in eligible if sig[c]["up"]), eligible=len(eligible),
                     coins={c: {k: sig[c][k] for k in ("price", "avg", "up", "chg30") if k in sig[c]} for c in eligible})
    s["history"].append(dict(time=P.now().isoformat(), value=round(v, 2)))
    save(s)
    log.append(f"Meme sleeve ${v:,.2f}: {len(s['holdings'])} coins held, cash ${s['cash']:,.2f}. "
               f"{len(s['last']['trending'])} of {len(eligible)} coins above their 20-day average.")
    print("\n".join(log))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--cash", type=float, default=500); i.add_argument("--force", action="store_true")
    sub.add_parser("daily"); sub.add_parser("status")
    a = ap.parse_args()
    if a.cmd == "init":
        cmd_init(a)
    elif a.cmd == "daily":
        cmd_daily(a)
    else:
        print(json.dumps(load().get("last", {}), indent=1))


if __name__ == "__main__":
    main()
