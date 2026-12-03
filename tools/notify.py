"""Phone alerts through ntfy (free app, no account). Paper money only.

  snap  - before a run: remember which trades/bets already exist (written to .notify_snap.json, not committed)
  send  - after a run: one notification listing new trades, new bets, settled bets and paused strategies
  fail  - a run failed: alert so stale numbers don't go unnoticed

The topic comes from env NTFY_TOPIC (a GitHub secret). Without it, alerts are printed and skipped.
Run via: python tools/run.py tools/notify.py <snap|send|fail>
"""
import json
import os
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(ROOT, ".notify_snap.json")
APP = "https://marklee5091.github.io/paper-money-desk/"


def _read(name):
    path = os.path.join(ROOT, "state", name)
    return json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}


def snapshot():
    p, t, m, s = _read("portfolio.json"), _read("btc_trend.json"), _read("memes.json"), _read("sports.json")
    return dict(open=[x["id"] for x in p.get("open", [])], closed=[x["id"] for x in p.get("closed", [])],
                trend=len(t.get("trades", [])), memes=len(m.get("trades", [])), stocks=len(_read("stocks.json").get("trades", [])), day=len(_read("daytrade.json").get("trades", [])),
                bets={b["id"]: b["status"] for b in s.get("bets", [])}, paused=sorted(s.get("paused", {})))


def money(v):
    return ("+" if v > 0 else "-" if v < 0 else "") + f"${abs(v):,.2f}"


def changes(before):
    p, t, m, s = _read("portfolio.json"), _read("btc_trend.json"), _read("memes.json"), _read("sports.json")
    lines, counts = [], dict(trades=0, bets=0, won=0, lost=0, pnl=0.0)
    for x in p.get("open", []):
        if x["id"] not in before["open"] and x["id"] not in before["closed"]:
            lines.append(f"Bought {x['symbol']} (breakout) ${x['qty'] * x['entry']:,.2f}")
            counts["trades"] += 1
    for x in p.get("closed", []):
        if x["id"] not in before["closed"]:
            lines.append(f"Sold {x['symbol']} (breakout) {money(x['pnl'])}: {x['reason']}")
            counts["trades"] += 1
            counts["pnl"] += x["pnl"]
    for label, st, n in (("Bitcoin trend", t, before["trend"]), ("meme", m, before["memes"])):
        for x in st.get("trades", [])[n:]:
            coin = x.get("coin", "Bitcoin")
            if x["side"] == "Buy":
                lines.append(f"Bought {coin} ({label}) ${x['value']:,.2f}")
            else:
                lines.append(f"Sold {coin} ({label}) {money(x.get('pnl') or 0)}")
                counts["pnl"] += x.get("pnl") or 0
            counts["trades"] += 1
    for x in _read("stocks.json").get("trades", [])[before.get("stocks", 0):]:
        sym = x["symbol"].replace(".TO", "")
        lines.append(f"Bought {sym} (stocks) ${x['value']:,.2f}" if x["side"] == "Buy" else f"Sold {sym} (stocks) {money(x.get('pnl') or 0)}")
        counts["trades"] += 1
        counts["pnl"] += x.get("pnl") or 0
    for x in _read("daytrade.json").get("trades", [])[before.get("day", 0):]:
        sym = x["symbol"].replace(".TO", "")
        lines.append(f"Day trade: bought {sym} ${x['value']:,.2f}" if x["side"] == "Buy" else f"Day trade: sold {sym} {money(x.get('pnl') or 0)}")
        counts["trades"] += 1
        counts["pnl"] += x.get("pnl") or 0
    for b in s.get("bets", []):
        old = before["bets"].get(b["id"])
        if old is None:
            lines.append(f"Bet: {b['pick']} at {b['odds_decimal']:.2f} ({b['book']}), ${b['stake']:.2f}. {b['game']}")
            counts["bets"] += 1
        elif old == "open" and b["status"] == "settled":
            lines.append(f"{b['result']}: {b['pick']} {money(b['pnl'])}")
            counts["pnl"] += b["pnl"]
            counts["won"] += b["result"] == "Won"
            counts["lost"] += b["result"] == "Lost"
    for name in sorted(set(s.get("paused", {})) - set(before["paused"])):
        lines.append(f"Paused {name}: {s['paused'][name]['why']}")
    return lines, counts


