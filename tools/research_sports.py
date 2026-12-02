"""Walk-forward sports betting research: what has actually made money?

SOCCER (football-data.co.uk, 17 European leagues, 2019/20 -> 2025/26)
  Fair probability = Pinnacle's pre-match odds with the margin removed (Pinnacle is the sharpest book).
  Value bet = a book pays more than fair by at least `edge`. Tested at:
    - bet365 (available in Ontario)
    - best price across ~all books (an upper bound; not all are available in Ontario)
  Also measures closing line value (CLV) vs Pinnacle's closing odds - the best skill signal.
  Plus a simple bias check: favourites vs longshots at bet365.
  Design seasons 2019/20-2021/22, test seasons 2022/23-2025/26.

NFL (nflverse, closing lines, 2006 -> 2025)
  Pre-declared angles from betting folklore/literature, bet at the closing price.
  Design 2006-2015, test 2016-2025.

Flat 1-unit stakes everywhere so results show edge, not staking luck.
Run via: python tools/run.py tools/research_sports.py
"""
import csv
import glob
import json
import os
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SDIR = os.path.join(ROOT, "data", "sports")
DESIGN_SEASONS = {"1718", "1819", "1920", "2021", "2122"}
SOCCER_ROWS = []


def f(x):
    try:
        v = float(x)
        return v if v > 1.0 else None
    except (TypeError, ValueError):
        return None


def no_vig(odds):
    inv = [1 / o for o in odds]
    s = sum(inv)
    return [p / s for p in inv]


# ---------------------------------------------------------------- soccer
def soccer_rows():
    rows = []
    for path in sorted(glob.glob(os.path.join(SDIR, "*_*.csv"))):
        league, season = os.path.basename(path)[:-4].split("_")
        with open(path, encoding="latin-1", newline="") as fh:
            for r in csv.DictReader(fh):
                if not r.get("FTR"):
                    continue
                r["_league"], r["_season"] = league, season
                rows.append(r)
    return rows


def soccer_bets(rows, book, edge, markets=("1x2", "ou")):
    """Yield (season, league, odds, won, clv) for every value bet."""
    out = []
    for r in rows:
        if "1x2" in markets:
            ps = [f(r.get(k)) for k in ("PSH", "PSD", "PSA")]
            pc = [f(r.get(k)) for k in ("PSCH", "PSCD", "PSCA")]
            bk = [f(r.get(f"{book}{k}")) for k in ("H", "D", "A")]
            if all(ps) and all(bk):
                fair = no_vig(ps)
                closing = no_vig(pc) if all(pc) else None
                for i, res in enumerate("HDA"):
                    if bk[i] * fair[i] >= 1 + edge:
                        clv = bk[i] * closing[i] - 1 if closing else None
                        out.append((r["_season"], r["_league"], "1x2", bk[i], r["FTR"] == res, clv))
        if "ou" in markets:
            ps = [f(r.get("P>2.5")), f(r.get("P<2.5"))]
            pc = [f(r.get("PC>2.5")), f(r.get("PC<2.5"))]
            bkey = {"Max": ("Max>2.5", "Max<2.5"), "B365": ("B365>2.5", "B365<2.5")}[book]
            bk = [f(r.get(k)) for k in bkey]
            try:
                goals = int(r["FTHG"]) + int(r["FTAG"])
            except (KeyError, ValueError):
                continue
            if all(ps) and all(bk):
                fair = no_vig(ps)
                closing = no_vig(pc) if all(pc) else None
                for i, won in enumerate((goals > 2.5, goals < 2.5)):
                    if bk[i] * fair[i] >= 1 + edge:
                        clv = bk[i] * closing[i] - 1 if closing else None
                        out.append((r["_season"], r["_league"], "ou", bk[i], won, clv))
    return out


def summarize(bets):
    n = len(bets)
    if not n:
        return dict(n=0, roi=0, win=0, clv=None, avg_odds=0)
    profit = sum((o - 1) if w else -1 for _, _, _, o, w, _ in bets)
    clvs = [c for *_, c in bets if c is not None]
    return dict(n=n, roi=profit / n * 100, win=sum(1 for b in bets if b[4]) / n * 100,
                clv=sum(clvs) / len(clvs) * 100 if clvs else None, avg_odds=sum(b[3] for b in bets) / n,
                profit=profit)


