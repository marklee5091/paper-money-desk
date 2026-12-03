"""Real-money bets Mark placed himself, mirrored from the desk's paper bets.

The desk never places real bets. When Mark places one in his sportsbook app, he taps "I placed it" in the app,
which opens a GitHub issue ("Real bet") with the odds and stake he actually got. This file records it in
state/real.json. Results come from the matching paper bet (same game, same pick), so nothing else is fetched.

  python tools/real.py from-issue    (reads ISSUE_BODY: "bet: <id>", "odds: 2.45", "stake: 10" or "remove: <id>")
"""
import datetime as dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "state", "real.json")
SPORTS = os.path.join(ROOT, "state", "sports.json")


def load():
    try:
        return json.load(open(PATH, encoding="utf-8"))
    except (OSError, ValueError):
        return {"bets": []}


def save(r):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    json.dump(r, open(PATH, "w", encoding="utf-8"), indent=1)


def paper_bets():
    try:
        s = json.load(open(SPORTS, encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {b["id"]: b for b in s.get("bets", []) + s.get("voided", [])}


def resolved(r=None, paper=None):
    """Real bets with their result taken from the paper bet."""
    r = r or load()
    paper = paper if paper is not None else paper_bets()
    out = []
    for x in r["bets"]:
        b = paper.get(x["id"], {})
        res = b.get("result") if b.get("status") == "settled" else ""
        pnl = 0.0
        if res == "Won":
            pnl = round(x["stake"] * (x["odds"] - 1), 2)
        elif res == "Lost":
            pnl = -x["stake"]
        out.append(dict(x, status="Settled" if res else "Open", result=res or "Pending", pnl=pnl,
                        pick=b.get("pick", "?"), game=b.get("game", "?"), book=b.get("book", "?"),
                        kickoff=b.get("kickoff", ""), sport=b.get("sport", "")))
    return out


def bankroll(start, rows=None):
    rows = rows if rows is not None else resolved()
    return round(start + sum(x["pnl"] for x in rows), 2)


def parse(body):
    kv = {}
    for line in (body or "").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            kv[k.strip().lower()] = v.strip()
    return kv


def from_issue(body):
    kv, r, paper = parse(body), load(), paper_bets()
    if kv.get("remove"):
        before = len(r["bets"])
        r["bets"] = [x for x in r["bets"] if x["id"] != kv["remove"]]
        save(r)
        return f"Removed the real bet on {kv['remove']}." if len(r["bets"]) < before else "No real bet with that id."
    bid = kv.get("bet", "")
    if bid not in paper:
        return f"Unknown bet id: {bid!r}. Nothing saved."
    try:
        odds, stake = float(kv.get("odds", "")), float(kv.get("stake", ""))
    except ValueError:
        return "Odds and stake must be numbers. Nothing saved."
    if not (1.01 <= odds <= 1000 and 0 < stake <= 100000):
        return "Odds or stake out of range. Nothing saved."
    r["bets"] = [x for x in r["bets"] if x["id"] != bid]
    r["bets"].append(dict(id=bid, odds=round(odds, 3), stake=round(stake, 2),
                          placed=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")))
    save(r)
    b = paper[bid]
    return f"Saved real bet: {b['pick']} at {odds:.2f}, ${stake:.2f} ({b['book']})."


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "from-issue":
        print(from_issue(os.environ.get("ISSUE_BODY", "")))
    else:
        print(json.dumps(resolved(), indent=1))
