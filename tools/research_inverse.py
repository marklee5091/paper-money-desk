"""Can a falling crypto market be traded legally from Ontario? Inverse-Bitcoin ETF test.

An inverse Bitcoin ETF (TSX-listed, held in a normal brokerage/TFSA) returns about -1x Bitcoin's DAILY
move, minus fees (~1.5%/yr here). Daily reset means multi-day returns drift from -1x the total move.
Strategies (signal at a day's close, trade next day; 0.10% cost per switch):
  A. Bitcoin trend only: hold BTC above its N-day average, cash below (reference).
  B. Inverse only: hold the inverse ETF when BTC is below its N-day average, cash above.
  C. Both: BTC above the average, inverse ETF below.
N picked on 2021-2023 only (best Sharpe ratio), then run unchanged on 2024-today.
Run via: python tools/run.py tools/research_inverse.py
"""
import datetime as dt
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import backtest as B  # noqa: E402

FEE_YR = 0.015
SWITCH = 0.001


def run(closes, dates, n, mode, lo, hi):
    val, pos, curve = 1.0, "cash", []
    for i in range(1, len(closes)):
        D = dates[i]
        r = closes[i] / closes[i - 1] - 1
        if lo <= D <= hi:
            if pos == "btc":
                val *= 1 + r
            elif pos == "inv":
                val *= 1 - r - FEE_YR / 365
            curve.append(val)
        if i >= n:
            above = closes[i] > sum(closes[i - n + 1:i + 1]) / n
            want = {"A": "btc" if above else "cash", "B": "cash" if above else "inv", "C": "btc" if above else "inv"}[mode]
            if want != pos:
                if lo <= D <= hi:
                    val *= 1 - SWITCH * (2 if pos != "cash" and want != "cash" else 1)
                pos = want
    return curve


def stats(curve):
    rets = [curve[i] / curve[i - 1] - 1 for i in range(1, len(curve))]
    m = sum(rets) / len(rets)
    sd = math.sqrt(sum((x - m) ** 2 for x in rets) / len(rets)) or 1e-12
    years = len(curve) / 365
    return dict(ret=(curve[-1] - 1) * 100, cagr=(curve[-1] ** (1 / years) - 1) * 100, maxdd=B.max_dd([1.0] + curve), sharpe=m / sd * math.sqrt(365))


def main():
    k = B.klines("BTC")
    dates = [B.day(x[0]) for x in k]
    closes = [x[4] for x in k]
    DES = (dt.date(2021, 1, 1), dt.date(2023, 12, 31))
    TST = (dt.date(2024, 1, 1), dt.date(2099, 1, 1))
    L = ["# Falling-market test: inverse Bitcoin ETF (legal for Ontario retail)", "",
         f"Inverse fund modelled as -1x Bitcoin's daily move minus {FEE_YR * 100:.1f}%/yr; {SWITCH * 100:.1f}% per switch. "
         "Setting picked on 2021-23, then run unchanged on 2024-today.", "",
         "| Strategy | N picked | 2021-23 return | 2021-23 worst drop | 2024-today return | 2024-today worst drop | 2024-today Sharpe |",
         "|---|---|---|---|---|---|---|"]
    out = []
    for mode, label in (("A", "Bitcoin above its average, else cash"), ("B", "Inverse ETF below the average, else cash"),
                        ("C", "Bitcoin above, inverse ETF below")):
        best = max(((stats(run(closes, dates, n, mode, *DES))["sharpe"], n) for n in (20, 50, 100, 150, 200)))
        n = best[1]
        d = stats(run(closes, dates, n, mode, *DES)); t = stats(run(closes, dates, n, mode, *TST))
        out.append(dict(mode=mode, label=label, n=n, design=d, test=t))
        L.append(f"| {label} | {n} | {d['ret']:+.0f}% | -{d['maxdd']:.0f}% | {t['ret']:+.0f}% | -{t['maxdd']:.0f}% | {t['sharpe']:.2f} |")
    hold_d = stats(run(closes, dates, 1, "A", *DES)) if False else None
    bh = lambda lo, hi: [c / [x for x, D in zip(closes, dates) if D >= lo][0] for c, D in zip(closes, dates) if lo <= D <= hi]
    hd, ht = stats(bh(*DES)), stats(bh(*TST))
    L.append(f"| Buy and hold Bitcoin | - | {hd['ret']:+.0f}% | -{hd['maxdd']:.0f}% | {ht['ret']:+.0f}% | -{ht['maxdd']:.0f}% | {ht['sharpe']:.2f} |")
    text = "\n".join(L)
    d = os.path.join(B.ROOT, "reports", "backtest")
    open(os.path.join(d, "inverse_btc.md"), "w", encoding="utf-8").write(text)
    json.dump(out, open(os.path.join(d, "inverse_btc.json"), "w"), indent=1, default=str)
    print(text)


if __name__ == "__main__":
    main()