def soccer_section(L):
    rows = soccer_rows()
    L += ["## Soccer: value bets vs Pinnacle's fair odds", "",
          f"{len(rows):,} matches, 17 leagues. Bet when a book's odds beat Pinnacle's no-margin price by at least the edge. "
          "Flat 1-unit stakes. CLV = how much better our price was than Pinnacle's closing fair price (positive = skill).", ""]
    results = {}
    for book, bname in (("B365", "bet365 (in Ontario)"), ("Max", "Best price, all books")):
        L += [f"### {bname}", "", "| Edge | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV | Test profit (units) |",
              "|---|---|---|---|---|---|---|---|"]
        best = None
        for edge in (0.0, 0.02, 0.04, 0.06, 0.08):
            bets = soccer_bets(rows, book, edge)
            d = summarize([b for b in bets if b[0] in DESIGN_SEASONS])
            t = summarize([b for b in bets if b[0] not in DESIGN_SEASONS])
            results[(book, edge)] = (d, t, bets)
            SOCCER_ROWS.append(dict(book=bname, edge=edge * 100, design_n=d["n"], design_roi=round(d["roi"], 2),
                                    design_clv=round(d["clv"], 2) if d["clv"] is not None else None, test_n=t["n"],
                                    test_roi=round(t["roi"], 2), test_clv=round(t["clv"], 2) if t["clv"] is not None else None))
            clvd = f"{d['clv']:+.1f}%" if d["clv"] is not None else "-"
            clvt = f"{t['clv']:+.1f}%" if t["clv"] is not None else "-"
            L.append(f"| {edge * 100:.0f}% | {d['n']:,} | {d['roi']:+.1f}% | {clvd} | {t['n']:,} | {t['roi']:+.1f}% | {clvt} | {t.get('profit', 0):+.0f} |")
            if d["n"] >= 300 and (best is None or d["roi"] > best[1]):
                best = (edge, d["roi"])
        L.append(f"\nSetting picked on design seasons: edge {best[0] * 100:.0f}%.\n")
        results[(book, "pick")] = best[0]
    # by league for the bet365 pick, test seasons
    pick = results[("B365", "pick")]
    bets = [b for b in results[("B365", pick)][2] if b[0] not in DESIGN_SEASONS]
    by_l = defaultdict(list)
    for b in bets:
        by_l[b[1]].append(b)
    L += [f"### bet365 at {pick * 100:.0f}% edge, test seasons, by league", "", "| League | Bets | ROI | CLV |", "|---|---|---|---|"]
    for lg, bl in sorted(by_l.items(), key=lambda x: -summarize(x[1])["roi"]):
        s = summarize(bl)
        L.append(f"| {lg} | {s['n']} | {s['roi']:+.1f}% | {s['clv']:+.1f}% |" if s["clv"] is not None else f"| {lg} | {s['n']} | {s['roi']:+.1f}% | - |")
    # favourite-longshot at bet365
    L += ["", "### Bias check: betting every outcome at bet365, by odds range (all seasons)", "",
          "| Odds range | Bets | ROI |", "|---|---|---|"]
    buckets = defaultdict(list)
    for r in rows:
        for k, res in (("H", "H"), ("D", "D"), ("A", "A")):
            o = f(r.get(f"B365{k}"))
            if o:
                lo = next(x for x in (1.0, 1.5, 2.0, 3.0, 5.0, 10.0, 1e9) if o < [1.5, 2.0, 3.0, 5.0, 10.0, 1e9, 1e10][[1.0, 1.5, 2.0, 3.0, 5.0, 10.0, 1e9].index(x)])
                buckets[lo].append((None, None, None, o, r["FTR"] == res, None))
    labels = {1.0: "under 1.50", 1.5: "1.50-1.99", 2.0: "2.00-2.99", 3.0: "3.00-4.99", 5.0: "5.00-9.99", 10.0: "10.00+"}
    for lo in sorted(buckets):
        s = summarize(buckets[lo])
        L.append(f"| {labels[lo]} | {s['n']:,} | {s['roi']:+.1f}% |")
    return results


# ---------------------------------------------------------------- NFL
def american_payout(odds):
    o = float(odds)
    return o / 100 if o > 0 else 100 / -o


