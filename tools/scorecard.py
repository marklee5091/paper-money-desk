"""Strategy scorecard and auto-pause.

Scorecard: profit, win rate and closing-line value (CLV) for every sports strategy, sport, sportsbook and
risk level, plus each crypto sleeve. CLV = our odds x the closing fair chance - 1. Beating the closing line
on most bets is the fastest honest sign of a real edge; short-run wins and losses are mostly luck.

Auto-pause (sports): a strategy is paused for PAUSE_DAYS when, over its bets since it last (re)started,
  - at least MIN_BETS are settled (not counting pushes/voids), and
  - it is losing money (ROI below MAX_ROI), and
  - it is getting worse prices than the closing line on average (CLV below 0).
Losing alone isn't enough (could be bad luck); losing AND worse-than-closing prices means no edge.
After the pause it restarts on probation: only bets placed after the restart count.
"""
import datetime as dt

MIN_BETS = 40
MAX_ROI = -5.0
PAUSE_DAYS = 30


def _stats(bets):
    dec = [b for b in bets if b.get("result") in ("Won", "Lost")]
    staked = sum(b["stake"] for b in dec)
    pnl = sum(b["pnl"] for b in dec)
    clv = [b["clv"] for b in dec if b.get("clv") is not None]
    return dict(bets=len(dec), won=sum(1 for b in dec if b["result"] == "Won"),
                pnl=round(pnl, 2), roi=round(pnl / staked * 100, 1) if staked else None,
                win_rate=round(sum(1 for b in dec if b["result"] == "Won") / len(dec) * 100, 1) if dec else None,
                avg_clv=round(sum(clv) / len(clv) * 100, 1) if clv else None,
                beat_close=round(sum(1 for c in clv if c > 0) / len(clv) * 100) if clv else None)


def _verdict(r):
    n = r["bets"]
    if n == 0:
        return "No results yet"
    if n < 20:
        return "Too early to tell"
    if r["avg_clv"] is not None:
        if r["avg_clv"] > 0 and (r["roi"] or 0) >= 0:
            return "Working"
        if r["avg_clv"] > 0:
            return "Good prices, unlucky so far"
        if (r["roi"] or 0) > 0:
            return "Winning, but prices look lucky"
        return "Not working"
    return "Working" if (r["roi"] or 0) > 0 else "Not working"


def sports_rows(bets, paused=None):
    """Rows for the app: one per (group, name)."""
    paused = paused or {}
    settled = [b for b in bets if b["status"] == "settled"]
    groups = [("Strategy", lambda b: b.get("strategy") or "Other"),
              ("Sport", lambda b: b.get("sport") or "Other"),
              ("Sportsbook", lambda b: b.get("book") or "Other"),
              ("Risk level", lambda b: f"Level {b.get('risk_level', 5)}")]
    rows = []
    for gname, key in groups:
        names = sorted({key(b) for b in bets})
        for name in names:
            r = _stats([b for b in settled if key(b) == name])
            r.update(group=gname, name=name, open=sum(1 for b in bets if b["status"] == "open" and key(b) == name),
                     verdict=_verdict(r))
            if gname == "Strategy" and name in paused:
                r["verdict"] = f"Paused until {paused[name]['until'][:10]}"
            rows.append(r)
    return rows


def crypto_rows(portfolio, trend, memes):
    rows = []
    if portfolio:
        cl = portfolio.get("closed", [])
        pnl = sum(t["pnl"] for t in cl)
        rows.append(dict(group="Crypto", name="Breakouts", bets=len(cl), won=sum(1 for t in cl if t["pnl"] > 0), pnl=round(pnl, 2),
                         roi=round((portfolio["equity_mark"] / portfolio["start_cash"] - 1) * 100, 1),
                         win_rate=round(sum(1 for t in cl if t["pnl"] > 0) / len(cl) * 100, 1) if cl else None,
                         avg_clv=None, beat_close=None, open=len(portfolio.get("open", []))))
    for name, s in (("Bitcoin trend", trend), ("Meme coins", memes)):
        if not s:
            continue
        sells = [t for t in s.get("trades", []) if t["side"] == "Sell" and t.get("pnl") is not None]
        v = s["history"][-1]["value"] if s.get("history") else s["start_cash"]
        rows.append(dict(group="Crypto", name=name, bets=len(sells), won=sum(1 for t in sells if t["pnl"] > 0),
                         pnl=round(v - s["start_cash"], 2), roi=round((v / s["start_cash"] - 1) * 100, 1),
                         win_rate=round(sum(1 for t in sells if t["pnl"] > 0) / len(sells) * 100, 1) if sells else None,
                         avg_clv=None, beat_close=None,
                         open=len(s.get("holdings", {})) if name == "Meme coins" else (1 if s.get("btc", 0) > 0 else 0)))
    for r in rows:
        r["verdict"] = "No results yet" if r["bets"] == 0 else ("Too early to tell" if r["bets"] < 20 else
                                                                 ("Working" if r["pnl"] > 0 else "Not working"))
    return rows


def update_pauses(p, now, log):
    """Pause/resume sports strategies. Mutates p['paused'] and p['restarted']; returns the set paused now."""
    paused = p.setdefault("paused", {})
    restarted = p.setdefault("restarted", {})
    for name in list(paused):
        if dt.datetime.fromisoformat(paused[name]["until"]) <= now:
            del paused[name]
            restarted[name] = now.isoformat()
            log.append(f"RESUMED {name} on probation: only bets from today on count toward the next check.")
    for name in sorted({b.get("strategy") for b in p["bets"] if b.get("strategy")}):
        if name in paused:
            continue
        since = restarted.get(name, "")
        r = _stats([b for b in p["bets"] if b.get("strategy") == name and b["status"] == "settled" and b["placed"] >= since])
        if r["bets"] >= MIN_BETS and r["roi"] is not None and r["roi"] < MAX_ROI and r["avg_clv"] is not None and r["avg_clv"] < 0:
            why = (f"{r['bets']} bets, return {r['roi']:+.1f}%, and prices averaged {r['avg_clv']:+.1f}% vs the closing line: "
                   f"losing and not beating the market, so no sign of an edge.")
            paused[name] = dict(since=now.isoformat(), until=(now + dt.timedelta(days=PAUSE_DAYS)).isoformat(), why=why)
            log.append(f"PAUSED {name} for {PAUSE_DAYS} days. {why}")
    return set(paused)
