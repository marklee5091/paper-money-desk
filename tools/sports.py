"""Paper sports betting desk. Fake money only - never connects to a sportsbook.

Strategies (only ones that held up on unseen seasons in tools/research_sports.py):
  1. NFL wind unders  - bet the Under when the forecast wind at kickoff is 15+ mph at an open-air
                        stadium. Research: +10.1% ROI 2006-15, +8.0% ROI 2016-25 (204 test bets).
                        Data: ESPN scoreboard (DraftKings totals) + Open-Meteo forecasts. No keys.
  2. Value vs Pinnacle - NFL, NBA, NHL, MLB and 5 soccer leagues: bet at the best Ontario sportsbook
                        price when it beats Pinnacle's no-margin price by 4%+, odds 3.0 or shorter.
                        Research: thin edge (soccer +0.4% to +2.8% on unseen seasons); judged live by
                        closing-line value. Needs ODDS_API_KEY in trading/.env (The Odds API). Dormant until then.

State: state/sports.json.  Run via: python tools/run.py tools/sports.py <init|daily|status>
"""
import argparse
import datetime as dt
import json
import math
import os
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "state", "sports.json")
REPORTS = os.path.join(ROOT, "reports")

RULES = {
    "wind_mph": 15.0,             # research threshold (nflverse game wind)
    "wind_stake_pct": 2.0,        # ~quarter Kelly for a ~8% edge at -110
    "bet_window_h": 48,           # only bet once kickoff is within 48h (forecast is reliable)
    "value_edge": 0.04,           # bet when the best Ontario price beats Pinnacle's fair price by 4%+
    "value_max_odds": 6.0,        # value bets at 3.0-6.0 made money in both periods; longer odds were a coin flip
    "min_credits": 40,
    "props_min_credits": 2000,    # player props only run on a paid odds plan (free plan has 500/month)
    "props_max_events": 8,        # games per run; each costs ~4 credits (one per prop market)            # stop calling the odds service when this few monthly credits remain
    "value_max_edge": 0.10,
    "value_max_margin": 0.05,
    "daily_target": 10,           # Mark wants about 10 bets a day: below this, edges down to edge_floor are taken
    "edge_floor": 0.02,     # skip games where Pinnacle's own margin is over 5% (thin market, less trustworthy price)
    "pin_fresh_min": 30,          # Pinnacle's price must have updated in the last 30 minutes
    "close_window_min": 75,       # re-read Pinnacle's price this close to kickoff to measure closing line value       # bigger "edges" are almost always stale or mismatched prices
    "kelly_pct": 30,              # value bets: this % of the Kelly stake (full Kelly overbets when edges are estimates)
    "max_bet_pct": 3.0,
    "rescan_h": 3,                # look at each league again after this many hours (odds credits are paced per day)
    "max_daily_risk_pct": 10.0,   # never stake more than 10% of bankroll on one day's bets
    "default_american": -110,
}
COVERED = {"SoFi Stadium", "Allegiant Stadium", "AT&T Stadium", "NRG Stadium", "Lucas Oil Stadium",
           "Caesars Superdome", "Mercedes-Benz Stadium", "U.S. Bank Stadium", "Ford Field", "State Farm Stadium"}
UA = {"User-Agent": "Mozilla/5.0 (paper-sports-desk)"}


def now():
    return dt.datetime.now(dt.timezone.utc)


def get_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def env_key(name):
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if line.strip().startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"')
    return os.environ.get(name)


def american_to_decimal(a):
    a = float(a)
    return 1 + (a / 100 if a > 0 else 100 / -a)


def load():
    if not os.path.exists(STATE):
        sys.exit("No sports portfolio yet. Run: python tools/run.py tools/sports.py init")
    return json.load(open(STATE, encoding="utf-8"))


def _enrich(p):
    """For each new open bet: its stake as % of bankroll (to scale a real bet) and the lowest odds still worth taking."""
    bank = bankroll(p)
    for b in p["bets"]:
        if b["status"] != "open" or "stake_pct" in b:
            continue
        b["stake_pct"] = round(b["stake"] / bank * 100, 3) if bank > 0 else None
        if b.get("fair_prob"):
            b["min_odds"] = round(math.ceil((1 + edge_needed(p)) / b["fair_prob"] * 100) / 100, 2)
        elif b.get("odds_decimal"):
            b["min_odds"] = round(b["odds_decimal"] * 0.97, 2)  # wind unders: within ~3% of the price taken


def save(p):
    _enrich(p)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + ".tmp"
    json.dump(p, open(tmp, "w", encoding="utf-8"), indent=2)
    os.replace(tmp, STATE)


def bankroll(p):
    return p["start"] + sum(b["pnl"] for b in p["bets"] if b["status"] == "settled")


def kelly_stake(p, price, edge):
    """Bet more when the edge is bigger and the odds shorter: Kelly = edge / (odds - 1), scaled down by the risk level.
    Shrinks to fit the bankroll-riding limit. Returns 0 when there is no room."""
    bank = bankroll(p)
    want = bank * RULES["kelly_pct"] / 100 * edge / (price - 1)
    stake = min(want, bank * RULES["max_bet_pct"] / 100, bank * RULES["max_daily_risk_pct"] / 100 - open_stake(p))
    return round(stake, 2) if stake >= 1 else 0.0


def open_stake(p):
    return sum(b["stake"] for b in p["bets"] if b["status"] == "open")


# ---------------------------------------------------------------- NFL wind unders
_geo = {}


def geocode(city, state):
    key = f"{city},{state}"
    if key not in _geo:
        q = urllib.parse.urlencode({"name": city, "count": 10, "country_code": "US"})
        res = get_json(f"https://geocoding-api.open-meteo.com/v1/search?{q}").get("results") or []
        pick = next((r for r in res if state and r.get("admin1", "").lower().startswith(state.lower()[:4])), res[0] if res else None)
        _geo[key] = (pick["latitude"], pick["longitude"]) if pick else None
    return _geo[key]


STATES = {"AZ": "Arizona", "CA": "California", "CO": "Colorado", "FL": "Florida", "GA": "Georgia", "IL": "Illinois",
          "IN": "Indiana", "LA": "Louisiana", "MA": "Massachusetts", "MD": "Maryland", "MI": "Michigan", "MN": "Minnesota",
          "MO": "Missouri", "NC": "North Carolina", "NJ": "New Jersey", "NV": "Nevada", "NY": "New York", "OH": "Ohio",
          "PA": "Pennsylvania", "TN": "Tennessee", "TX": "Texas", "WA": "Washington", "WI": "Wisconsin", "DC": "District of Columbia"}


