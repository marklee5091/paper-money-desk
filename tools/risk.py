"""Risk dials for the paper desks: crypto and sports, each off or 1-10 (config/risk.json).

Off, or level 5, means the researched default rules. Levels change bet/trade SIZE and how loose the
filters are - they never create an edge. Above 5, settings go beyond what the research tested (marked
'untested' in the app), so results get more volatile.
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "config", "risk.json")
DEFAULT = {"crypto": {"on": False, "level": 5}, "sports": {"on": False, "level": 5}}

#          level:  1     2     3     4     5     6     7     8     9     10
LEVELS = {
    "crypto": {
        "risk_pct":            [0.25, 0.4, 0.6, 0.8, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5],   # % of account lost if a stop is hit
        "max_total_risk_pct":  [2, 3, 4, 5, 6, 7, 8, 10, 12, 15],                       # all open stops together
        "max_position_pct":    [10, 12, 15, 20, 25, 30, 35, 40, 45, 50],                # max % in one coin
        "trade_when_risk_off": [False] * 8 + [True, True],                              # 9-10: breakouts even in risk-off (half size)
        "trend_alloc_pct":     [20, 40, 60, 80, 100, 100, 100, 100, 100, 100],          # Bitcoin trend sleeve, % invested when on
    },
    "sports": {
        "kelly_pct":           [10, 15, 20, 25, 30, 40, 50, 60, 75, 100],               # value bets sized at this % of full Kelly
        "max_bet_pct":         [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10],                      # never more than this % of bankroll on one bet
        "wind_stake_pct":      [0.5, 0.8, 1.2, 1.6, 2.0, 2.5, 3.0, 3.5, 4.0, 5.0],
        "value_edge":          [0.07, 0.06, 0.05, 0.045, 0.04, 0.04, 0.035, 0.035, 0.03, 0.03],
        "value_max_odds":      [3.5, 4.0, 4.5, 5.0, 6.0, 6.0, 6.0, 6.0, 6.0, 6.0],      # 6-10 lost vs the closing price in testing
        "wind_mph":            [17, 16.5, 16, 15.5, 15, 15, 14.5, 14, 13.5, 13],
        "max_daily_risk_pct":  [10, 12, 15, 20, 25, 30, 40, 50, 60, 75],               # max % of bankroll riding at once
        "parlay_stake_pct":    [0, 0, 0.25, 0.4, 0.5, 0.6, 0.75, 1.0, 1.25, 1.5],        # per parlay (0 = no parlays)
        "parlay_max_legs":     [0, 0, 2, 2, 2, 2, 3, 3, 3, 3],
        "parlay_max_odds":     [0, 0, 6, 8, 10, 12, 15, 20, 25, 30],                    # cap on combined odds (no lottery tickets)
    },
}


# Ontario-licensed sportsbook apps (iGaming Ontario). odds = The Odds API key, None = no live odds feed for it.
BOOKS = [
    ("bet365", "bet365", None), ("fanduel", "FanDuel", "fanduel"), ("draftkings", "DraftKings", "draftkings"),
    ("betmgm", "BetMGM", "betmgm"), ("thescore", "theScore Bet", None), ("caesars", "Caesars Sportsbook", "williamhill_us"),
    ("betrivers", "BetRivers", "betrivers"), ("pointsbet", "PointsBet", None), ("betway", "Betway", "betway"),
    ("888sport", "888sport", "sport888"), ("leovegas", "LeoVegas", "leovegas"), ("unibet", "Unibet", "unibet_eu"),
    ("betvictor", "BetVictor", "betvictor"), ("casumo", "Casumo", "casumo"), ("ballybet", "Bally Bet", "ballybet"),
    ("sportsinteraction", "Sports Interaction", None), ("proline", "PROLINE+ (OLG)", None), ("northstar", "NorthStar Bets", None),
    ("bet99", "BET99", None), ("tonybet", "TonyBet", None), ("betano", "Betano", None),
]
BOOK_IDS = [b[0] for b in BOOKS]
# Ontario sites (open the app on a phone that has it). None = site didn't load when checked.
BOOK_LINKS = {
    "fanduel": "https://on.sportsbook.fanduel.ca/", "draftkings": "https://sportsbook.draftkings.com/",
    "betmgm": "https://www.on.betmgm.ca/en/sports", "caesars": "https://sportsbook.caesars.com/ca/on/bet",
    "betrivers": "https://on.betrivers.ca/", "betway": "https://betway.ca/", "888sport": "https://www.888sport.ca/",
    "leovegas": "https://www.leovegas.ca/en-ca/betting", "betvictor": "https://www.betvictor.com/en-on/sports",
    "ballybet": "https://play.ballybet.ca/", "bet365": "https://www.on.bet365.ca/", "thescore": "https://www.thescore.bet/",
    "pointsbet": "https://on.pointsbet.ca/", "sportsinteraction": "https://www.sportsinteraction.com/",
    "proline": "https://www.olg.ca/en/sports/proline.html", "northstar": "https://www.northstarbets.ca/",
    "bet99": "https://bet99.com/en/sports", "tonybet": "https://tonybet.ca/sport", "betano": "https://www.betano.ca/",
}
NAME_TO_ID = {n.lower(): i for i, n, _ in BOOKS}
NAME_TO_ID.update({"caesars": "caesars", "unibet": "unibet"})


def book_link(name):
    return BOOK_LINKS.get(NAME_TO_ID.get((name or "").lower(), ""))


def extras():
    """Money mode (paper/real), real starting bankroll, and chart fresh-start times."""
    try:
        c = json.load(open(PATH, encoding="utf-8"))
    except (OSError, ValueError):
        c = {}
    m, ch = c.get("money") or {}, c.get("charts") or {}
    return {"money": {"mode": "real" if m.get("mode") == "real" else "paper", "real_start": float(m.get("real_start") or 0)},
            "charts": {"crypto_from": ch.get("crypto_from") or None, "stocks_from": ch.get("stocks_from") or None,
                       "sports_from": ch.get("sports_from") or None}}
DEFAULT_BOOKS = ["fanduel", "draftkings", "betmgm", "caesars", "betrivers", "betway", "888sport", "leovegas", "unibet"]


def books():
    """Apps Mark has an account with (ids)."""
    try:
        sel = json.load(open(PATH, encoding="utf-8")).get("books")
    except (OSError, ValueError):
        sel = None
    return [b for b in BOOK_IDS if b in sel] if isinstance(sel, list) else list(DEFAULT_BOOKS)


def odds_books():
    """Odds-service keys for the chosen apps the desk can price."""
    on = set(books())
    return [o for i, _, o in BOOKS if i in on and o]


def load():
    try:
        cfg = json.load(open(PATH, encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    out = {}
    for k, d in DEFAULT.items():
        c = cfg.get(k, {})
        lvl = c.get("level", d["level"])
        out[k] = {"on": bool(c.get("on", d["on"])), "level": min(10, max(1, int(lvl))) if str(lvl).isdigit() else 5}
    return out


def level(kind):
    c = load()[kind]
    return c["level"] if c["on"] else 5


def settings(kind, lvl=None):
    lvl = lvl or level(kind)
    return {k: v[lvl - 1] for k, v in LEVELS[kind].items()}


def apply_crypto(rules):
    s = settings("crypto")
    rules.update(risk_pct=s["risk_pct"], risk_pct_neutral=s["risk_pct"] / 2, max_total_risk_pct=s["max_total_risk_pct"],
                 max_position_pct=s["max_position_pct"], trade_when_risk_off=s["trade_when_risk_off"])
    return s


def apply_sports(rules):
    s = settings("sports")
    rules.update({k: s[k] for k in s})
    return s


def save(cfg):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    clean = {k: {"on": bool(cfg[k]["on"]), "level": min(10, max(1, int(cfg[k]["level"])))} for k in DEFAULT}
    clean["books"] = [b for b in BOOK_IDS if b in cfg.get("books", books())]
    ex = extras()
    clean["money"] = cfg.get("money", ex["money"])
    clean["charts"] = cfg.get("charts", ex["charts"])
    json.dump(clean, open(PATH, "w", encoding="utf-8"), indent=2)
    return clean


def parse_issue(body):
    """Read 'crypto_on: true / crypto_level: 7 / sports_on: ... / sports_level: ...' from a GitHub issue."""
    cfg = load()
    cfg["books"] = books()
    ex = extras()
    cfg["money"], cfg["charts"] = dict(ex["money"]), dict(ex["charts"])
    for line in (body or "").splitlines():
        if ":" not in line:
            continue
        k, v = (x.strip().lower() for x in line.split(":", 1))
        if k == "money_mode" and v in ("paper", "real"):
            cfg["money"]["mode"] = v
        elif k == "real_start":
            try:
                cfg["money"]["real_start"] = max(0.0, min(1e6, round(float(v.replace("$", "").replace(",", "")), 2)))
            except ValueError:
                pass
        elif k in ("crypto_chart_from", "stocks_chart_from", "sports_chart_from"):
            import datetime as _dt
            key = k.replace("_chart", "")
            if v in ("", "none", "all"):
                cfg["charts"][key] = None
            else:
                try:
                    cfg["charts"][key] = _dt.datetime.fromisoformat(v.upper().replace("Z", "+00:00")).isoformat()
                except ValueError:
                    pass
        if k == "books":
            cfg["books"] = [b for b in BOOK_IDS if b in {x.strip() for x in v.split(",")}]
        for kind in ("crypto", "sports"):
            if k == f"{kind}_on":
                cfg[kind]["on"] = v in ("true", "yes", "on", "1")
            elif k == f"{kind}_level" and v.isdigit() and 1 <= int(v) <= 10:
                cfg[kind]["level"] = int(v)
    return cfg


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "from-issue":
        new = save(parse_issue(os.environ.get("ISSUE_BODY", "")))
        print(json.dumps(new))
    else:
        print(json.dumps(load()), settings("crypto"), settings("sports"))
