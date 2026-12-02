"""Can a multi-factor model beat the sportsbooks? Walk-forward test on NFL and soccer.

NFL (nflverse 2006-2025, closing spreads):
  Elo team ratings (margin-aware, regress between seasons) + home field + rest difference
  + backup-quarterback penalty + wind/temperature on totals. Model settings are fit to predict
  game MARGINS on 2006-2015 only (not to maximise betting profit), then the betting threshold is
  picked on 2006-2015 and applied unchanged to 2016-2025.

SOCCER (football-data.co.uk, 17 leagues, 2017/18-2025/26):
  Per-league attack/defence ratings from goals and shots on target (exponentially weighted,
  home/away split), Poisson match model -> home/draw/away chances.
  Then blend with Pinnacle's fair price: p = w * model + (1 - w) * Pinnacle. w = 0 is the existing
  value strategy; if w > 0 doesn't help on design seasons, the model adds nothing.
  Bets at bet365. Design 2017/18-2021/22, test 2022/23-2025/26.
Run via: python tools/run.py tools/research_models.py
"""
import csv
import datetime as dt
import json
import math
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import research_sports as RS  # noqa: E402

ROOT = RS.ROOT


# =============================================================== NFL
def nfl_games():
    out = []
    with open(os.path.join(RS.SDIR, "games.csv"), encoding="utf-8") as fh:
        for g in csv.DictReader(fh):
            if g["season"] >= "2002":
                out.append(g)
    out.sort(key=lambda g: (g["gameday"], g["gametime"] or ""))
    return out


def nfl_predictions(games, k=20.0, hfa=1.6, rest_pt=0.25, qb_pen=4.0, regress=0.33):
    """Yield (game, model_home_margin) using only information before each game."""
    elo = defaultdict(lambda: 1500.0)
    season = None
    starters = defaultdict(list)  # team -> recent starting QB ids
    for g in games:
        if g["season"] != season:
            season = g["season"]
            for t in list(elo):
                elo[t] = 1500 + (elo[t] - 1500) * (1 - regress)
        h, a = g["home_team"], g["away_team"]
        diff_pts = (elo[h] - elo[a]) / 25.0
        neutral = g.get("location") == "Neutral"
        model = diff_pts + (0 if neutral else hfa)
        try:
            model += rest_pt * max(-4, min(4, (int(g["home_rest"]) - int(g["away_rest"])) / 3.5))
        except ValueError:
            pass
        for team, qb, sign in ((h, g["home_qb_id"], 1), (a, g["away_qb_id"], -1)):
            hist = starters[team][-8:]
            if qb and len(hist) >= 4:
                usual = max(set(hist), key=hist.count)
                if qb != usual and hist.count(usual) >= 5:
                    model -= sign * qb_pen
        yield g, model
        if g["result"] == "":
            continue
        margin = float(g["result"])
        exp_home = 1 / (1 + 10 ** (-(elo[h] - elo[a] + (0 if neutral else hfa * 25)) / 400))
        won = 1.0 if margin > 0 else 0.0 if margin < 0 else 0.5
        mult = math.log(abs(margin) + 1) * 2.2 / ((elo[h] - elo[a]) * 0.001 * (1 if margin > 0 else -1) + 2.2)
        delta = k * mult * (won - exp_home)
        elo[h] += delta
        elo[a] -= delta
        for team, qb in ((h, g["home_qb_id"]), (a, g["away_qb_id"])):
            if qb:
                starters[team].append(qb)