def title_for(c):
    parts = []
    if c["bets"]:
        parts.append(f"{c['bets']} new bet{'s' * (c['bets'] > 1)}")
    if c["won"] or c["lost"]:
        parts.append(f"{c['won']} won, {c['lost']} lost")
    if c["trades"]:
        parts.append(f"{c['trades']} trade{'s' * (c['trades'] > 1)}")
    t = "Sharpline: " + ", ".join(parts) if parts else "Sharpline update"
    if c["pnl"]:
        t += f" ({money(c['pnl'])})"
    return t


def push(title, body, tags="chart_with_upwards_trend", priority="default", click=APP, actions=None):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print("NTFY_TOPIC not set; alert not sent:\n" + title + "\n" + body + ("\nActions: " + actions if actions else ""))
        return
    headers = {"Title": title.encode("ascii", "ignore").decode(), "Tags": tags, "Priority": priority, "Click": click}
    if actions:
        headers["Actions"] = actions.encode("ascii", "ignore").decode()
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), method="POST", headers=headers)
    try:
        urllib.request.urlopen(req, timeout=20).read()
        print("Alert sent: " + title)
    except Exception as ex:  # never fail a run over an alert
        print(f"Alert failed: {ex}")


def real_bet_alerts(before):
    """Real-money mode: one alert per new bet, with the real stake, the lowest odds worth taking,
    a button that opens the sportsbook and one that opens the app's "I placed it" form."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import risk as RISK
    import real as REAL
    money = RISK.extras()["money"]
    if money["mode"] != "real":
        return
    bank = REAL.bankroll(money["real_start"])
    s = _read("sports.json")
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/Toronto")
    except Exception:
        tz = None
    import datetime as dt
    for b in s.get("bets", []):
        if b["id"] in before["bets"] or b["status"] != "open":
            continue
        stake = round((b.get("stake_pct") or 0) / 100 * bank, 2)
        if stake < 1:
            push("Bet skipped: " + b["pick"], f"{b['game']}: the real stake would be under $1 with a ${bank:,.2f} bankroll.", tags="grey_question")
            continue
        ko = dt.datetime.fromisoformat(b["kickoff"].replace("Z", "+00:00"))
        w = ko.astimezone(tz) if tz else ko
        when = f"{w:%a %b} {w.day}, {w.hour % 12 or 12}:{w:%M %p}" + ("" if tz else " UTC")
        mn = b.get("min_odds")
        body = (f"{b['game']} ({b.get('sport', '')}), {when}\n"
                f"Bet ${stake:,.2f} on {b['pick']} at {b['book']}.\n"
                f"Desk price {b['odds_decimal']:.2f}." + (f" Take it at {mn:.2f} or better; below that, skip it." if mn else "") +
                "\nThen tap I placed it.")
        place = APP + "#place=" + urllib.parse.quote(b["id"])
        link = RISK.book_link(b["book"])
        acts = ([f"view, Open {b['book']}, {link}"] if link else []) + [f"view, I placed it, {place}"]
        push(f"Bet now: {b['pick']} {b['odds_decimal']:.2f}", body, tags="moneybag", priority="high",
             click=link or place, actions="; ".join(acts))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "send"
    if cmd == "snap":
        json.dump(snapshot(), open(SNAP, "w", encoding="utf-8"))
    elif cmd == "fail":
        hours = os.environ.get("ALERT_HOURS")  # hourly job: only alert at these UTC hours, so a broken source can't buzz every hour
        if hours and str(__import__("time").gmtime().tm_hour) not in hours.split(","):
            print("Failure alert skipped this hour.")
            return
        run = os.environ.get("RUN_URL", "")
        push("Sharpline: a run failed", "The desk couldn't finish its last run, so the app may show old numbers. "
             "It retries on the next schedule. Details: " + run, tags="warning", priority="high")
    else:
        if not os.path.exists(SNAP):
            print("No snapshot; nothing to compare.")
            return
        before = json.load(open(SNAP, encoding="utf-8"))
        try:
            real_bet_alerts(before)
        except Exception as ex:  # never fail a run over an alert
            print(f"Real bet alerts failed: {ex}")
        lines, counts = changes(before)
        if not lines:
            print("Nothing new; no alert.")
            return
        body = "\n".join(lines[:12]) + (f"\n...and {len(lines) - 12} more in the app." if len(lines) > 12 else "")
        push(title_for(counts), body)


if __name__ == "__main__":
    main()