def game_wind(lat, lon, kickoff):
    """Average forecast wind (mph) over the 3 game hours, plus max gust."""
    q = urllib.parse.urlencode({"latitude": lat, "longitude": lon, "hourly": "wind_speed_10m,wind_gusts_10m",
                                "wind_speed_unit": "mph", "timezone": "UTC", "forecast_days": 7})
    h = get_json(f"https://api.open-meteo.com/v1/forecast?{q}")["hourly"]
    start = kickoff.replace(minute=0, second=0, microsecond=0)
    hours = [(start + dt.timedelta(hours=i)).strftime("%Y-%m-%dT%H:00") for i in range(3)]
    idx = [h["time"].index(t) for t in hours if t in h["time"]]
    if not idx:
        return None, None
    return sum(h["wind_speed_10m"][i] for i in idx) / len(idx), max(h["wind_gusts_10m"][i] for i in idx)


def nfl_events():
    return get_json("https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard").get("events", [])


def nfl_scan(p, log):
    placed = 0
    for e in nfl_events():
        c = e["competitions"][0]
        if c["status"]["type"]["name"] != "STATUS_SCHEDULED":
            continue
        kickoff = dt.datetime.fromisoformat(e["date"].replace("Z", "+00:00"))
        hrs = (kickoff - now()).total_seconds() / 3600
        venue = c.get("venue", {})
        odds = (c.get("odds") or [{}])[0]
        line = odds.get("overUnder")
        bet_id = f"nfl-{e['id']}-under"
        existing = next((b for b in p["bets"] if b["id"] == bet_id), None)
        if existing and existing["status"] == "open" and line is not None:
            existing["closing_line"] = float(line)  # keep updating until kickoff -> last value = closing
        if venue.get("indoor") or venue.get("fullName") in COVERED or line is None:
            continue
        addr = venue.get("address", {})
        ll = geocode(addr.get("city", ""), STATES.get(addr.get("state", ""), addr.get("state", "")))
        if not ll:
            continue
        wind, gust = game_wind(*ll, kickoff)
        status = f"{e['shortName']} at {venue.get('fullName')}: total {line}, forecast wind {wind:.0f} mph (gusts {gust:.0f})" if wind is not None else None
        if status:
            p.setdefault("watch", {})[bet_id] = dict(game=e["shortName"], kickoff=e["date"], venue=venue.get("fullName"),
                                                       total=float(line), wind=round(wind, 1), gust=round(gust, 1),
                                                       hours_to_kickoff=round(hrs, 1), checked=now().isoformat())
        if existing or wind is None or not (0 < hrs <= RULES["bet_window_h"]) or wind < RULES["wind_mph"]:
            continue
        stake = round(bankroll(p) * RULES["wind_stake_pct"] / 100, 2)
        if open_stake(p) + stake > bankroll(p) * RULES["max_daily_risk_pct"] / 100:
            log.append(f"Skipped {e['shortName']} under: daily risk limit.")
            continue
        price = odds.get("underOdds") or RULES["default_american"]
        p["bets"].append(dict(
            id=bet_id, sport="NFL", strategy="Wind under", event_id=e["id"], game=e["shortName"],
            kickoff=e["date"], pick=f"Under {line}", line=float(line), closing_line=float(line),
            odds_american=price, odds_decimal=round(american_to_decimal(price), 4), book=odds.get("provider", {}).get("name", "DraftKings"),
            stake=stake, placed=now().isoformat(), risk_level=RULES.get("_level", 5), status="open", result="", pnl=0.0,
            why=f"Forecast wind {wind:.0f} mph (gusts {gust:.0f}) at open-air {venue.get('fullName')}. "
                f"Strong wind cuts passing and kicking; unders in 15+ mph wind won 55.9% from 2016-25 (+8% ROI)."))
        placed += 1
        log.append(f"PAPER BET: {e['shortName']} Under {line} at {price}, ${stake:.2f}. Wind {wind:.0f} mph.")
    return placed


def nfl_settle(p, log):
    for b in [b for b in p["bets"] if b["status"] == "open" and b["sport"] == "NFL"]:
        if dt.datetime.fromisoformat(b["kickoff"].replace("Z", "+00:00")) > now():
            continue
        s = get_json(f"https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event={b['event_id']}")
        comp = s["header"]["competitions"][0]
        if not comp["status"]["type"].get("completed"):
            continue
        total = sum(float(t["score"]) for t in comp["competitors"])
        sc = {t.get("homeAway"): float(t["score"]) for t in comp["competitors"]}
        b["final"] = dict(home=sc.get("home"), away=sc.get("away"))
        settle(b, total < b["line"], total == b["line"], f"Final total {total:.0f}")
        log.append(f"SETTLED {b['game']} {b['pick']}: {b['result']} ({b['pnl']:+.2f})")


def settle(b, won, push, note):
    b["status"] = "settled"
    b["settled"] = now().isoformat()
    if push:
        b["result"], b["pnl"] = "Push", 0.0
    elif won:
        b["result"], b["pnl"] = "Won", round(b["stake"] * (b["odds_decimal"] - 1), 2)
    else:
        b["result"], b["pnl"] = "Lost", -b["stake"]
    b["result_note"] = note