def nfl_section(L):
    games = nfl_games()
    design = lambda g: "2006" <= g["season"] <= "2015"
    test = lambda g: "2016" <= g["season"] <= "2025"
    # 1) fit model settings on design margins (prediction quality, not profit)
    best = None
    for hfa in (1.2, 1.6, 2.0):
        for qb_pen in (0.0, 3.0, 5.0):
            for rest_pt in (0.0, 0.5):
                err = [(float(g["result"]) - m) ** 2 for g, m in nfl_predictions(games, hfa=hfa, qb_pen=qb_pen, rest_pt=rest_pt)
                       if design(g) and g["result"] != ""]
                mse = sum(err) / len(err)
                if best is None or mse < best[0]:
                    best = (mse, dict(hfa=hfa, qb_pen=qb_pen, rest_pt=rest_pt))
    params = best[1]
    preds = [(g, m) for g, m in nfl_predictions(games, **params) if g["result"] != "" and g["spread_line"] and g["home_spread_odds"]]
    # how good is the model vs the closing line at predicting margins?
    def rmse(sel, f):
        e = [(float(g["result"]) - f(g, m)) ** 2 for g, m in preds if sel(g)]
        return math.sqrt(sum(e) / len(e))
    L += ["## NFL factor model vs closing spreads", "",
          f"Settings fit on 2006-2015 game margins: home field {params['hfa']} pts, backup-QB penalty {params['qb_pen']} pts, "
          f"rest {params['rest_pt']} pts per 3.5 days.",
          f"Prediction error (points, lower is better), 2016-2025: model {rmse(test, lambda g, m: m):.2f} "
          f"vs closing line {rmse(test, lambda g, m: float(g['spread_line'])):.2f}.", "",
          "Bet against the spread when the model disagrees with the closing line by at least N points:", "",
          "| N | Design bets | Design win % | Design ROI | Test bets | Test win % | Test ROI |", "|---|---|---|---|---|---|---|"]
    rows = []
    for n in (1.5, 2.5, 3.5, 5.0):
        res = {"d": [], "t": []}
        for g, m in preds:
            line = float(g["spread_line"])
            if abs(m - line) < n:
                continue
            side = "home" if m > line else "away"
            margin = float(g["result"]) - line
            if margin == 0:
                p = 0.0
            else:
                won = margin > 0 if side == "home" else margin < 0
                p = RS.american_payout(g[f"{side}_spread_odds"]) if won else -1.0
            if design(g):
                res["d"].append(p)
            elif test(g):
                res["t"].append(p)
        wr = lambda x: sum(1 for v in x if v > 0) / max(1, sum(1 for v in x if v != 0)) * 100
        roi = lambda x: sum(x) / max(1, len(x)) * 100
        rows.append(dict(n=n, design_n=len(res["d"]), design_roi=roi(res["d"]), test_n=len(res["t"]), test_roi=roi(res["t"])))
        L.append(f"| {n} | {len(res['d'])} | {wr(res['d']):.1f}% | {roi(res['d']):+.1f}% | {len(res['t'])} | {wr(res['t']):.1f}% | {roi(res['t']):+.1f}% |")
    return dict(params=params, rows=rows)


# =============================================================== SOCCER
def parse_date(s):
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def poisson_1x2(lh, la, n=10):
    ph = [math.exp(-lh) * lh ** i / math.factorial(i) for i in range(n)]
    pa = [math.exp(-la) * la ** i / math.factorial(i) for i in range(n)]
    H = sum(ph[i] * pa[j] for i in range(n) for j in range(n) if i > j)
    D = sum(ph[i] * pa[i] for i in range(n))
    A = 1 - H - D
    return [H, D, A]


def soccer_model_rows(rows, alpha=0.08, sot_w=0.5, conv=0.32):
    """Yield (row, model_probs) using only earlier matches in the same league."""
    by_league = defaultdict(list)
    for r in rows:
        d = parse_date(r.get("Date", ""))
        if d:
            by_league[r["_league"]].append((d, r))
    for lg, items in by_league.items():
        items.sort(key=lambda x: x[0])
        att, dfn, n = defaultdict(lambda: None), defaultdict(lambda: None), defaultdict(int)
        lh, la = 1.45, 1.15  # league home/away strength averages (EW)
        season = None
        for d, r in items:
            if r["_season"] != season:
                season = r["_season"]
                for t in list(n):
                    n[t] = min(n[t], 3)  # new season: trust old ratings less
            h, a = r["HomeTeam"], r["AwayTeam"]
            if n[h] >= 5 and n[a] >= 5 and att[h] and att[a]:
                mh = lh * (att[h][0] / lh) * (dfn[a][1] / lh)
                ma = la * (att[a][1] / la) * (dfn[h][0] / la)
                yield r, poisson_1x2(max(0.2, mh), max(0.2, ma))
            try:
                hg, ag = int(r["FTHG"]), int(r["FTAG"])
                hst, ast = int(r["HST"]), int(r["AST"])
            except (KeyError, ValueError, TypeError):
                continue
            ph = (1 - sot_w) * hg + sot_w * conv * hst
            pa = (1 - sot_w) * ag + sot_w * conv * ast
            lh += alpha * 0.2 * (ph - lh)
            la += alpha * 0.2 * (pa - la)
            for t, f, ag_, idx in ((h, ph, pa, 0), (a, pa, ph, 1)):
                if att[t] is None:
                    att[t] = [lh, la]
                    dfn[t] = [la, lh]
                att[t][idx] += alpha * (f - att[t][idx])
                dfn[t][idx] += alpha * (ag_ - dfn[t][idx])
                n[t] += 1


