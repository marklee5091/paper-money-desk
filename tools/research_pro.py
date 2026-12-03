"""What do professional bettors do differently, and does it work on real odds? Walk-forward test.

Data: football-data.co.uk, 17 European soccer leagues, match-result (1X2) odds, seasons 2017/18 -> 2025/26.
  Fair price comes from Pinnacle's pre-match odds; bets are placed at bet365 (a typical soft book in Ontario)
  and at the best price across books (line shopping). Judged by profit AND closing line value (CLV vs
  Pinnacle's closing fair price), the measure pros trust most.
Design seasons 2017/18-2021/22 pick the settings; test seasons 2022/23-2025/26 judge them, unseen.

Pro methods tested:
  1. How the bookmaker margin is removed from Pinnacle's price (multiplicative / power / Shin).
     Simple division overstates longshots' chances (the favourite-longshot bias).
  2. A sharper fair price: Pinnacle blended with the market average (the "wisdom of the crowd").
  3. Skipping games where Pinnacle's own margin is high (thin, less certain markets).
  4. Edge thresholds and odds caps.
  5. Kelly vs flat staking on the chosen rule.
Run: python tools/run.py tools/research_pro.py   -> reports/sports/pro_methods.md + .json
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import research_sports as RS  # noqa: E402

ROOT = RS.ROOT
OUT = os.path.join(ROOT, "reports", "sports")
f = RS.f


def mult(odds):
    return RS.no_vig(odds)


def power(odds):
    """Fair p_i = (1/o_i)^k with k chosen so they add to 1. Shrinks longshots more than favourites."""
    q = [1 / o for o in odds]
    lo, hi = 1.0, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        if sum(x ** k for x in q) > 1:
            lo = k
        else:
            hi = k
    k = (lo + hi) / 2
    s = [x ** k for x in q]
    t = sum(s)
    return [x / t for x in s]


def shin(odds):
    """Shin (1993): the margin comes from protecting against insiders, so it sits mostly on longshots."""
    q = [1 / o for o in odds]
    B = sum(q)
    lo, hi = 0.0, 0.4
    for _ in range(60):
        z = (lo + hi) / 2
        p = [(math.sqrt(z * z + 4 * (1 - z) * x * x / B) - z) / (2 * (1 - z)) for x in q]
        if sum(p) > 1:
            lo = z
        else:
            hi = z
    z = (lo + hi) / 2
    p = [(math.sqrt(z * z + 4 * (1 - z) * x * x / B) - z) / (2 * (1 - z)) for x in q]
    t = sum(p)
    return [x / t for x in p]


DEVIG = {"multiplicative": mult, "power": power, "shin": shin}


def rows():
    out = []
    for r in RS.soccer_rows():
        ps = [f(r.get(k)) for k in ("PSH", "PSD", "PSA")]
        pc = [f(r.get(k)) for k in ("PSCH", "PSCD", "PSCA")]
        b365 = [f(r.get(k)) for k in ("B365H", "B365D", "B365A")]
        mx = [f(r.get(k)) for k in ("MaxH", "MaxD", "MaxA")]
        avg = [f(r.get(k)) for k in ("AvgH", "AvgD", "AvgA")]
        if not (all(ps) and all(pc) and all(b365)):
            continue
        out.append(dict(season=r["_season"], design=r["_season"] in RS.DESIGN_SEASONS, ps=ps, pc=pc, b365=b365,
                        mx=mx if all(mx) else None, avg=avg if all(avg) else None, res="HDA".index(r["FTR"])))
    return out


def bets(R, book="b365", devig="multiplicative", edge=0.04, max_odds=6.0, max_margin=None, blend=0.0, min_odds=1.0):
    fn = DEVIG[devig]
    out = []
    for r in R:
        offer = r[book]
        if offer is None:
            continue
        if max_margin is not None and sum(1 / o for o in r["ps"]) - 1 > max_margin:
            continue
        fair = fn(r["ps"])
        if blend and r["avg"]:
            a = fn(r["avg"])
            fair = [(1 - blend) * x + blend * y for x, y in zip(fair, a)]
        close = power(r["pc"])  # judge CLV with one fixed, conservative method
        best = None
        for i in range(3):
            e = offer[i] * fair[i] - 1
            if e >= edge and min_odds <= offer[i] <= max_odds and (best is None or e > best[1]):
                best = (i, e)
        if best:  # one bet per game, like the desk
            i, e = best
            out.append(dict(design=r["design"], odds=offer[i], won=r["res"] == i, edge=e, clv=offer[i] * close[i] - 1, p=fair[i]))
    return out


def stats(B):
    n = len(B)
    if not n:
        return dict(n=0, roi=None, clv=None)
    prof = sum((b["odds"] - 1) if b["won"] else -1 for b in B)
    return dict(n=n, roi=round(prof / n * 100, 2), clv=round(sum(b["clv"] for b in B) / n * 100, 2),
                avg_odds=round(sum(b["odds"] for b in B) / n, 2))


def split(B):
    return stats([b for b in B if b["design"]]), stats([b for b in B if not b["design"]])


def growth(B, kelly_frac=None, flat_pct=1.0, cap=0.03):
    """Bankroll multiple over the test bets, betting in date order (rows are already in season order)."""
    bank, low, peak, dd = 1.0, 1.0, 1.0, 0.0
    for b in B:
        if kelly_frac is None:
            st = bank * flat_pct / 100
        else:
            st = bank * min(cap, kelly_frac * b["edge"] / (b["odds"] - 1))
        bank += st * (b["odds"] - 1) if b["won"] else -st
        peak = max(peak, bank)
        dd = max(dd, 1 - bank / peak)
    return dict(end=round(bank, 3), worst_drop=round(dd * 100, 1))


def main():
    R = rows()
    L = ["# Pro betting methods, tested on real odds", "",
         f"{len(R):,} soccer matches (17 European leagues). Design 2017/18-2021/22, test 2022/23-2025/26 (unseen).",
         "Flat 1-unit stakes. ROI = profit per bet. CLV = how much better the price was than Pinnacle's closing fair price.",
         "A method only counts if it beats the current desk on the **test** seasons, on both ROI and CLV.", ""]
    res = {}

    def table(title, cases):
        nonlocal L
        L += [f"## {title}", "", "| Setting | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV |", "|---|---|---|---|---|---|---|"]
        out = {}
        for name, kw in cases:
            d, t = split(bets(R, **kw))
            out[name] = dict(design=d, test=t, kw=kw)
            L.append(f"| {name} | {d['n']} | {d['roi']}% | {d['clv']}% | {t['n']} | {t['roi']}% | {t['clv']}% |")
        L.append("")
        res[title] = out
        return out

    table("1. Removing the margin (bet365, edge 4%, odds up to 6)", [(k, dict(devig=k)) for k in DEVIG])
    table("1b. Same, best price across books (line shopping)", [(k, dict(devig=k, book="mx")) for k in DEVIG])
    table("2. Blend Pinnacle with the market average (power method)",
          [(f"{int(w * 100)}% market average", dict(devig="power", blend=w)) for w in (0.0, 0.25, 0.5)])
    table("3. Skip high-margin Pinnacle markets (power)",
          [("no filter", dict(devig="power")), ("margin under 4%", dict(devig="power", max_margin=0.04)),
           ("margin under 3%", dict(devig="power", max_margin=0.03))])
    table("4. Edge threshold (power)", [(f"{int(e * 100)}%+", dict(devig="power", edge=e)) for e in (0.02, 0.03, 0.04, 0.05, 0.06)])
    table("4b. Odds range (power, edge 4%)", [("1.0-2.5", dict(devig="power", max_odds=2.5)), ("2.5-4.0", dict(devig="power", min_odds=2.5, max_odds=4.0)),
                                               ("4.0-6.0", dict(devig="power", min_odds=4.0, max_odds=6.0)), ("6.0-10", dict(devig="power", min_odds=6.0, max_odds=10.0)),
                                               ("1.0-6.0", dict(devig="power"))])
    # 5. staking on the test seasons, current desk rule vs the power rule
    L += ["## 5. Staking (test seasons, bankroll multiple and worst drop)", "", "| Rule | Staking | End bankroll (x start) | Worst drop |", "|---|---|---|---|"]
    stake = {}
    for rule, kw in (("current desk (multiplicative)", dict(devig="multiplicative")), ("power method", dict(devig="power"))):
        T = [b for b in bets(R, **kw) if not b["design"]]
        for nm, g in (("flat 1%", growth(T)), ("30% Kelly, max 3%", growth(T, 0.30)), ("50% Kelly, max 3%", growth(T, 0.50)), ("100% Kelly, max 5%", growth(T, 1.0, cap=0.05))):
            stake[f"{rule} / {nm}"] = g
            L.append(f"| {rule} | {nm} | {g['end']} | {g['worst_drop']}% |")
    res["staking"] = stake
    os.makedirs(OUT, exist_ok=True)
    open(os.path.join(OUT, "pro_methods.md"), "w", encoding="utf-8").write(chr(10).join(L))
    json.dump(res, open(os.path.join(OUT, "pro_methods.json"), "w", encoding="utf-8"), indent=1)
    print(chr(10).join(L))


if __name__ == "__main__":
    main()