# ---------------------------------------------------------------- value bets vs Pinnacle, all sports (needs ODDS_API_KEY)
# Ontario-licensed books the odds service covers (keys it doesn't know are simply absent from answers).
import risk as _RISK
ONTARIO_BOOKS = _RISK.odds_books()  # only the apps Mark has an account with (Settings in the app)
# odds-service sport key -> (label, ESPN scoreboard path used for settling)
VALUE_SPORTS = {
    "icehockey_nhl": ("NHL", "hockey/nhl"), "basketball_nba": ("NBA", "basketball/nba"),
    "americanfootball_nfl": ("NFL", "football/nfl"), "baseball_mlb": ("MLB", "baseball/mlb"),
    "soccer_epl": ("Premier League", "soccer/eng.1"), "soccer_efl_champ": ("Championship", "soccer/eng.2"),
    "soccer_germany_bundesliga": ("Bundesliga", "soccer/ger.1"), "soccer_spain_la_liga": ("La Liga", "soccer/esp.1"),
    "soccer_italy_serie_a": ("Serie A", "soccer/ita.1"),
    "soccer_france_ligue_one": ("Ligue 1", "soccer/fra.1"), "soccer_netherlands_eredivisie": ("Eredivisie", "soccer/ned.1"),
    "soccer_portugal_primeira_liga": ("Primeira Liga", "soccer/por.1"),
    "soccer_uefa_champs_league": ("Champions League", "soccer/uefa.champions"),
    "basketball_ncaab": ("College basketball", "basketball/mens-college-basketball"),
    # worldwide (each costs 1 odds credit per look; leagues with the soonest games go first)
    "basketball_wncaab": ("Women's college basketball", "basketball/womens-college-basketball"),
    "basketball_wnba": ("WNBA", "basketball/wnba"),
    "americanfootball_ncaaf": ("College football", "football/college-football"),
    "americanfootball_cfl": ("CFL", "football/cfl"),
    "soccer_england_league1": ("League One", "soccer/eng.3"), "soccer_england_league2": ("League Two", "soccer/eng.4"),
    "soccer_fa_cup": ("FA Cup", "soccer/eng.fa"), "soccer_england_efl_cup": ("League Cup", "soccer/eng.league_cup"),
    "soccer_spl": ("Scottish Premiership", "soccer/sco.1"),
    "soccer_germany_bundesliga2": ("2. Bundesliga", "soccer/ger.2"), "soccer_germany_dfb_pokal": ("German Cup", "soccer/ger.dfb_pokal"),
    "soccer_spain_segunda_division": ("La Liga 2", "soccer/esp.2"), "soccer_spain_copa_del_rey": ("Copa del Rey", "soccer/esp.copa_del_rey"),
    "soccer_italy_serie_b": ("Serie B", "soccer/ita.2"), "soccer_italy_coppa_italia": ("Coppa Italia", "soccer/ita.coppa_italia"),
    "soccer_france_ligue_two": ("Ligue 2", "soccer/fra.2"), "soccer_france_coupe_de_france": ("Coupe de France", "soccer/fra.coupe_de_france"),
    "soccer_belgium_first_div": ("Belgian Pro League", "soccer/bel.1"), "soccer_turkey_super_league": ("Turkish Super Lig", "soccer/tur.1"),
    "soccer_greece_super_league": ("Greek Super League", "soccer/gre.1"), "soccer_austria_bundesliga": ("Austrian Bundesliga", "soccer/aut.1"),
    "soccer_switzerland_superleague": ("Swiss Super League", "soccer/sui.1"), "soccer_denmark_superliga": ("Danish Superliga", "soccer/den.1"),
    "soccer_sweden_allsvenskan": ("Allsvenskan", "soccer/swe.1"), "soccer_norway_eliteserien": ("Eliteserien", "soccer/nor.1"),
    "soccer_uefa_europa_league": ("Europa League", "soccer/uefa.europa"),
    "soccer_uefa_europa_conference_league": ("Conference League", "soccer/uefa.europa.conf"),
    "soccer_conmebol_copa_libertadores": ("Copa Libertadores", "soccer/conmebol.libertadores"),
    "soccer_conmebol_copa_sudamericana": ("Copa Sudamericana", "soccer/conmebol.sudamericana"),
    "soccer_brazil_campeonato": ("Brasileirao", "soccer/bra.1"), "soccer_argentina_primera_division": ("Argentine Primera", "soccer/arg.1"),
    "soccer_mexico_ligamx": ("Liga MX", "soccer/mex.1"), "soccer_usa_mls": ("MLS", "soccer/usa.1"),
    "soccer_japan_j_league": ("J.League", "soccer/jpn.1"), "soccer_australia_aleague": ("A-League", "soccer/aus.1"),
    "soccer_saudi_arabia_pro_league": ("Saudi Pro League", "soccer/ksa.1"), "soccer_china_superleague": ("Chinese Super League", "soccer/chn.1"),
}
BOOK_NAMES = {"betvictor": "BetVictor", "casumo": "Casumo", "ballybet": "Bally Bet", "draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM", "betrivers": "BetRivers",
              "williamhill_us": "Caesars", "betway": "Betway", "sport888": "888sport", "unibet_eu": "Unibet", "leovegas": "LeoVegas"}


def odds_get(path, key, **params):
    q = urllib.parse.urlencode({"apiKey": key, **params})
    req = urllib.request.Request(f"https://api.the-odds-api.com/v4/{path}?{q}", headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r), r.headers.get("x-requests-remaining")


def fair_probs(book_prices):
    """Pinnacle's price with its margin removed by the power method: fair p = (1/odds)^k, k chosen so they sum to 1.
    Simple division gives longshots too high a chance (the favourite-longshot bias); on 53,000 soccer matches the
    power method raised closing line value in both the design and the unseen test seasons (reports/sports/pro_methods.md)."""
    inv = {k: 1 / v for k, v in book_prices.items() if v and v > 1}
    if sum(inv.values()) <= 1:
        tot = sum(inv.values())
        return {k: v / tot for k, v in inv.items()}
    lo, hi = 1.0, 3.0
    for _ in range(60):
        k = (lo + hi) / 2
        if sum(x ** k for x in inv.values()) > 1:
            lo = k
        else:
            hi = k
    raw = {o: x ** ((lo + hi) / 2) for o, x in inv.items()}
    tot = sum(raw.values())
    return {o: v / tot for o, v in raw.items()}


def margin(book_prices):
    return sum(1 / v for v in book_prices.values() if v and v > 1) - 1


def book_use(p, days=14):
    """How many bets each sportsbook got lately (spread real bets around so no account looks like a sharp)."""
    cut = (now() - dt.timedelta(days=days)).isoformat()
    use = {}
    for b in p["bets"]:
        if b.get("placed", "") >= cut:
            use[b.get("book")] = use.get(b.get("book"), 0) + 1
    return use


