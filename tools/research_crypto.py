"""Walk-forward research: which crypto strategy actually makes money?

Design period 2021-01-01..2023-12-31 picks each strategy's setting. The pick is then run,
untouched, on 2024-01-01..today (never seen during design). Pre-declared strategies and small
grids only (backtesting-frameworks skill: avoid overfitting and selection bias).

Universe: 22 coins incl. ones that crashed or were delisted (MATIC, FTT...) to limit survivorship bias.
Execution: signal at a day's close, trade at the next day's open, 0.26% fee + 0.10% slippage per side.
Run via: python tools/run.py tools/research_crypto.py
"""
import datetime as dt
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import backtest as B  # noqa: E402

COST = (B.R["fee_pct"] + B.R["slippage_pct"]) / 100
DESIGN = (dt.date(2021, 1, 1), dt.date(2023, 12, 31))
TEST = (dt.date(2024, 1, 1), dt.date(2099, 1, 1))


def load():
    data = {s: B.klines(s) for s in B.WIDER}
    rows = {}
    for s, ks in data.items():
        for k in ks:
            rows.setdefault(B.day(k[0]), {})[s] = (k[1], k[4])  # open, close
    dates = sorted(rows)
    closes = {s: [] for s in data}
    return dates, rows, data


def simulate(dates, rows, weight_fn, start, end, rebalance="weekly"):
    """weight_fn(i) -> {sym: weight} decided with data up to dates[i] close; executed at dates[i+1] open."""
    hist = {}  # sym -> list of closes up to current day
    units, cash, value = {}, 1.0, 1.0
    curve, target, turnover_total = [], None, 0.0
    for i, D in enumerate(dates):
        px = rows[D]
        # execute yesterday's target at today's open
        if target is not None and start <= D <= end:
            # liquidate anything without a price today (delisted) at its last close
            for s in list(units):
                if s not in px:
                    cash += units.pop(s) * hist[s][-1] * (1 - COST)
            val_open = cash + sum(u * px[s][0] for s, u in units.items())
            new_units = {s: val_open * w / px[s][0] for s, w in target.items() if w > 0 and s in px}
            traded = sum(abs(new_units.get(s, 0) - units.get(s, 0)) * px[s][0] for s in set(new_units) | set(units))
            cost = traded * COST
            turnover_total += traded / max(val_open, 1e-12)
            units = {s: u * (1 - cost / val_open) for s, u in new_units.items()} if val_open > 0 else {}
            cash = val_open - cost - sum(u * px[s][0] for s, u in units.items())
            target = None
        for s, (o, c) in px.items():
            hist.setdefault(s, []).append(c)
        if start <= D <= end:
            value = cash + sum(u * px[s][1] for s, u in units.items() if s in px) + \
                sum(u * hist[s][-1] for s, u in units.items() if s not in px)
            curve.append((D, value))
            if rebalance == "daily" or D.weekday() == 6:  # decide Sunday close, trade Monday open
                target = weight_fn(hist, D)
    return curve, turnover_total


def stats(curve):
    v = [x for _, x in curve]
    rets = [v[i] / v[i - 1] - 1 for i in range(1, len(v))]
    years = (curve[-1][0] - curve[0][0]).days / 365.25
    mean = sum(rets) / len(rets)
    sd = math.sqrt(sum((r - mean) ** 2 for r in rets) / len(rets)) or 1e-12
    return dict(ret=(v[-1] / v[0] - 1) * 100, cagr=((v[-1] / v[0]) ** (1 / years) - 1) * 100,
                maxdd=B.max_dd(v), sharpe=mean / sd * math.sqrt(365))


def sma(xs, n):
    return sum(xs[-n:]) / n


# ---------------------------------------------------------------- strategies
def btc_trend(n):
    def f(hist, D):
        c = hist.get("BTC", [])
        return {"BTC": 1.0} if len(c) >= n and c[-1] > sma(c, n) else {}
    return f


def basket_trend(n, universe):
    """Each coin above its own n-day average gets an equal slot; empty slots stay in cash."""
    def f(hist, D):
        elig = [s for s in universe if s in hist and len(hist[s]) >= 200 and hist[s][-1] > 0]
        if not elig:
            return {}
        on = [s for s in elig if hist[s][-1] > sma(hist[s], n)]
        return {s: 1 / len(elig) for s in on}
    return f


