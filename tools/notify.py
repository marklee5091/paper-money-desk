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
                trend=len(t.get("trades", [])), memes=len(m.get("trades", [])),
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
        parts.append(f"{c['trades']} crypto trade{'s' * (c['trades'] > 1)}")
    t = "Sharpline: " + ", ".join(parts) if parts else "Sharpline update"
    if c["pnl"]:
        t += f" ({money(c['pnl'])})"
    return t


def push(title, body, tags="chart_with_upwards_trend", priority="default"):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        print("NTFY_TOPIC not set; alert not sent:\n" + title + "\n" + body)
        return
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=body.encode("utf-8"), method="POST", headers={
        "Title": title.encode("ascii", "ignore").decode(), "Tags": tags, "Priority": priority, "Click": APP})
    try:
        urllib.request.urlopen(req, timeout=20).read()
        print("Alert sent: " + title)
    except Exception as ex:  # never fail a run over an alert
        print(f"Alert failed: {ex}")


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
        lines, counts = changes(json.load(open(SNAP, encoding="utf-8")))
        if not lines:
            print("Nothing new; no alert.")
            return
        body = "\n".join(lines[:12]) + (f"\n...and {len(lines) - 12} more in the app." if len(lines) > 12 else "")
        push(title_for(counts), body)


if __name__ == "__main__":
    main()