def bets_today(p):
    """Value bets placed today (Toronto date), including ones Mark said yes to in the app."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/Toronto")
    except Exception:
        tz = dt.timezone(dt.timedelta(hours=-5))
    today = now().astimezone(tz).date()
    return sum(1 for b in p["bets"] if b.get("strategy") == "Value vs Pinnacle" and b.get("placed")
               and dt.datetime.fromisoformat(b["placed"]).astimezone(tz).date() == today)


def edge_needed(p):
    """The level's minimum edge, raised automatically if the desk's bets stop beating the closing price.
    Until the day's target (10 bets) is reached, edges down to 2% are taken: in testing 2%+ edges still beat the
    closing price (smaller edge, so Kelly makes the stake smaller). Never below 2%, never a bet without an edge."""
    bump = (p.get("audit") or {}).get("bump", 0)
    base = RULES["value_edge"] + bump
    if bets_today(p) < RULES["daily_target"]:
        return min(base, RULES["edge_floor"] + bump)
    return base


def audit(p, log):
    """Pros judge themselves by closing line value, not wins. After 30+ bets with a real closing price:
    average CLV below 0 -> demand 1 point more edge; below -2% -> 2 points. Back to normal once it recovers."""
    done = [b for b in p["bets"] if b["status"] == "settled" and b.get("strategy") == "Value vs Pinnacle"
            and b.get("close_at") and b.get("clv") is not None]
    done = done[-100:]
    a = dict(n=len(done), avg_clv=round(sum(b["clv"] for b in done) / len(done) * 100, 2) if done else None,
             beat=round(sum(1 for b in done if b["clv"] > 0) / len(done) * 100, 1) if done else None, bump=0)
    if len(done) >= 30:
        a["bump"] = 0.02 if a["avg_clv"] < -2 else 0.01 if a["avg_clv"] < 0 else 0
    old = (p.get("audit") or {}).get("bump", 0)
    if a["bump"] != old:
        log.append(f"Self-check: last {a['n']} bets averaged {a['avg_clv']:+.2f}% vs the closing price, so the desk now needs "
                   f"{(RULES['value_edge'] + a['bump']) * 100:.1f}% edge to bet.")
    p["audit"] = a


def closing_check(p, log, key):
    """Shortly before kickoff, read Pinnacle's price again (Pinnacle only: 1 credit per league) so every bet gets
    a true closing line value - the measure that shows skill long before wins and losses do."""
    left = p.get("odds_credits_left")
    if left is not None and str(left).isdigit() and int(left) < 15:
        return
    due = {}
    for b in p["bets"]:
        if b["status"] != "open" or b.get("strategy") != "Value vs Pinnacle" or not b.get("sport_key"):
            continue
        mins = (dt.datetime.fromisoformat(b["kickoff"].replace("Z", "+00:00")) - now()).total_seconds() / 60
        last = b.get("close_at")
        if 0 < mins <= RULES["close_window_min"] and not (last and now() - dt.datetime.fromisoformat(last) < dt.timedelta(minutes=25)):
            due.setdefault(b["sport_key"], []).append(b)
    for sport, bl in due.items():
        try:
            events, remaining = odds_get(f"sports/{sport}/odds", key, markets="h2h", oddsFormat="decimal", bookmakers="pinnacle",
                                         eventIds=",".join(sorted({b["odds_event"] for b in bl})))
        except Exception as ex:
            log.append(f"Closing price check failed for {VALUE_SPORTS.get(sport, (sport,))[0]}: {ex}")
            continue
        p["odds_credits_left"] = remaining
        for ev in events:
            pin = next(({o["name"]: o["price"] for m in bk["markets"] if m["key"] == "h2h" for o in m["outcomes"]}
                        for bk in ev.get("bookmakers", []) if bk["key"] == "pinnacle"), None)
            if not pin:
                continue
            fair = fair_probs(pin)
            for b in bl:
                if b["odds_event"] == ev["id"] and b["pick"] in fair:
                    b["close_fair"], b["close_at"] = round(fair[b["pick"]], 4), now().isoformat(timespec="seconds")
                    log.append(f"Closing check: {b['pick']} {b['odds_decimal']:.2f} vs fair {1 / fair[b['pick']]:.2f} now "
                               f"({b['odds_decimal'] * fair[b['pick']] * 100 - 100:+.1f}%)")


def value_scan(p, log, key):
    placed = 0
    try:
        listing, _ = odds_get("sports", key)  # listing sports costs no credits
        active = {x["key"] for x in listing if x.get("active")}
    except Exception as ex:
        log.append(f"Odds service unavailable: {ex}")
        return 0
    if not ONTARIO_BOOKS:
        log.append("No value bets: none of your chosen sportsbook apps has a live odds feed. Pick at least one in Settings.")
        return 0
    for sport in pick_sports(p, log, key, [s for s in VALUE_SPORTS if s in active]):
        label = VALUE_SPORTS[sport][0]
        left = p.get("odds_credits_left")
        if left is not None and str(left).isdigit() and int(left) < RULES["min_credits"]:
            log.append(f"Odds credits low ({left} left this month): skipped the rest of today's value scan.")
            break
        try:
            events, remaining = odds_get(f"sports/{sport}/odds", key, markets="h2h", oddsFormat="decimal",
                                         bookmakers=",".join(["pinnacle"] + ONTARIO_BOOKS))
        except Exception as ex:
            log.append(f"{label} odds failed: {ex}")
            continue
        p["odds_credits_left"] = remaining
        p.setdefault("scanned", {})[sport] = now().isoformat()
        use = book_use(p)
        need = edge_needed(p)
        for ev in events:
            ko = dt.datetime.fromisoformat(ev["commence_time"].replace("Z", "+00:00"))
            pin_upd = next((bk.get("last_update") for bk in ev.get("bookmakers", []) if bk["key"] == "pinnacle"), None)
            books = {bk["key"]: {o["name"]: o["price"] for m in bk["markets"] if m["key"] == "h2h" for o in m["outcomes"]}
                     for bk in ev.get("bookmakers", [])}
            pin = books.get("pinnacle")
            if not pin or len(pin) < 2:
                continue
            fair = fair_probs(pin)
            game = f"{ev['away_team']} @ {ev['home_team']}"
            # keep each open bet's latest fair price current until kickoff (closing-line value)
            for b in p["bets"]:
                if b["status"] == "open" and b.get("odds_event") == ev["id"] and ko > now() and b["pick"] in fair:
                    b["close_fair"] = round(fair[b["pick"]], 4)
            if not (0 < (ko - now()).total_seconds() / 3600 <= 36):
                continue
            if margin(pin) > RULES["value_max_margin"]:
                continue  # thin market: Pinnacle itself isn't sure
            if pin_upd and now() - dt.datetime.fromisoformat(pin_upd.replace("Z", "+00:00")) > dt.timedelta(minutes=RULES["pin_fresh_min"]):
                continue  # Pinnacle's price is stale, so the "fair" price may be out of date
            # Only compare books offering exactly Pinnacle's outcomes (a 3-way "regulation" hockey market
            # with a Draw is a different bet from Pinnacle's 2-way moneyline) with a sane margin (0-15%).
            comparable = [bk for bk in ONTARIO_BOOKS if bk in books and set(books[bk]) == set(pin)
                          and 1.0 <= sum(1 / v for v in books[bk].values() if v > 1) <= 1.15]
            if any(x.get("odds_event") == ev["id"] for x in p["bets"]):
                continue  # one bet per game, never both sides
            best = None
            for outcome, prob in fair.items():
                offers = [(books[bk][outcome], bk) for bk in comparable]
                if not offers:
                    continue
                top = max(offers)[0]
                # same price (within 1%) at several apps: use the one that got the fewest bets lately
                price, bk = min((o for o in offers if o[0] >= top * 0.99), key=lambda o: (use.get(BOOK_NAMES.get(o[1], o[1]), 0), -o[0]))
                edge = price * prob - 1
                if edge > RULES["value_max_edge"]:
                    log.append(f"Ignored {game} {outcome} at {price:.2f} ({BOOK_NAMES.get(bk, bk)}): {edge * 100:.0f}% edge is too big to be real (stale or wrong price).")
                    continue
                if edge < edge_needed(p) or price > RULES["value_max_odds"]:
                    continue
                if best is None or edge > best[3]:
                    best = (outcome, prob, (price, bk), edge)
            if best is None:
                continue
            outcome, prob, (price, bk), edge = best
            for _ in [0]:
                bet_id = f"val-{ev['id']}-{outcome}"
                if any(x["id"] == bet_id for x in p["bets"]):
                    continue
                stake = kelly_stake(p, price, edge)
                if not stake:
                    log.append(f"Skipped {game} {outcome}: bankroll-riding limit reached.")
                    continue
                name = BOOK_NAMES.get(bk, bk)
                p["bets"].append(dict(
                    id=bet_id, sport=label, strategy="Value vs Pinnacle", odds_event=ev["id"], sport_key=sport,
                    home=ev["home_team"], away=ev["away_team"], game=game, kickoff=ev["commence_time"], pick=outcome,
                    line=None, closing_line=None, odds_american=None, odds_decimal=price, book=name,
                    stake=stake, placed=now().isoformat(), risk_level=RULES.get("_level", 5), status="open", result="", pnl=0.0,
                    fair_prob=round(prob, 4), close_fair=round(prob, 4),
                    why=f"{name} pays {price:.2f}; Pinnacle's fair price is {1 / prob:.2f} "
                        f"({prob * 100:.0f}% chance, margin removed the way pros do it), a {edge * 100:.1f}% edge. Stake sized to the edge "
                        f"({RULES['kelly_pct']:.0f}% Kelly)."))
                placed += 1
                use[name] = use.get(name, 0) + 1
                log.append(f"PAPER BET: {label} {game} - {outcome} at {price:.2f} ({name}), ${stake:.2f}, edge {edge * 100:.1f}%")
    return placed


NL = chr(10)
FORCE_ALL = False  # "Find bets now": look at every league with games soon, not just today's paced share


def pick_sports(p, log, key, sports):
    """Which leagues to price this run. Odds credits are spread evenly over the rest of the month; leagues with
    the soonest unbet games go first, and each league waits rescan_h hours between looks. Listing games is free."""
    import calendar
    today = now().date()
    left = p.get("odds_credits_left")
    left = int(left) if left is not None and str(left).isdigit() else None
    cd = p.get("credits_day") or {}
    if cd.get("date") != today.isoformat() or left is None or left > (cd.get("start") or 0):
        days = calendar.monthrange(today.year, today.month)[1] - today.day + 1
        cd = dict(date=today.isoformat(), start=left, budget=3 if left is None else max(0, (left - RULES["min_credits"]) // days))
        p["credits_day"] = cd
    room = cd["budget"] - ((cd["start"] - left) if left is not None and cd.get("start") is not None else 0)
    if FORCE_ALL:
        room = (left - RULES["min_credits"]) if left is not None else len(sports)
    if room <= 0:
        log.append(f"Odds budget for today is used ({cd['budget']} credits/day keeps the free plan going all month). More bets tomorrow.")
        return []
    have = {b.get("odds_event") for b in p["bets"]}
    queue = []
    for s in sports:
        last = p.get("scanned", {}).get(s)
        if last and now() - dt.datetime.fromisoformat(last) < (dt.timedelta(minutes=5) if FORCE_ALL else dt.timedelta(hours=RULES["rescan_h"])):
            continue
        try:
            evs, _ = odds_get(f"sports/{s}/events", key)  # free
        except Exception:
            continue
        soon = [dt.datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) for e in evs if e["id"] not in have]
        soon = [k for k in soon if 0 < (k - now()).total_seconds() / 3600 <= 36]
        if soon:
            queue.append((min(soon), s))
    queue.sort()
    per = -(-(len(ONTARIO_BOOKS) + 1) // 10)  # odds service: 1 credit per 10 bookmakers per league
    return [s for _, s in queue[:max(0, room // per)]]


def _norm(name):
    n = "".join(ch for ch in name.lower().replace("&", "and") if ch.isalnum())
    for junk in ("afc", "fc", "cf"):
        n = n.replace(junk, "")
    return n


SKIP_WORDS = {"st", "state", "the", "university", "univ", "fc", "afc", "cf", "sc"}


def _words(name):
    w = ["".join(ch for ch in x if ch.isalnum()) for x in name.lower().replace("&", " and ").replace(".", " ").split()]
    return [x for x in w if x and x not in SKIP_WORDS]


def same_team(ours, espn):
    """The odds service and ESPN spell teams differently ("Nicholls St Colonels" vs "Nicholls Colonels")."""
    a, b = _norm(ours), _norm(espn)
    if a and b and (a in b or b in a):
        return True
    wa, wb = _words(ours), _words(espn)
    return len(wa) >= 2 and len(wb) >= 2 and wa[0] == wb[0] and wa[-1] == wb[-1]


def espn_queries(path):
    """College basketball needs Division I (groups=50); college football needs FBS (default) and FCS (groups=81)."""
    if path.startswith("basketball/") and "college" in path:
        return ["&groups=50&limit=400"]
    if path == "football/college-football":
        return ["&limit=400", "&groups=81&limit=400"]
    return [""]


def value_settle(p, log):
    """Settle value bets from ESPN final scores (free, saves odds-service credits)."""
    pending = [b for b in p["bets"] if b["status"] == "open" and b.get("strategy") == "Value vs Pinnacle"
               and dt.datetime.fromisoformat(b["kickoff"].replace("Z", "+00:00")) < now() - dt.timedelta(minutes=90)]
    cache = {}
    for b in pending:
        path = VALUE_SPORTS[b["sport_key"]][1]
        ko = dt.datetime.fromisoformat(b["kickoff"].replace("Z", "+00:00"))
        h, a = _norm(b["home"]), _norm(b["away"])
        found = None
        for d in sorted({(ko - dt.timedelta(hours=8)).strftime("%Y%m%d"), ko.strftime("%Y%m%d")}):
            if (path, d) not in cache:
                cache[(path, d)] = []
                for q in espn_queries(path):
                    try:
                        cache[(path, d)] += get_json(f"https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard?dates={d}{q}").get("events", [])
                    except Exception:
                        pass
            for e in cache[(path, d)]:
                comps = e["competitions"][0]["competitors"]

                def match(name):
                    return next((c for c in comps if c["team"].get("displayName") and same_team(name, c["team"]["displayName"])), None)
                hc, ac = match(b["home"]), match(b["away"])
                if hc and ac and hc is not ac:
                    found = (e, hc, ac)
                    break
            if found:
                break
        if not found or not found[0]["competitions"][0]["status"]["type"].get("completed"):
            continue
        e, hc, ac = found
        hs, as_ = float(hc["score"]), float(ac["score"])
        st_name = found[0]["competitions"][0]["status"]["type"].get("name", "")
        # match-result bets settle on 90 minutes: a cup game decided in extra time or on penalties was a draw
        winner = "Draw" if hs == as_ or "AET" in st_name or "PEN" in st_name else (b["home"] if hs > as_ else b["away"])
        b["final"] = dict(home=hs, away=as_)
        settle(b, b["pick"] == winner, False, f"{b['home']} {hs:.0f}-{as_:.0f} {b['away']}")
        b["clv"] = round(b["odds_decimal"] * b.get("close_fair", b["fair_prob"]) - 1, 4)
        log.append(f"SETTLED {b['game']} {b['pick']}: {b['result']} ({b['pnl']:+.2f})")


# ---------------------------------------------------------------- parlays of value legs (same book, different games)
def build_parlays(p, log):
    """Combine today's open value bets into parlays. Only legs at the SAME sportsbook (a parlay can't mix
    books), from different games, each with its own edge vs Pinnacle. Edges multiply: 2 legs at +4% = ~+8%."""
    max_legs, stake_pct = int(RULES.get("parlay_max_legs", 0)), RULES.get("parlay_stake_pct", 0)
    if max_legs < 2 or stake_pct <= 0:
        return 0
    today = now().strftime("%Y-%m-%d")
    legs = [b for b in p["bets"] if b["status"] == "open" and b.get("strategy") == "Value vs Pinnacle"
            and b["placed"][:10] == today and dt.datetime.fromisoformat(b["kickoff"].replace("Z", "+00:00")) > now()]
    used = {lid for x in p["bets"] if x.get("strategy") == "Value parlay" for lid in x.get("legs", [])}
    by_book = {}
    for b in legs:
        if b["id"] not in used:
            by_book.setdefault(b["book"], []).append(b)
    placed = 0
    for book, bl in by_book.items():
        uniq = {}
        for b in sorted(bl, key=lambda x: -x["fair_prob"]):  # most likely legs first
            uniq.setdefault(b["odds_event"], b)  # one leg per game
        pick, odds, prob = [], 1.0, 1.0
        for b in uniq.values():
            if len(pick) < max_legs and odds * b["odds_decimal"] <= RULES.get("parlay_max_odds", 15):
                pick.append(b); odds *= b["odds_decimal"]; prob *= b["fair_prob"]
        if len(pick) < 2:
            continue
        edge = odds * prob - 1
        stake = round(bankroll(p) * stake_pct / 100, 2)
        if open_stake(p) + stake > bankroll(p) * RULES["max_daily_risk_pct"] / 100:
            log.append(f"Skipped {book} parlay: risk limit.")
            continue
        names = " + ".join(f"{b['pick']}" for b in pick)
        p["bets"].append(dict(
            id=f"par-{today}-{book}-{len(pick)}-{pick[0]['odds_event'][:8]}", sport="Parlay", strategy="Value parlay",
            legs=[b["id"] for b in pick], game=f"{len(pick)}-leg parlay", kickoff=max(b["kickoff"] for b in pick),
            pick=names, line=None, closing_line=None, odds_american=None, odds_decimal=round(odds, 3), book=book,
            stake=stake, placed=now().isoformat(), risk_level=RULES.get("_level", 5), status="open", result="", pnl=0.0,
            fair_prob=round(prob, 4), close_fair=round(prob, 4),
            why=f"{len(pick)} value legs at {book}, each paying more than Pinnacle's fair price: " +
                "; ".join(f"{b['pick']} ({b['game']}) {b['odds_decimal']:.2f}" for b in pick) +
                f". Combined edge {edge * 100:.1f}%. Wins only if every leg wins."))
        placed += 1
        log.append(f"PAPER PARLAY: {book} {names} at {odds:.2f}, ${stake:.2f}, edge {edge * 100:.1f}%")
    return placed


def parlay_settle(p, log):
    idx = {b["id"]: b for b in p["bets"] + p.get("voided", [])}
    for par in [b for b in p["bets"] if b["status"] == "open" and b.get("strategy") == "Value parlay"]:
        legs = [idx.get(lid) for lid in par["legs"]]
        if any(l is None or l["status"] == "void" for l in legs):
            par["status"], par["result"], par["pnl"] = "settled", "Void", 0.0
            par["result_note"] = "A leg was voided"
            log.append(f"VOID parlay {par['pick']}: a leg was voided.")
            continue
        if any(l["status"] == "settled" and l["result"] == "Lost" for l in legs):
            settle(par, False, False, "A leg lost")
        elif all(l["status"] == "settled" for l in legs):
            settle(par, True, False, "Every leg won")
        else:
            continue
        cf = 1.0
        for l in legs:
            cf *= l.get("close_fair", l["fair_prob"])
        par["clv"] = round(par["odds_decimal"] * cf - 1, 4)
        log.append(f"SETTLED parlay {par['pick']}: {par['result']} ({par['pnl']:+.2f})")


# ---------------------------------------------------------------- player props vs Pinnacle (NBA; needs a paid odds plan)
PROP_SPORTS = {"basketball_nba": ("NBA", "basketball/nba")}
PROP_MARKETS = {  # odds-service market -> (label, ESPN box-score column)
    "player_points": ("points", "PTS"), "player_rebounds": ("rebounds", "REB"),
    "player_assists": ("assists", "AST"), "player_threes": ("threes made", "3PT"),
}


def props_scan(p, log, key):
    left = p.get("odds_credits_left")
    if not (left and str(left).isdigit() and int(left) >= RULES["props_min_credits"]):
        log.append(f"Player props are off: they need a paid odds plan ({left} credits left; props switch on above {RULES['props_min_credits']}).")
        return 0
    placed = 0
    for sport, (label, _) in PROP_SPORTS.items():
        try:
            events, _ = odds_get(f"sports/{sport}/events", key)  # listing events costs no credits
        except Exception as ex:
            log.append(f"{label} events failed: {ex}")
            continue
        soon = [e for e in events if 0 < (dt.datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00")) - now()).total_seconds() / 3600 <= 12]
        for ev in soon[:RULES["props_max_events"]]:
            try:
                data, remaining = odds_get(f"sports/{sport}/events/{ev['id']}/odds", key, markets=",".join(PROP_MARKETS),
                                           oddsFormat="decimal", bookmakers=",".join(["pinnacle"] + ONTARIO_BOOKS))
            except Exception as ex:
                log.append(f"{label} props failed for {ev.get('home_team')}: {ex}")
                continue
            p["odds_credits_left"] = remaining
            # book -> (market, player, point) -> {"Over": price, "Under": price}
            lines = {}
            for bk in data.get("bookmakers", []):
                for m in bk.get("markets", []):
                    for o in m.get("outcomes", []):
                        if o.get("description") and o.get("point") is not None and o.get("name") in ("Over", "Under"):
                            lines.setdefault(bk["key"], {}).setdefault((m["key"], o["description"], o["point"]), {})[o["name"]] = o["price"]
            pin = lines.get("pinnacle", {})
            game = f"{ev['away_team']} @ {ev['home_team']}"
            for (mkt, player, point), pp in pin.items():
                if len(pp) != 2:
                    continue
                fair = fair_probs(pp)
                best = None
                for side, prob in fair.items():
                    for bk in ONTARIO_BOOKS:
                        price = lines.get(bk, {}).get((mkt, player, point), {}).get(side)
                        if not price:
                            continue
                        edge = price * prob - 1
                        if RULES["value_edge"] <= edge <= RULES["value_max_edge"] and price <= RULES["value_max_odds"]:
                            if best is None or edge > best[3]:
                                best = (side, prob, (price, bk), edge)
                if not best:
                    continue
                side, prob, (price, bk), edge = best
                bet_id = f"prop-{ev['id']}-{mkt}-{player}"
                if any(x["id"] == bet_id for x in p["bets"]):
                    continue
                stake = kelly_stake(p, price, edge)
                if not stake:
                    log.append("Skipped further props: bankroll-riding limit reached.")
                    return placed
                stat_label, col = PROP_MARKETS[mkt]
                name = BOOK_NAMES.get(bk, bk)
                p["bets"].append(dict(
                    id=bet_id, sport=f"{label} prop", strategy="Prop value", odds_event=ev["id"], sport_key=sport,
                    home=ev["home_team"], away=ev["away_team"], game=game, kickoff=ev["commence_time"],
                    pick=f"{player} {side} {point} {stat_label}", player=player, side=side, point=point, stat_col=col,
                    line=None, closing_line=None, odds_american=None, odds_decimal=price, book=name, stake=stake,
                    placed=now().isoformat(), risk_level=RULES.get("_level", 5), status="open", result="", pnl=0.0,
                    fair_prob=round(prob, 4), close_fair=round(prob, 4),
                    why=f"{name} pays {price:.2f} on {player} {side.lower()} {point} {stat_label}; Pinnacle's fair price on the same line is "
                        f"{1 / prob:.2f} ({prob * 100:.0f}% chance), a {edge * 100:.1f}% edge."))
                placed += 1
                log.append(f"PAPER PROP: {game} {player} {side} {point} {stat_label} at {price:.2f} ({name}), ${stake:.2f}, edge {edge * 100:.1f}%")
    return placed


def _box_value(summary, player, col):
    """Player's stat from an ESPN box score; None if not found, 'DNP' if listed without stats."""
    want = _norm(player)
    for team in summary.get("boxscore", {}).get("players", []):
        for block in team.get("statistics", []):
            labels = block.get("labels") or block.get("names") or []
            if col not in labels:
                continue
            i = labels.index(col)
            for a in block.get("athletes", []):
                nm = _norm(a.get("athlete", {}).get("displayName", ""))
                if nm and (nm == want or nm in want or want in nm):
                    st = a.get("stats") or []
                    if a.get("didNotPlay") or not st:
                        return "DNP"
                    v = st[i]
                    return float(str(v).split("-")[0]) if v not in ("", "--") else "DNP"
    return None