def nfl_section(L):
    games = []
    with open(os.path.join(SDIR, "games.csv"), encoding="utf-8") as fh:
        for g in csv.DictReader(fh):
            if g["result"] and g["spread_line"] and g["home_spread_odds"] and g["season"] >= "2006":
                games.append(g)

    def ats(g, side):
        """Bet `side` ('home'/'away') against the spread at its closing price. Returns profit or None on push."""
        margin = float(g["result"]) - float(g["spread_line"])  # home margin vs line (positive spread = home favoured)
        if margin == 0:
            return 0.0
        won = margin > 0 if side == "home" else margin < 0
        return american_payout(g[f"{side}_spread_odds"]) if won else -1.0

    def total(g, side):
        if not g["total_line"] or not g["under_odds"]:
            return None
        d = float(g["total"]) - float(g["total_line"])
        if d == 0:
            return 0.0
        won = d > 0 if side == "over" else d < 0
        return american_payout(g[f"{side}_odds"]) if won else -1.0

    def ml(g, side):
        if not g[f"{side}_moneyline"]:
            return None
        won = float(g["result"]) > 0 if side == "home" else float(g["result"]) < 0
        if float(g["result"]) == 0:
            return 0.0
        return american_payout(g[f"{side}_moneyline"]) if won else -1.0

    sp = lambda g: float(g["spread_line"])
    angles = {
        "Home underdogs, against the spread": lambda g: ats(g, "home") if sp(g) < 0 else None,
        "Road underdogs, against the spread": lambda g: ats(g, "away") if sp(g) > 0 else None,
        "Underdogs of 7+ points, against the spread": lambda g: (ats(g, "home") if sp(g) <= -7 else ats(g, "away") if sp(g) >= 7 else None),
        "Divisional underdogs, against the spread": lambda g: (ats(g, "home") if sp(g) < 0 else ats(g, "away") if sp(g) > 0 else None) if g["div_game"] == "1" else None,
        "Team with 3+ more rest days, against the spread": lambda g: (ats(g, "home") if int(g["home_rest"]) - int(g["away_rest"]) >= 3 else ats(g, "away") if int(g["away_rest"]) - int(g["home_rest"]) >= 3 else None),
        "Under when wind is 15+ mph": lambda g: total(g, "under") if g["wind"] and float(g["wind"]) >= 15 else None,
        "Under when it's 32F or colder": lambda g: total(g, "under") if g["temp"] and float(g["temp"]) <= 32 else None,
        "Over in domes": lambda g: total(g, "over") if g["roof"] in ("dome", "closed") else None,
        "Moneyline underdogs +250 or longer": lambda g: (ml(g, "home") if g["home_moneyline"] and float(g["home_moneyline"]) >= 250 else ml(g, "away") if g["away_moneyline"] and float(g["away_moneyline"]) >= 250 else None),
        "Moneyline favourites -300 or shorter": lambda g: (ml(g, "home") if g["home_moneyline"] and float(g["home_moneyline"]) <= -300 else ml(g, "away") if g["away_moneyline"] and float(g["away_moneyline"]) <= -300 else None),
        "Playoff underdogs, against the spread": lambda g: (ats(g, "home") if sp(g) < 0 else ats(g, "away") if sp(g) > 0 else None) if g["game_type"] != "REG" else None,
    }
    L += ["", "## NFL: popular betting angles at closing lines", "",
          f"{len(games):,} games 2006-2025. Each angle was fixed in advance. Design 2006-2015, test 2016-2025. "
          "Break-even at standard -110 pricing is a 52.4% win rate.", "",
          "| Angle | Design bets | Design ROI | Test bets | Test win rate | Test ROI |", "|---|---|---|---|---|---|"]
    out = {}
    for name, fn in angles.items():
        res = {"d": [], "t": []}
        for g in games:
            try:
                p = fn(g)
            except (ValueError, KeyError):
                p = None
            if p is None:
                continue
            res["d" if g["season"] <= "2015" else "t"].append(p)
        def roi(x):
            return sum(x) / len(x) * 100 if x else 0
        def wr(x):
            dec = [p for p in x if p != 0]
            return sum(1 for p in dec if p > 0) / len(dec) * 100 if dec else 0
        out[name] = dict(design_n=len(res["d"]), design_roi=roi(res["d"]), test_n=len(res["t"]), test_roi=roi(res["t"]))
        L.append(f"| {name} | {len(res['d'])} | {roi(res['d']):+.1f}% | {len(res['t'])} | {wr(res['t']):.1f}% | {roi(res['t']):+.1f}% |")
    return out


def value_table(L, title, bets_by_edge, design_fn, edges, note=""):
    """bets_by_edge[edge] = list of (period_key, odds, won, clv). Prints design/test table, returns rows."""
    L += ["", f"### {title}", note, "", "| Edge | Design bets | Design ROI | Design CLV | Test bets | Test ROI | Test CLV | Test profit (units) |",
          "|---|---|---|---|---|---|---|---|"]
    rows = []
    for e in edges:
        bets = bets_by_edge[e]
        d = summarize([(None, None, None, o, w, c) for k, o, w, c in bets if design_fn(k)])
        t = summarize([(None, None, None, o, w, c) for k, o, w, c in bets if not design_fn(k)])
        cl = lambda x: f"{x['clv']:+.1f}%" if x["clv"] is not None else "-"
        L.append(f"| {e * 100:.0f}% | {d['n']:,} | {d['roi']:+.1f}% | {cl(d)} | {t['n']:,} | {t['roi']:+.1f}% | {cl(t)} | {t.get('profit', 0):+.0f} |")
        rows.append(dict(edge=e * 100, design_n=d["n"], design_roi=round(d["roi"], 2), test_n=t["n"], test_roi=round(t["roi"], 2),
                         design_clv=round(d["clv"], 2) if d["clv"] is not None else None, test_clv=round(t["clv"], 2) if t["clv"] is not None else None))
    return rows


