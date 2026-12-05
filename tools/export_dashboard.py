"""Build dashboard/desk.json for the Paper Crypto Desk app.

Run via: python tools/run.py tools/export_dashboard.py [--out path]
Reads state/portfolio.json, the latest reports/*/crypto_regime.json, and Kraken public prices.
"""
import argparse
import bisect
import datetime as dt
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paper as P  # noqa: E402

REGIME_LABELS = {
    "btc_trend": "Bitcoin trend",
    "alt_breadth": "How many altcoins are rising",
    "dominance": "Money flowing into or out of Bitcoin",
    "funding": "Leverage in the market",
    "drawdown_vol": "Distance from highs and volatility",
    "momentum_thrust": "30-day momentum",
}


def r2(x, n=2):
    return None if x is None else round(x, n)


def iso_day(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


def fmt_price(x):
    if x >= 1000:
        return f"${x:,.0f}"
    if x >= 1:
        return f"${x:,.2f}"
    return f"${x:.4f}"


def coin_rows(btc_c30):
    watch, prices = [], []
    for sym, pair in P.UNIVERSE.items():
        candles = P.kraken_ohlc(pair, 1440)
        live = candles[-1][4]
        done = candles[:-1]
        c = [x[4] for x in done]
        h = [x[2] for x in done]
        l = [x[3] for x in done]
        if len(c) < 210:
            continue
        s20, s50, s200 = P.sma(c, 20), P.sma(c, 50), P.sma(c, 200)
        s200_prev = sum(c[-210:-10]) / 200
        rsi = P.rsi(c)
        atr = P.atr(h, l, c)
        hi20 = max(h[-20:])
        hi365 = max(h[-365:])
        chg7 = (live / c[-7] - 1) * 100
        chg30 = (live / c[-30] - 1) * 100
        rel30 = chg30 - btc_c30 if sym != "BTC" else 0.0
        vs50 = (live / s50 - 1) * 100
        vs200 = (live / s200 - 1) * 100
        from_high = (live / hi365 - 1) * 100
        scan = P.analyze(sym, pair)
        setup = scan["setup"] if scan else None

        uptrend = live > s50 > s200 and s200 > s200_prev
        if setup:
            status = "Buy setup"
        elif uptrend:
            status = "Uptrend, waiting for entry"
        elif live > s200 or (vs50 > -5 and rel30 > 0):
            status = "Close to turning up"
        elif rsi is not None and rsi < 32:
            status = "Oversold downtrend"
        else:
            status = "Downtrend"

        reasons = []
        if setup:
            reasons.append(scan["why"][0].upper() + scan["why"][1:] + ".")
        if sym != "BTC":
            if rel30 >= 2:
                verb = "Outperformed" if chg30 >= 0 else "Fell less than"
                reasons.append(f"{verb} Bitcoin over 30 days ({chg30:+.1f}% vs BTC {btc_c30:+.1f}%). "
                               "Coins that stay strong while the market falls often lead when it turns.")
            elif rel30 <= -2:
                reasons.append(f"Weaker than Bitcoin over 30 days ({chg30:+.1f}% vs BTC {btc_c30:+.1f}%).")
        else:
            reasons.append("Bitcoin sets the direction for the whole market. Most coins can't hold an uptrend until it does.")
        if vs200 > 0:
            reasons.append(f"Still {vs200:.1f}% above its 200-day average, so its long-term trend is intact.")
        if -6 < vs50 < 0:
            reasons.append(f"Only {abs(vs50):.1f}% below its 50-day average, the first level it needs to win back.")
        elif vs50 >= 0 and not setup:
            reasons.append(f"Trading {vs50:.1f}% above its 50-day average.")
        if rsi is not None and rsi < 32:
            reasons.append(f"RSI {rsi:.0f} means it's oversold. Selling may be running out, but that alone is not a reason to buy.")
        reasons.append(f"{abs(from_high):.0f}% below its 1-year high.")

        needs = []
        if setup:
            needs.append("Signal is live. The desk buys it on the next daily run if risk limits allow.")
        else:
            if live <= s50:
                needs.append(f"close above the 50-day average ({fmt_price(s50)}, a {(s50 / live - 1) * 100:.1f}% rise from here)")
            if s50 <= s200:
                needs.append(f"50-day average to climb back above the 200-day ({fmt_price(s200)})")
            if s200 <= s200_prev:
                needs.append("200-day average to stop falling")
            needs.append(f"then a close above the 20-day high ({fmt_price(hi20)}) on strong volume, "
                         "or a dip to the 20-day average")
        trigger = needs[0] if setup else "Needs: " + "; ".join(needs) + "."

        # Ranking: setups first, then strength vs BTC, nearness to the 50-day, long-term trend.
        score = (100 if setup else 0) + max(min(rel30, 20), -20) + max(vs50, -20) * 1.5 + (15 if vs200 > 0 else 0)
        watch.append(dict(
            symbol=sym, price=r2(live, 6), chg_7d=r2(chg7), chg_30d=r2(chg30), vs_btc_30d=r2(rel30),
            rsi=r2(rsi, 1), vs_50d=r2(vs50), vs_200d=r2(vs200), from_1y_high=r2(from_high),
            daily_move=r2(atr / live * 100), sma50=r2(s50, 6), sma200=r2(s200, 6), high20=r2(hi20, 6),
            status=status, setup=setup or "", watch_score=r2(score, 1),
            reasons=" | ".join(reasons), trigger=trigger))

        tail = 180
        for i in range(len(c) - tail, len(c)):
            prices.append(dict(symbol=sym, date=iso_day(done[i][0]), close=r2(c[i], 6),
                               sma50=r2(sum(c[i - 49:i + 1]) / 50, 6),
                               sma200=r2(sum(c[i - 199:i + 1]) / 200, 6)))
    watch.sort(key=lambda w: -w["watch_score"])
    for i, w in enumerate(watch):
        w["rank"] = i + 1
    return watch, prices


def equity_rows(p):
    btc_h = P.kraken_ohlc("XBTUSD", 60)
    times = [x[0] for x in btc_h]

    def btc_at(t):
        i = max(0, bisect.bisect_right(times, t) - 1)
        return btc_h[i][4]

    pts = [dict(time=p["started"], equity=p["start_cash"])] + p["history"]
    by_hour = {}
    for pt in pts:
        t = dt.datetime.fromisoformat(pt["time"])
        by_hour[t.strftime("%Y-%m-%dT%H")] = (t, pt["equity"])
    rows = []
    for _, (t, eq) in sorted(by_hour.items()):
        hold = p["start_cash"] * btc_at(int(t.timestamp())) / p["btc_start"]
        rows.append(dict(time=t.strftime("%Y-%m-%dT%H:%M:%SZ"), equity=r2(eq), btc_hold=r2(hold)))
    # current point
    now_btc = btc_h[-1][4]
    rows.append(dict(time=P.now().strftime("%Y-%m-%dT%H:%M:%SZ"), equity=r2(p["equity_mark"]),
                     btc_hold=r2(p["start_cash"] * now_btc / p["btc_start"])))
    return rows, now_btc


def trade_rows(p):
    rows = []
    for t in p["open"]:
        size = t["qty"] * t["entry"]
        upl = t["qty"] * t["last_price"] - t["cost"]
        rows.append(dict(id=t["id"], symbol=t["symbol"], status="Open", setup=t["setup"], why=t["why"],
                         entry_time=t["entry_time"][:16].replace("T", " "), entry=r2(t["entry"], 6),
                         stop=r2(t["stop"], 6), target=r2(t["target"], 6), size=r2(size),
                         risk=r2(t["risk_dollars"]), price=r2(t["last_price"], 6), exit_time="", exit=None,
                         result="Open", pnl=r2(upl), r_multiple=r2(upl / t["risk_dollars"])))
    for t in p["closed"]:
        rows.append(dict(id=t["id"], symbol=t["symbol"], status="Closed", setup=t["setup"], why=t["why"],
                         entry_time=t["entry_time"][:16].replace("T", " "), entry=r2(t["entry"], 6),
                         stop=r2(t["stop"], 6), target=r2(t["target"], 6), size=r2(t["qty"] * t["entry"]),
                         risk=r2(t["risk_dollars"]), price=r2(t["exit"], 6),
                         exit_time=t["exit_time"][:16].replace("T", " "), exit=r2(t["exit"], 6),
                         result=t["reason"], pnl=r2(t["pnl"]), r_multiple=r2(t["r_multiple"])))
    return rows


def regime_rows():
    files = sorted(glob.glob(os.path.join(P.REPORTS, "*", "crypto_regime.json")))
    if not files:
        return [], None
    d = json.load(open(files[-1], encoding="utf-8"))
    w = d["composite"].get("effective_weights", {})
    rows = []
    for k, v in d["components"].items():
        rows.append(dict(component=REGIME_LABELS.get(k, k), score=v.get("score"),
                         weight=r2(w.get(k, 0) * 100, 1), available="Yes" if v.get("data_available") else "No data yet",
                         signal=v.get("signal", "")))
    return rows, d


def read_json(*parts):
    path = os.path.join(P.ROOT, *parts)
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else None


FAMILY = [("Parlay", "parlay"), ("basketball", "basketball"), ("NBA", "basketball"), ("WNBA", "basketball"), ("NHL", "hockey"),
          ("NFL", "football"), ("College football", "football"), ("CFL", "football"), ("MLB", "baseball")]


def bet_look(b, s):
    """Sport family (for the ball/equipment icon), team logos, payout."""
    import logos as LG
    import sports as SP
    label = b.get("sport", "")
    fam = next((v for k, v in FAMILY if k in label), "soccer")
    group = "Parlays" if fam == "parlay" else label.replace(" prop", "")
    path = (SP.VALUE_SPORTS.get(b.get("sport_key")) or (None, None))[1] or ("football/nfl" if fam == "football" else None)
    home, away = b.get("home"), b.get("away")
    if not home and " @ " in b.get("game", ""):
        away, home = b["game"].split(" @ ", 1)
    import risk as RISK
    out = dict(family=fam, group=group, payout=r2(b["stake"] * b["odds_decimal"]), to_win=r2(b["stake"] * (b["odds_decimal"] - 1)),
               stake_pct=b.get("stake_pct"), min_odds=b.get("min_odds"), book_link=RISK.book_link(b.get("book")),
               home_logo=None, away_logo=None, home_name=home, away_name=away, legs_text="",
               espn_path=path, kickoff_iso=b["kickoff"], espn_event=b.get("event_id"),
               bet_type={"Wind under": "under", "Prop value": "prop", "Value parlay": "parlay"}.get(b.get("strategy"), "moneyline"),
               line=b.get("line") if b.get("line") is not None else b.get("point"),
               final_home=(b.get("final") or {}).get("home"), final_away=(b.get("final") or {}).get("away"))
    if path:
        try:
            out["home_logo"], out["away_logo"] = LG.lookup(path, home), LG.lookup(path, away)
        except Exception:
            pass
    if fam == "parlay":
        idx = {x["id"]: x for x in s["bets"] + s.get("voided", [])}
        legs = [idx[i] for i in b.get("legs", []) if i in idx]
        out["legs_text"] = " | ".join(f"{x['pick']} ({x['sport']}, {x['game']}) {x['result'] or 'pending'}" for x in legs)
    return out


def sports_and_research():
    """Sports paper bets plus the backtest/research tables, as rows for the app."""
    out = {}
    s = read_json("state", "sports.json")
    if s:
        st = [b for b in s["bets"] if b["status"] == "settled"]
        dec = [b for b in st if b["result"] != "Push"]
        staked = sum(b["stake"] for b in st)
        pnl = sum(b["pnl"] for b in st)
        clv = [b["line"] - b["closing_line"] for b in st if b.get("line") is not None and b.get("closing_line") is not None]
        out["sports_summary"] = [dict(
            as_of=s.get("last_run", s["started"])[:19] + "Z", started=s["started"][:10], start=s["start"],
            bankroll=r2(s["start"] + pnl), pnl=r2(pnl), roi=r2(pnl / staked * 100) if staked else None,
            settled=len(st), open=sum(1 for b in s["bets"] if b["status"] == "open"),
            open_stake=r2(sum(b["stake"] for b in s["bets"] if b["status"] == "open")),
            win_rate=r2(sum(1 for b in dec if b["result"] == "Won") / len(dec) * 100, 1) if dec else None,
            avg_line_gain=r2(sum(clv) / len(clv)) if clv else None,
            avg_clv=r2(sum(b["clv"] for b in st if b.get("clv") is not None) / max(1, sum(1 for b in st if b.get("clv") is not None)) * 100)
            if any(b.get("clv") is not None for b in st) else None,
            odds_credits_left=s.get("odds_credits_left"),
            # skill check: closing line value from bets re-priced just before kickoff (tools/sports.py audit)
            clv_n=(s.get("audit") or {}).get("n", 0), clv_avg=(s.get("audit") or {}).get("avg_clv"),
            clv_beat=(s.get("audit") or {}).get("beat"),
            edge_needed=r2((s.get("rules_edge") or 0) * 100) if s.get("rules_edge") else None,
            edge_bump=r2((s.get("audit") or {}).get("bump", 0) * 100),
            soccer_on="Yes" if any(b.get("sport_key") for b in s["bets"]) or "ODDS_API_KEY=" in
            (open(os.path.join(P.ROOT, ".env"), encoding="utf-8").read() if os.path.exists(os.path.join(P.ROOT, ".env")) else "") else "No")]
        bets, run = [], 0.0
        for b in sorted(s["bets"], key=lambda b: b["placed"]):
            if b["status"] == "settled":
                run += b["pnl"]
            bets.append(dict(id=b["id"], sport=b["sport"], strategy=b["strategy"], game=b["game"],
                             kickoff=b["kickoff"][:16].replace("T", " "), pick=b["pick"], book=b["book"],
                             odds=r2(b["odds_decimal"], 3), american=b.get("odds_american"), stake=r2(b["stake"]),
                             status="Open" if b["status"] == "open" else "Settled", result=b["result"] or "Pending",
                             pnl=r2(b["pnl"]), running=r2(run) if b["status"] == "settled" else None,
                             settled=(b.get("settled") or "")[:16].replace("T", " "), why=b["why"],
                             chance=r2((b.get("close_fair") or b.get("fair_prob")) * 100, 1) if (b.get("close_fair") or b.get("fair_prob")) else
                             (55.9 if b.get("strategy") == "Wind under" else None),
                             note=b.get("result_note", ""), **bet_look(b, s)))
        out["sports_bets"] = bets
        out["sports_watch"] = [dict(game=w["game"], venue=w["venue"], kickoff=w["kickoff"][:16].replace("T", " "),
                                    total=w["total"], wind=w["wind"], gust=w["gust"], hours=w["hours_to_kickoff"],
                                    status="Bet placed" if any(b["id"].startswith("nfl-") and b["game"] == w["game"] for b in s["bets"])
                                    else ("Meets wind rule" if w["wind"] >= 15 else "Below 15 mph"))
                               for w in sorted(s.get("watch", {}).values(), key=lambda x: -x["wind"])]
    sr = read_json("reports", "sports", "sports_research.json") or {}
    out["sports_research"] = [dict(market="NFL", strategy=k, design_bets=v["design_n"], design_roi=r2(v["design_roi"]),
                                   test_bets=v["test_n"], test_roi=r2(v["test_roi"]),
                                   verdict="Using it" if k == "Under when wind is 15+ mph" else
                                   ("Held up, too few bets" if v["design_roi"] > 3 and v["test_roi"] > 3 else "No edge"))
                              for k, v in (sr.get("nfl") or {}).items()]
    out["sports_research"] += [dict(market="Soccer", strategy=f"{r['book']}: odds {r['edge']:.0f}%+ above Pinnacle fair price",
                                    design_bets=r["design_n"], design_roi=r["design_roi"], test_bets=r["test_n"],
                                    test_roi=r["test_roi"],
                                    verdict="Basis for value bets (needs odds key)" if r["book"].startswith("bet365") and r["edge"] == 4 else
                                    ("Upper bound only" if r["book"].startswith("Best") else "Small edge, noisy"))
                               for r in sr.get("soccer", [])]
    for market, key, verdicts in (("Soccer, 15 smaller leagues", "extra", {"Best closing price, all books": "Small edge in both periods"}),
                                  ("Tennis", "tennis", {})):
        for label, tbl in (sr.get(key) or {}).items():
            for r in tbl:
                if r["edge"] not in (0.0, 4.0) or not r["test_n"]:
                    continue
                out["sports_research"].append(dict(
                    market=market, strategy=f"{label}: {r['edge']:.0f}%+ above Pinnacle fair price",
                    design_bets=r["design_n"], design_roi=r["design_roi"], test_bets=r["test_n"], test_roi=r["test_roi"],
                    verdict="Not enough history" if not r["design_n"] else verdicts.get(label, "No edge")))
    cr = read_json("reports", "backtest", "strategy_research.json") or []
    bt = read_json("reports", "backtest", "backtest_summary.json") or {}
    rows = []
    for v in bt.get("versions", []):
        rows.append(dict(strategy="Desk breakout rules: " + v["label"].split(". ", 1)[-1], period=f"{bt['first'][:4]}-{bt['last'][:4]}",
                         ret=r2(v["ret"]), per_year=r2(v["cagr"]), max_drop=r2(v["maxdd"]), note=f"{v['trades']} trades, avg {v['avg_r']:+.2f}R"))
    if bt.get("btc_hold"):
        rows.append(dict(strategy="Buy and hold Bitcoin", period=f"{bt['first'][:4]}-{bt['last'][:4]}", ret=r2(bt["btc_hold"]["ret"]),
                         per_year=None, max_drop=r2(bt["btc_hold"]["maxdd"]), note="Benchmark"))
    for c in cr:
        rows.append(dict(strategy=c["family"] + f" ({c['pick']})", period="2024-now (unseen)", ret=r2(c["test"]["ret"]),
                         per_year=r2(c["test"]["cagr"]), max_drop=r2(c["test"]["maxdd"]),
                         note=f"Designed on 2021-23: {c['design']['ret']:+.0f}%"))
    for m in read_json("reports", "backtest", "more_coins_4h.json") or []:
        rows.append(dict(strategy="Breakout test: " + m["label"], period="2024-now (unseen)", ret=r2(m["test"]["ret"]),
                         per_year=None, max_drop=r2(m["test"]["maxdd"]),
                         note=f"2021-23: {m['design']['ret']:+.0f}%. {m['test']['trades']} trades, avg {m['test']['avg_r']:+.2f}R"))
    for m in read_json("reports", "backtest", "inverse_btc.json") or []:
        rows.append(dict(strategy=f"{m['label']} ({m['n']}-day)", period="2024-now (unseen)", ret=r2(m["test"]["ret"]),
                         per_year=r2(m["test"]["cagr"]), max_drop=r2(m["test"]["maxdd"]),
                         note=f"2021-23: {m['design']['ret']:+.0f}%" + (". Live as the Bitcoin trend sleeve" if m["mode"] == "A" else
                                                                         ". Not used: shorting/inverse added risk for little gain")))
    out["crypto_research"] = rows
    fm = read_json("reports", "sports", "factor_models.json")
    if fm:
        for r in fm["nfl"]["rows"]:
            out["sports_research"].append(dict(market="NFL", strategy=f"Factor model (ratings, home, rest, QB) disagrees with line by {r['n']}+ pts",
                                               design_bets=r["design_n"], design_roi=r2(r["design_roi"]), test_bets=r["test_n"],
                                               test_roi=r2(r["test_roi"]), verdict="No edge"))
        for r in fm["soccer"]["rows"]:
            if r["w"] > 0:
                out["sports_research"].append(dict(market="Soccer", strategy=f"Factor model blended {int(r['w'] * 100)}% with Pinnacle, {r['edge'] * 100:.0f}%+ edge",
                                                   design_bets=r["design_n"], design_roi=r2(r["design_roi"]), test_bets=r["test_n"],
                                                   test_roi=r2(r["test_roi"]), verdict="No edge"))
    for m in read_json("reports", "backtest", "memes.json") or []:
        rows.append(dict(strategy="Meme coins: " + m["label"].split(". ", 1)[-1], period="2025-now (unseen)", ret=r2(m["test"]["ret"]),
                         per_year=None, max_drop=r2(m["test"]["maxdd"]),
                         note=f"2024: {m['design']['ret']:+.0f}%" + (". Live as the meme sleeve" if m["label"].startswith("D.") else "")))
    out["crypto_research"] = rows
    mm = read_json("state", "memes.json")
    if mm:
        last = mm.get("last", {})
        coins = last.get("coins", {})
        val = mm["cash"] + sum(h["qty"] * coins.get(c, {}).get("price", h["last"]) for c, h in mm["holdings"].items())
        out["memes_summary"] = [dict(value=r2(val), start=mm["start_cash"], pnl=r2(val - mm["start_cash"]),
                                     ret=r2((val / mm["start_cash"] - 1) * 100), held=len(mm["holdings"]), cash=r2(mm["cash"]),
                                     btc_ok="Yes" if last.get("btc_ok") else "No", trending=len(last.get("trending", [])),
                                     eligible=last.get("eligible", 0))]
        out["memes_positions"] = [dict(coin=c, value=r2(h["qty"] * coins.get(c, {}).get("price", h["last"])), cost=r2(h["cost"]),
                                       pnl=r2(h["qty"] * coins.get(c, {}).get("price", h["last"]) - h["cost"]), since=h["since"][:10])
                                  for c, h in mm["holdings"].items()]
        out["memes_trades"] = [dict(id=f"meme-{i}", time=t["time"][:16].replace("T", " "), coin=t["coin"], side=t["side"],
                                    price=t["price"], value=r2(t["value"]), pnl=r2(t.get("pnl")), why=t["why"]) for i, t in enumerate(mm["trades"])]
    import risk as RISK
    cfg = RISK.load()
    out["risk_settings"] = [dict(kind=k, on="Yes" if cfg[k]["on"] else "No", level=cfg[k]["level"], effective=RISK.level(k)) for k in ("crypto", "sports")]
    import real as REAL
    ex = RISK.extras()
    rr = REAL.resolved()
    done = [x for x in rr if x["status"] == "Settled"]
    out["money"] = [dict(mode=ex["money"]["mode"], real_start=ex["money"]["real_start"], real_bankroll=REAL.bankroll(ex["money"]["real_start"], rr),
                         real_pnl=r2(sum(x["pnl"] for x in rr)), real_staked=r2(sum(x["stake"] for x in done)),
                         won=sum(1 for x in done if x["result"] == "Won"), lost=sum(1 for x in done if x["result"] == "Lost"),
                         open=sum(1 for x in rr if x["status"] == "Open"), open_stake=r2(sum(x["stake"] for x in rr if x["status"] == "Open")))]
    out["real_bets"] = [dict(id=x["id"], odds=x["odds"], stake=x["stake"], placed=x["placed"], status=x["status"], result=x["result"],
                             pnl=r2(x["pnl"]), pick=x["pick"], game=x["game"], book=x["book"], kickoff=x["kickoff"], sport=x["sport"]) for x in rr]
    out["chart_from"] = [dict(crypto=ex["charts"]["crypto_from"], stocks=ex["charts"].get("stocks_from"), sports=ex["charts"]["sports_from"])]
    # settings for the app's own "Find bets now" search (runs on the phone with Mark's odds key)
    try:
        import sports as S
        RISK.apply_sports(S.RULES)
        sp = read_json("state", "sports.json") or {}
        bump = (sp.get("audit") or {}).get("bump", 0)
        out["find_cfg"] = [dict(
            leagues=[[k, v[0]] for k, v in S.VALUE_SPORTS.items()],
            books=[[k, S.BOOK_NAMES.get(k, k), RISK.book_link(S.BOOK_NAMES.get(k, k))] for k in RISK.odds_books()],
            edge=round(S.edge_needed(sp), 4) if sp else round(S.RULES["value_edge"] + bump, 4), bets_today=S.bets_today(sp) if sp else 0, daily_target=S.RULES["daily_target"], max_edge=S.RULES["value_max_edge"], max_odds=S.RULES["value_max_odds"],
            max_margin=S.RULES["value_max_margin"], fresh_min=S.RULES["pin_fresh_min"], kelly_pct=S.RULES["kelly_pct"],
            max_bet_pct=S.RULES["max_bet_pct"], max_daily_risk_pct=S.RULES["max_daily_risk_pct"],
            bankroll=r2(S.bankroll(sp)) if sp else None, open_stake=r2(S.open_stake(sp)) if sp else 0,
            have=sorted({b.get("odds_event") for b in sp.get("bets", []) if b.get("odds_event")}),
            credits_left=sp.get("odds_credits_left"), min_credits=S.RULES["min_credits"])]
    except Exception as ex:  # the app falls back to a message; the rest of the export must not fail
        print(f"find_cfg skipped: {ex}")
    chosen = set(RISK.books())
    out["books"] = [dict(id=i, name=n, feed="Yes" if o else "No", on="Yes" if i in chosen else "No") for i, n, o in RISK.BOOKS]
    out["risk_levels"] = [dict(kind=k, level=l, **{key: vals[l - 1] for key, vals in RISK.LEVELS[k].items()})
                          for k in ("crypto", "sports") for l in range(1, 11)]
    for r in read_json("reports", "sports", "early_odds_model.json") or []:
        if r["w"] in (0.0, 0.35) and r["edge"] == 0.04 and r["book"] == "B365":
            out["sports_research"].append(dict(
                market="Soccer", strategy=("Market only" if r["w"] == 0 else "Model from past results") + f" vs early odds, {r['tier'].lower()}",
                design_bets=r["design_n"], design_roi=r2(r["design_roi"]), test_bets=r["test_n"], test_roi=r2(r["test_roi"]),
                verdict="Beat closing odds (basis for value bets)" if r["w"] == 0 else f"No edge: line moved against it ({r['test_clv']:+.1f}%)"))
    t = read_json("state", "btc_trend.json")
    if t:
        last = t.get("last", {})
        price = last.get("price") or t["btc_start"]
        val = t["cash"] + t["btc"] * price
        out["trend_summary"] = [dict(value=r2(val), start=t["start_cash"], pnl=r2(val - t["start_cash"]),
                                     ret=r2((val / t["start_cash"] - 1) * 100), holding="Bitcoin" if t["btc"] > 0 else "Cash",
                                     btc_price=r2(price), avg50=r2(last.get("avg")), note=last.get("note", ""),
                                     btc_hold_pct=r2((price / t["btc_start"] - 1) * 100))]
        out["trend_trades"] = [dict(id=f"trend-{i}", time=x["time"][:16].replace("T", " "), side=x["side"], price=r2(x["price"]),
                                    value=r2(x["value"]), pnl=r2(x.get("pnl")), why=x["why"]) for i, x in enumerate(t["trades"])]
    return out


def stocks_rows():
    """Paper stock desk (CAD): summary, holdings with their trend check, trades, value history, research."""
    out = {}
    k = read_json("state", "stocks.json")
    if k:
        import stocks as SK
        px, fx = k.get("prices", {}), k.get("fx") or 1.37
        conv = lambda s: fx if SK.SLEEVES[s]["ccy"] == "USD" else 1
        val = k["cash"] + sum(h["qty"] * px.get(s, 0) * conv(s) for s, h in k["holdings"].items())
        last = (k.get("history") or [{}])[-1]
        out["stocks_summary"] = [dict(as_of=k.get("last_run", k["started"]), started=k["started"][:10], start=k["start_cash"], value=r2(val),
                                      pnl=r2(val - k["start_cash"]), ret=r2((val / k["start_cash"] - 1) * 100), cash=r2(k["cash"]),
                                      bench=r2(last.get("bench")), fx=fx, held=len(k["holdings"]))]
        rows = []
        for s, cfg in SK.SLEEVES.items():
            sig, h = k.get("signals", {}).get(s, {}), k["holdings"].get(s)
            v = h["qty"] * px.get(s, 0) * conv(s) if h else 0
            rows.append(dict(symbol=s.replace(".TO", ""), name=cfg["name"], ccy=cfg["ccy"], price=px.get(s), close=sig.get("close"), ma=sig.get("ma"),
                             gap=r2((sig["close"] / sig["ma"] - 1) * 100) if sig.get("ma") else None, holding="Yes" if h else "No",
                             value=r2(v), pnl=r2(v - h["cost"]) if h else None, since=h["since"][:10] if h else None, weight=int(cfg["weight"] * 100)))
        out["stocks_positions"] = rows
        out["stocks_trades"] = [dict(id=f"stk-{i}", time=t["time"][:16].replace("T", " "), symbol=t["symbol"].replace(".TO", ""), side=t["side"],
                                     price=t["price"], value=r2(t["value"]), pnl=r2(t.get("pnl")), why=t["why"]) for i, t in enumerate(k["trades"])]
        out["stocks_equity"] = [dict(time=x["time"][:19] + "Z", value=x["value"], bench=x.get("bench")) for x in k.get("history", [])]
    dtp = read_json("state", "daytrade.json")
    if dtp:
        last = (dtp.get("history") or [{}])[-1]
        val = last.get("value", dtp["start_cash"])
        sells = [t for t in dtp["trades"] if t["side"] == "Sell"]
        out["day_summary"] = [dict(value=r2(val), start=dtp["start_cash"], pnl=r2(val - dtp["start_cash"]), ret=r2((val / dtp["start_cash"] - 1) * 100),
                                   trades=len(sells), won=sum(1 for t in sells if (t.get("pnl") or 0) > 0), open=len(dtp["holdings"]),
                                   days=len(dtp.get("days", {})), as_of=dtp.get("last_run", dtp["started"]))]
        out["day_trades"] = [dict(id=f"day-{i}", time=t["time"][:16].replace("T", " "), symbol=t["symbol"].replace(".TO", ""), side=t["side"],
                                  value=r2(t["value"]), pnl=r2(t.get("pnl")), why=t["why"]) for i, t in enumerate(dtp["trades"])]
    rr = read_json("reports", "stocks", "research.json")
    if rr:
        out["stocks_research"] = [dict(strategy=r["strategy"], design_ret=r["design"]["cagr"], design_dd=r["design"]["max_dd"],
                                       test_ret=r["test"]["cagr"], test_dd=r["test"]["max_dd"]) for r in rr["rows"]]
    return out


def _value_at(history, key, cutoff, default):
    v = default
    for h in history or []:
        if h["time"] <= cutoff:
            v = h[key]
    return v


def scorecard_and_recap(p):
    import datetime as dt
    import scorecard as SC
    s = read_json("state", "sports.json") or {}
    t = read_json("state", "btc_trend.json") or {}
    m = read_json("state", "memes.json") or {}
    bets = s.get("bets", [])
    out = {"scorecard": SC.crypto_rows(p, t, m) + SC.sports_rows(bets, s.get("paused"))}
    out["paused"] = [dict(name=k, until=v["until"][:10], why=v["why"]) for k, v in s.get("paused", {}).items()]
    # recap of the last 24 hours, in plain English
    now = P.now()
    cut = (now - dt.timedelta(hours=24)).isoformat()
    def sports_bank(before=None):
        return s.get("start", 0) + sum(b["pnl"] for b in bets if b["status"] == "settled" and (before is None or (b.get("settled") or "") <= before))
    k = read_json("state", "stocks.json") or {}
    dtp = read_json("state", "daytrade.json") or {}
    then = (_value_at(p.get("history"), "equity", cut, p["start_cash"]) + _value_at(t.get("history"), "value", cut, t.get("start_cash", 0))
            + _value_at(m.get("history"), "value", cut, m.get("start_cash", 0)) + sports_bank(cut)
            + _value_at(k.get("history"), "value", cut, k.get("start_cash", 0))
            + _value_at(dtp.get("history"), "value", cut, dtp.get("start_cash", 0)))
    total = (p["equity_mark"] + (t["history"][-1]["value"] if t.get("history") else t.get("start_cash", 0))
             + (m["history"][-1]["value"] if m.get("history") else m.get("start_cash", 0)) + sports_bank()
             + (k["history"][-1]["value"] if k.get("history") else k.get("start_cash", 0))
             + (dtp["history"][-1]["value"] if dtp.get("history") else dtp.get("start_cash", 0)))
    done = [b for b in bets if b["status"] == "settled" and (b.get("settled") or "") > cut and b["result"] != "Void"]
    won = [b for b in done if b["result"] == "Won"]
    lost = [b for b in done if b["result"] == "Lost"]
    new = [b for b in bets if b["placed"] > cut]
    trades = ([x for x in p.get("closed", []) if x["exit_time"] > cut] + [x for x in p.get("open", []) if x["entry_time"] > cut]
              + [x for x in t.get("trades", []) + m.get("trades", []) if x["time"] > cut])
    L = []
    if done:
        pnl = sum(b["pnl"] for b in done)
        line = f"{len(won)} bet{'s' * (len(won) != 1)} won, {len(lost)} lost: {'+' if pnl >= 0 else '-'}${abs(pnl):,.2f}."
        if won:
            best = max(won, key=lambda b: b["pnl"])
            line += f" Best: {best['pick']} (+${best['pnl']:,.2f})."
        L.append(line)
    else:
        L.append("No bets finished in the last 24 hours.")
    opn = [b for b in bets if b["status"] == "open"]
    L.append(f"{len(new)} new bet{'s' * (len(new) != 1)} placed; {len(opn)} still riding (${sum(b['stake'] for b in opn):,.2f})." if new
             else f"No new bets: nothing beat the market by enough. {len(opn)} still riding.")
    tl = t.get("last", {})
    btc_line = ("Bitcoin is above its 50-day average, so the trend sleeve holds Bitcoin." if t.get("btc", 0) > 0 else
                "Bitcoin is below its 50-day average, so the trend and meme sleeves sit in cash." if tl.get("above") is False
                else "Bitcoin trend sleeve is in cash.")
    L.append((f"{len(trades)} crypto trade{'s' * (len(trades) != 1)}. " if trades else "No crypto trades. ") + btc_line)
    for k, v in s.get("paused", {}).items():
        L.append(f"{k} is paused until {v['until'][:10]}: it was losing and not beating the closing line.")
    out["recap"] = [dict(change=round(total - then, 2), total=round(total, 2), won=len(won), lost=len(lost), new_bets=len(new),
                         trades=len(trades), text=" ".join(L), lines=len(L))]
    out["recap_lines"] = [dict(i=i, text=x) for i, x in enumerate(L)]
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(P.ROOT, "dashboard", "desk.json"))
    a = ap.parse_args()
    p = P.load()
    btc_daily = P.kraken_ohlc("XBTUSD", 1440)
    btc_c30 = (btc_daily[-1][4] / btc_daily[-31][4] - 1) * 100
    watch, prices = coin_rows(btc_c30)
    equity, now_btc = equity_rows(p)
    trades = trade_rows(p)
    regime, rd = regime_rows()
    cl = p["closed"]
    realized = sum(t["pnl"] for t in cl)
    unreal = sum(t["qty"] * t["last_price"] - t["cost"] for t in p["open"])
    wins = [t for t in cl if t["pnl"] > 0]
    comp = rd["composite"] if rd else {}
    summary = [dict(
        as_of=P.now().strftime("%Y-%m-%dT%H:%M:%SZ"), started=p["started"][:10], start_cash=p["start_cash"],
        equity=r2(p["equity_mark"]), total_pnl=r2(p["equity_mark"] - p["start_cash"]),
        return_pct=r2((p["equity_mark"] / p["start_cash"] - 1) * 100),
        btc_hold_pct=r2((now_btc / p["btc_start"] - 1) * 100),
        vs_btc_pts=r2((p["equity_mark"] / p["start_cash"] - now_btc / p["btc_start"]) * 100),
        realized_pnl=r2(realized), unrealized_pnl=r2(unreal), cash=r2(p["cash"]),
        invested=r2(p["equity_mark"] - p["cash"]), open_trades=len(p["open"]), closed_trades=len(cl),
        win_rate=r2(len(wins) / len(cl) * 100, 1) if cl else None,
        avg_r=r2(sum(t["r_multiple"] for t in cl) / len(cl)) if cl else None,
        max_drawdown=r2(p.get("max_drawdown_pct", 0)),
        regime_zone=comp.get("zone", "UNKNOWN"), regime_score=comp.get("score"),
        regime_as_of=(rd or {}).get("metadata", {}).get("generated_at") or (rd or {}).get("metadata", {}).get("as_of"),
        setups_today=sum(1 for w in watch if w["setup"]),
        risk_per_trade=r2(p["equity_mark"] * P.RULES["risk_pct"] / 100))]
    out = dict(summary=summary, equity=equity, trades=trades, watchlist=watch, prices=prices, regime=regime)
    out.update(sports_and_research())
    out.update(stocks_rows())
    out.update(scorecard_and_recap(p))
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"Wrote {a.out} ({os.path.getsize(a.out) // 1024} KB): {len(watch)} coins, {len(trades)} trades")


if __name__ == "__main__":
    main()