def props_settle(p, log):
    pending = [b for b in p["bets"] if b["status"] == "open" and b.get("strategy") == "Prop value"
               and dt.datetime.fromisoformat(b["kickoff"].replace("Z", "+00:00")) < now() - dt.timedelta(minutes=90)]
    for b in pending:
        path = PROP_SPORTS[b["sport_key"]][1]
        ko = dt.datetime.fromisoformat(b["kickoff"].replace("Z", "+00:00"))
        espn_id = None
        for d in sorted({(ko - dt.timedelta(hours=8)).strftime("%Y%m%d"), ko.strftime("%Y%m%d")}):
            try:
                evs = get_json(f"https://site.api.espn.com/apis/site/v2/sports/{path}/scoreboard?dates={d}").get("events", [])
            except Exception:
                evs = []
            for e in evs:
                names = [_norm(c["team"].get("displayName", "")) for c in e["competitions"][0]["competitors"]]
                if any(n and (n in _norm(b["home"]) or _norm(b["home"]) in n) for n in names) and \
                   any(n and (n in _norm(b["away"]) or _norm(b["away"]) in n) for n in names):
                    if e["competitions"][0]["status"]["type"].get("completed"):
                        espn_id = e["id"]
                    break
            if espn_id:
                break
        if not espn_id:
            continue
        val = _box_value(get_json(f"https://site.api.espn.com/apis/site/v2/sports/{path}/summary?event={espn_id}"), b["player"], b["stat_col"])
        if val is None:
            continue
        if val == "DNP":
            b["status"], b["result"], b["pnl"], b["settled"] = "settled", "Void", 0.0, now().isoformat()
            b["result_note"] = "Player did not play"
            log.append(f"VOID prop {b['pick']}: player did not play.")
            continue
        won = val > b["point"] if b["side"] == "Over" else val < b["point"]
        settle(b, won, val == b["point"], f"{b['player']} had {val:g}")
        b["clv"] = round(b["odds_decimal"] * b.get("close_fair", b["fair_prob"]) - 1, 4)
        log.append(f"SETTLED prop {b['pick']}: {b['result']} ({b['pnl']:+.2f})")