def basket_trend_filtered(n, universe):
    """Basket trend, but only while BTC itself is above its 200-day average."""
    base = basket_trend(n, universe)
    def f(hist, D):
        c = hist.get("BTC", [])
        if len(c) < 200 or c[-1] <= sma(c, 200):
            return {}
        return base(hist, D)
    return f


def rotation(k, look, universe):
    """Hold the k coins with the best `look`-day return, only if each is above its 100-day average."""
    def f(hist, D):
        cand = []
        for s in universe:
            c = hist.get(s, [])
            if len(c) >= max(200, look + 1) and c[-1] > sma(c, 100):
                cand.append((c[-1] / c[-1 - look] - 1, s))
        cand.sort(reverse=True)
        return {s: 1 / k for _, s in cand[:k]}
    return f


def hold(sym):
    return lambda hist, D: {sym: 1.0}


def main():
    dates, rows, _ = load()
    U = B.WIDER
    families = {
        "BTC trend (hold BTC above its N-day avg)": [(f"N={n}", btc_trend(n)) for n in (50, 100, 150, 200)],
        "Coin basket trend (each coin above its N-day avg)": [(f"N={n}", basket_trend(n, U)) for n in (20, 50, 100, 200)],
        "Basket trend + BTC above 200-day": [(f"N={n}", basket_trend_filtered(n, U)) for n in (20, 50, 100)],
        "Rotation (top K by momentum, above 100-day)": [(f"K={k},{lb}d", rotation(k, lb, U)) for k in (1, 3, 5) for lb in (30, 90)],
    }
    out, L = [], ["# Crypto strategy research: designed on 2021-2023, tested on 2024-today", "",
                  "Each strategy's setting was picked on 2021-2023 only (best Sharpe ratio), then run unchanged on 2024-today. "
                  "22 coins incl. crashed/delisted ones. Weekly rebalance (decide Sunday close, trade Monday open). "
                  f"Costs {COST * 100:.2f}% per side.", "",
                  "| Strategy | Setting picked | Design 2021-23 return | Design max drop | Test 2024-today return | Test per year | Test max drop | Test Sharpe |",
                  "|---|---|---|---|---|---|---|---|"]
    for fam, variants in families.items():
        scored = []
        for name, fn in variants:
            c, _ = simulate(dates, rows, fn, *DESIGN)
            scored.append((stats(c)["sharpe"], name, fn, stats(c)))
        scored.sort(key=lambda x: -x[0])
        _, name, fn, ds = scored[0]
        tc, turn = simulate(dates, rows, fn, *TEST)
        ts = stats(tc)
        out.append(dict(family=fam, pick=name, design=ds, test=ts, all_design={n: round(s[0], 2) for s, n in [((x[0],), x[1]) for x in scored]}))
        L.append(f"| {fam} | {name} | {ds['ret']:+.0f}% | -{ds['maxdd']:.0f}% | {ts['ret']:+.0f}% | {ts['cagr']:+.1f}% | -{ts['maxdd']:.0f}% | {ts['sharpe']:.2f} |")
    for label, fn in (("Buy and hold BTC", hold("BTC")), ("Buy and hold ETH", hold("ETH"))):
        ds = stats(simulate(dates, rows, fn, *DESIGN)[0])
        ts = stats(simulate(dates, rows, fn, *TEST)[0])
        L.append(f"| {label} | - | {ds['ret']:+.0f}% | -{ds['maxdd']:.0f}% | {ts['ret']:+.0f}% | {ts['cagr']:+.1f}% | -{ts['maxdd']:.0f}% | {ts['sharpe']:.2f} |")
    L += ["", "## Design-period Sharpe for every setting tried (shows how sensitive each family is)"]
    for o in out:
        L.append(f"- {o['family']}: {o['all_design']}")
    text = "\n".join(L)
    d = os.path.join(B.ROOT, "reports", "backtest")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "strategy_research.md"), "w", encoding="utf-8").write(text)
    json.dump(out, open(os.path.join(d, "strategy_research.json"), "w"), indent=1, default=str)
    print(text)


if __name__ == "__main__":
    main()