def closing_value_section(L):
    """16 extra leagues (closing odds only): bet at a book's closing price vs Pinnacle's closing fair price."""
    rows = []
    for path in sorted(glob.glob(os.path.join(SDIR, "extra", "*.csv"))):
        with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
            for r in csv.DictReader(fh):
                if r.get("Res") and r.get("Season"):
                    rows.append(r)
    L += ["", "## Soccer, 15 more leagues (Americas, Scandinavia, Asia, Eastern Europe)", "",
          f"{len(rows):,} matches. These files only have closing odds, so this tests betting at the closing price "
          "when a book beats Pinnacle's closing fair price (the setup in Kaunitz et al.). Design: seasons starting 2012-2019, test: 2020 on."]
    out = {}
    for book, label in (("B365C", "bet365 closing"), ("MaxC", "Best closing price, all books"), ("BFEC", "Betfair exchange closing (before commission)")):
        by = {e: [] for e in (0.0, 0.02, 0.04, 0.06)}
        for r in rows:
            ps = [f(r.get(k)) for k in ("PSCH", "PSCD", "PSCA")]
            bk = [f(r.get(f"{book}{k}")) for k in ("H", "D", "A")]
            if not (all(ps) and all(bk)):
                continue
            fair = no_vig(ps)
            yr = int(r["Season"][:4])
            for i, res in enumerate("HDA"):
                edge = bk[i] * fair[i] - 1
                for e in by:
                    if edge >= e:
                        by[e].append((yr, bk[i], r["Res"] == res, edge))
        out[label] = value_table(L, label, by, lambda yr: yr <= 2019, list(by))
    return out


def tennis_section(L):
    import openpyxl
    matches = []
    for path in sorted(glob.glob(os.path.join(ROOT, "data", "tennis", "*.xlsx"))):
        tour, yr = os.path.basename(path)[:-5].split("_")
        ws = openpyxl.load_workbook(path, read_only=True).active
        it = ws.iter_rows(values_only=True)
        head = [str(h) for h in next(it)]
        for row in it:
            r = dict(zip(head, row))
            if r.get("Comment") not in ("Completed", None):
                continue  # retirements/walkovers settle differently at books
            r["_tour"], r["_yr"] = tour.upper(), int(yr)
            matches.append(r)
    L += ["", "## Tennis (ATP + WTA, 2019-2026)", "",
          f"{len(matches):,} completed matches. Odds are the last pre-match prices. Both players are checked the same way, "
          "so knowing who won can't leak into the pick. Design 2019-2022, test 2023-2026."]
    out = {}
    for book, label in (("B365", "bet365"), ("Max", "Best price, all books")):
        by = {e: [] for e in (0.0, 0.02, 0.04, 0.06, 0.08)}
        for r in matches:
            ps = [f(r.get("PSW")), f(r.get("PSL"))]
            bk = [f(r.get(f"{book}W")), f(r.get(f"{book}L"))]
            if not (all(ps) and all(bk)):
                continue
            fair = no_vig(ps)
            for i, won in ((0, True), (1, False)):
                edge = bk[i] * fair[i] - 1
                for e in by:
                    if edge >= e:
                        by[e].append((r["_yr"], bk[i], won, edge))
        out[label] = value_table(L, label, by, lambda y: y <= 2022, list(by))
    # favourite-longshot at bet365
    L += ["", "### Tennis bias check at bet365 (all years)", "", "| Odds range | Bets | ROI |", "|---|---|---|"]
    bins = [(1.0, 1.3), (1.3, 1.6), (1.6, 2.0), (2.0, 3.0), (3.0, 5.0), (5.0, 100)]
    for lo, hi in bins:
        bl = []
        for r in matches:
            for k, won in (("B365W", True), ("B365L", False)):
                o = f(r.get(k))
                if o and lo <= o < hi:
                    bl.append((None, None, None, o, won, None))
        s = summarize(bl)
        L.append(f"| {lo:.2f}-{hi:.2f} | {s['n']:,} | {s['roi']:+.1f}% |")
    return out


def main():
    L = ["# Sports betting research", ""]
    soccer = soccer_section(L)
    nfl = nfl_section(L)
    extra = closing_value_section(L)
    tennis = tennis_section(L)
    text = "\n".join(L)
    d = os.path.join(ROOT, "reports", "sports")
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "sports_research.md"), "w", encoding="utf-8").write(text)
    json.dump(dict(nfl=nfl, soccer=SOCCER_ROWS, extra=extra, tennis=tennis), open(os.path.join(d, "sports_research.json"), "w"), indent=1)
    print(text)


if __name__ == "__main__":
    main()