# ---------------------------------------------------------------- reporting
def summary(p):
    st = [b for b in p["bets"] if b["status"] == "settled"]
    dec = [b for b in st if b["result"] != "Push"]
    staked = sum(b["stake"] for b in st)
    pnl = sum(b["pnl"] for b in st)
    return dict(bankroll=bankroll(p), pnl=pnl, roi=pnl / staked * 100 if staked else None, settled=len(st),
                open=sum(1 for b in p["bets"] if b["status"] == "open"), open_stake=open_stake(p),
                win_rate=sum(1 for b in dec if b["result"] == "Won") / len(dec) * 100 if dec else None)


def fmt(p):
    s = summary(p)
    L = [f"Paper bankroll ${s['bankroll']:,.2f} (started ${p['start']:,.0f}) | P&L {s['pnl']:+,.2f}"
         + (f" | ROI {s['roi']:+.1f}% | win rate {s['win_rate']:.0f}%" if s["roi"] is not None else ""),
         f"Open bets {s['open']} (${s['open_stake']:,.2f} staked) | settled {s['settled']}"]
    for b in p["bets"][-15:]:
        L.append(f"  {b['status'].upper():7} {b['sport']:10} {b['game']:12} {b['pick']:12} ${b['stake']:.2f} {b['result']} {b['pnl']:+.2f}")
    return "\n".join(L)