def soccer_section(L):
    rows = RS.soccer_rows()
    preds = list(soccer_model_rows(rows))
    design = lambda r: r["_season"] in RS.DESIGN_SEASONS
    # calibration: log loss of model vs Pinnacle (lower = better forecaster)
    def logloss(sel, probs_fn):
        tot, n = 0.0, 0
        for r, m in preds:
            if not sel(r):
                continue
            pr = probs_fn(r, m)
            if pr is None:
                continue
            idx = "HDA".index(r["FTR"])
            tot -= math.log(max(1e-9, pr[idx])); n += 1
        return tot / max(1, n), n
    pin = lambda r, m: RS.no_vig([RS.f(r.get(k)) for k in ("PSH", "PSD", "PSA")]) if all(RS.f(r.get(k)) for k in ("PSH", "PSD", "PSA")) else None
    ll_m, n_m = logloss(lambda r: not design(r), lambda r, m: m if pin(r, m) else None)
    ll_p, _ = logloss(lambda r: not design(r), pin)
    L += ["", "## Soccer factor model (goals + shots on target, home/away, Poisson)", "",
          f"{len(preds):,} matches with enough history. Forecast quality on test seasons (log loss, lower is better): "
          f"model {ll_m:.4f} vs Pinnacle {ll_p:.4f}.", "",
          "Blend p = w x model + (1 - w) x Pinnacle fair price; bet at bet365 when p x odds >= 1 + edge (odds 3.0 or shorter).", "",
          "| w (model weight) | Edge | Design bets | Design ROI | Test bets | Test ROI |", "|---|---|---|---|---|---|"]
    out = []
    for w in (0.0, 0.15, 0.3, 0.5):
        for e in (0.03, 0.05):
            res = {"d": [], "t": []}
            for r, m in preds:
                pf = pin(r, m)
                bk = [RS.f(r.get(f"B365{k}")) for k in "HDA"]
                if not pf or not all(bk):
                    continue
                for i, res_ in enumerate("HDA"):
                    p = w * m[i] + (1 - w) * pf[i]
                    if bk[i] <= 3.0 and bk[i] * p >= 1 + e:
                        res["d" if design(r) else "t"].append((bk[i] - 1) if r["FTR"] == res_ else -1.0)
            roi = lambda x: sum(x) / max(1, len(x)) * 100
            out.append(dict(w=w, edge=e, design_n=len(res["d"]), design_roi=roi(res["d"]), test_n=len(res["t"]), test_roi=roi(res["t"])))
            L.append(f"| {w} | {e * 100:.0f}% | {len(res['d']):,} | {roi(res['d']):+.1f}% | {len(res['t']):,} | {roi(res['t']):+.1f}% |")
    return dict(logloss_model=ll_m, logloss_pinnacle=ll_p, rows=out)


def main():
    L = ["# Factor models vs the sportsbooks", ""]
    nfl = nfl_section(L)
    soc = soccer_section(L)
    text = "\n".join(L)
    d = os.path.join(ROOT, "reports", "sports")
    open(os.path.join(d, "factor_models.md"), "w", encoding="utf-8").write(text)
    json.dump(dict(nfl=nfl, soccer=soc), open(os.path.join(d, "factor_models.json"), "w"), indent=1, default=str)
    print(text)


if __name__ == "__main__":
    main()