def cmd_init(a):
    if os.path.exists(STATE) and not a.force:
        sys.exit("Sports portfolio exists. Use --force to start over.")
    save(dict(started=now().isoformat(), start=a.cash, bets=[], watch={}, rules=RULES))
    print(f"Paper sports bankroll started with ${a.cash:,.2f}.")


def cmd_daily(a):
    import risk as RISK
    lvl = RISK.level("sports")
    RISK.apply_sports(RULES)
    RULES["_level"] = lvl
    p = load()
    log = [f"# Sports paper desk {now():%Y-%m-%d %H:%M} UTC",
           f"Risk level {lvl}: value bets at {RULES['kelly_pct']}% Kelly (max {RULES['max_bet_pct']}% per bet), {RULES['value_edge'] * 100:.1f}%+ edge, odds up to "
           f"{RULES['value_max_odds']}; wind bets {RULES['wind_stake_pct']}% at {RULES['wind_mph']}+ mph; max {RULES['max_daily_risk_pct']}% riding.", ""]
    nfl_settle(p, log)
    key = env_key("ODDS_API_KEY")
    value_settle(p, log)
    props_settle(p, log)
    parlay_settle(p, log)
    import scorecard as SC
    paused = SC.update_pauses(p, now(), log)
    for name in sorted(paused):
        log.append(f"{name} is paused until {p['paused'][name]['until'][:10]}: {p['paused'][name]['why']}")
    p["watch"] = {}
    n = nfl_scan(p, log) if "Wind under" not in paused else 0
    if key:
        if "Value vs Pinnacle" not in paused:
            n += value_scan(p, log, key)
        if "Value parlay" not in paused:
            n += build_parlays(p, log)
        if "Prop value" not in paused:
            n += props_scan(p, log, key)
    else:
        log.append("Value betting on all sports is off: add an ODDS_API_KEY (the .env file locally, or the GitHub secret) to turn it on.")
    if not n:
        log.append("No new paper bets: no game met a strategy's rules today.")
    log += ["", "## NFL wind check (open-air stadiums)"]
    for w in sorted(p["watch"].values(), key=lambda x: -x["wind"]):
        log.append(f"- {w['game']} at {w['venue']}: total {w['total']}, wind {w['wind']} mph, gusts {w['gust']} mph, "
                   f"kickoff in {w['hours_to_kickoff']:.0f}h")
    log += ["", "## Bankroll", fmt(p)]
    p["last_run"] = now().isoformat()
    save(p)
    d = os.path.join(REPORTS, now().strftime("%Y-%m-%d"))
    os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "sports.md"), "w", encoding="utf-8").write("\n".join(log))
    print("\n".join(log))


def cmd_settle(a):
    """Hourly: settle finished games only (ESPN, no odds credits). New bets are still placed once a day."""
    p = load()
    log = []
    for fn in (nfl_settle, value_settle, props_settle, parlay_settle):
        try:
            fn(p, log)
        except Exception as ex:
            log.append(f"{fn.__name__} failed: {ex}")
    global FORCE_ALL
    run_start = now()
    FORCE_ALL = bool(getattr(a, "all", False))
    audit(p, log)
    try:
        import risk as _R
        _R.apply_sports(RULES)
        p["rules_edge"] = round(edge_needed(p), 4)
    except Exception:
        pass
    if env_key("ODDS_API_KEY"):
        try:
            closing_check(p, log, env_key("ODDS_API_KEY"))
        except Exception as ex:
            log.append(f"closing check failed: {ex}")
    if getattr(a, "scan", False):
        import risk as RISK
        import scorecard as SC
        RISK.apply_sports(RULES)
        RULES["_level"] = RISK.level("sports")
        key = env_key("ODDS_API_KEY")
        paused = SC.update_pauses(p, now(), log)
        if key and "Value vs Pinnacle" not in paused:
            try:
                n = value_scan(p, log, key)
                if "Value parlay" not in paused:
                    n += build_parlays(p, log)
                if not n:
                    log.append("No new value bets this check.")
            except Exception as ex:
                log.append(f"value scan failed: {ex}")
    save(p)
    print("\n".join(log) or "No games finished since the last check.")
    if FORCE_ALL:
        placed = [x for x in log if x.startswith(("PAPER BET", "PAPER PARLAY"))]
        looked = len([t for t in p.get("scanned", {}).values() if dt.datetime.fromisoformat(t) >= run_start])
        lines = [f"Checked {looked} leagues with games in the next 36 hours." if looked else
                 "Every league was checked in the last few minutes, so nothing new to look at yet. Try again in 5 minutes."]
        lines += [f"{len(placed)} new bet{'s' * (len(placed) != 1)}:"] + ["- " + x.split(": ", 1)[1] for x in placed] if placed else \
                 ["No new bets: no price beat Pinnacle's fair price by enough."]
        lines.append(f"Odds credits left this month: {p.get('odds_credits_left')}.")
        open(os.path.join(ROOT, ".scan_summary.txt"), "w", encoding="utf-8").write(NL.join(lines))
        print(NL.join(lines))


def take_bet(p, d):
    """Mark tapped Yes on a bet the app found. d = the app's numbers: event, sport, home, away, kickoff, pick, odds,
    book (odds-service key), fair (Pinnacle fair chance). Returns (ok, message)."""
    import risk as RISK
    RISK.apply_sports(RULES)
    RULES["_level"] = RISK.level("sports")
    try:
        ev, sport, pick, home, away = str(d["event"]), str(d["sport"]), str(d["pick"]), str(d["home"]), str(d["away"])
        price, prob, ko = float(d["odds"]), float(d["fair"]), str(d["kickoff"])
        kot = dt.datetime.fromisoformat(ko.replace("Z", "+00:00"))
    except (KeyError, ValueError, TypeError) as ex:
        return False, f"Couldn't read the bet ({ex})."
    if sport not in VALUE_SPORTS:
        return False, "That league isn't one the desk can settle."
    if not (1.01 <= price <= 20 and 0.01 <= prob <= 0.99):
        return False, "The odds or chance looked wrong, so nothing was added."
    if kot <= now():
        return False, "That game already started, so it wasn't added."
    if any(x.get("odds_event") == ev for x in p["bets"]):
        return False, "The desk already has a bet on that game (one bet per game)."
    edge = price * prob - 1
    bank = bankroll(p)
    room = bank * RULES["max_daily_risk_pct"] / 100 - open_stake(p)
    stake = kelly_stake(p, price, edge) if edge > 0 else 0.0
    if not stake:
        if room < 1:
            return False, f"Not added: {RULES['max_daily_risk_pct']:.0f}% of the bankroll is already riding on open bets (your risk level's limit)."
        stake = 1.0  # you chose it without much edge: smallest stake
    label = VALUE_SPORTS[sport][0]
    name = BOOK_NAMES.get(d.get("book"), d.get("book") or "Sportsbook")
    game = f"{away} @ {home}"
    p["bets"].append(dict(
        id=f"val-{ev}-{pick}", sport=label, strategy="Value vs Pinnacle", odds_event=ev, sport_key=sport,
        home=home, away=away, game=game, kickoff=ko, pick=pick, line=None, closing_line=None, odds_american=None,
        odds_decimal=round(price, 3), book=name, stake=round(stake, 2), placed=now().isoformat(), risk_level=RULES.get("_level", 5),
        status="open", result="", pnl=0.0, fair_prob=round(prob, 4), close_fair=round(prob, 4), picked="you",
        why=f"You said yes in the app. {name} pays {price:.2f}; Pinnacle's fair price is {1 / prob:.2f} ({prob * 100:.0f}% chance), "
            f"a {edge * 100:+.1f}% edge. Stake sized to the edge ({RULES['kelly_pct']:.0f}% Kelly)."))
    return True, f"Added: {pick} at {price:.2f} ({name}), ${stake:.2f} paper stake, {game}."


def cmd_take(a):
    body = os.environ.get("ISSUE_BODY", "")
    line = next((x for x in body.splitlines() if x.strip().startswith("take:")), "")
    try:
        d = json.loads(line.split(":", 1)[1])
    except Exception:
        print("Couldn't read the bet from the request.")
        return
    p = load()
    ok, msg = take_bet(p, d)
    if ok:
        save(p)
    print(msg)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init"); i.add_argument("--cash", type=float, default=500); i.add_argument("--force", action="store_true")
    sub.add_parser("daily"); sub.add_parser("status"); sub.add_parser("take")
    st = sub.add_parser("settle"); st.add_argument("--scan", action="store_true", help="also look for new value bets")
    st.add_argument("--all", action="store_true", help="look at every league with games in the next 36 hours now")
    a = ap.parse_args()
    if a.cmd == "init":
        cmd_init(a)
    elif a.cmd == "daily":
        cmd_daily(a)
    elif a.cmd == "settle":
        cmd_settle(a)
    elif a.cmd == "take":
        cmd_take(a)
    else:
        print(fmt(load()))


if __name__ == "__main__":
    main()
