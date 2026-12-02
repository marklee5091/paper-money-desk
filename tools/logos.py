"""Team logos from ESPN's public team lists, cached in state/logos.json (refreshed weekly).

lookup(path, name) -> small logo URL or None. path is an ESPN league path like "basketball/nba".
Run via: python tools/run.py tools/logos.py   (refreshes the cache)
"""
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sports as S  # noqa: E402

CACHE = os.path.join(S.ROOT, "state", "logos.json")
MAX_AGE_DAYS = 7


def norm(name):
    return S._norm((name or "").replace("&", "and"))


def small(href):
    if href and href.startswith("https://a.espncdn.com/i/"):
        return "https://a.espncdn.com/combiner/i?img=" + href[len("https://a.espncdn.com"):] + "&w=80&h=80"
    return href


def leagues():
    return sorted({path for _, path in S.VALUE_SPORTS.values()} | {"football/nfl"})


def refresh():
    data = {"updated": S.now().isoformat(), "leagues": {}}
    for path in leagues():
        extra = "?limit=500" + ("&groups=50" if "college" in path else "")
        try:
            js = S.get_json(f"https://site.api.espn.com/apis/site/v2/sports/{path}/teams{extra}")
            teams = js["sports"][0]["leagues"][0]["teams"]
        except Exception as ex:
            print(f"Logos for {path} failed: {ex}")
            continue
        rows = []
        for t in teams:
            t = t["team"]
            logo = small((t.get("logos") or [{}])[0].get("href"))
            if logo:
                rows.append([norm(t.get("displayName")), norm(t.get("shortDisplayName")), (t.get("abbreviation") or "").upper(), logo])
        data["leagues"][path] = rows
        print(f"{path}: {len(rows)} logos")
    json.dump(data, open(CACHE, "w", encoding="utf-8"), separators=(",", ":"))
    return data


_cache = None


def load():
    global _cache
    if _cache is None:
        if os.path.exists(CACHE):
            _cache = json.load(open(CACHE, encoding="utf-8"))
            age = S.now() - dt.datetime.fromisoformat(_cache["updated"])
            if age.days >= MAX_AGE_DAYS or set(leagues()) - set(_cache["leagues"]):
                try:
                    _cache = refresh()
                except Exception:
                    pass
        else:
            _cache = refresh()
    return _cache


def lookup(path, name):
    rows = load()["leagues"].get(path) or []
    if not name:
        return None
    n, up = norm(name), name.strip().upper()
    for full, short, abbr, logo in rows:
        if n == full or n == short or up == abbr:
            return logo
    best = None
    for full, short, abbr, logo in rows:  # "Brighton and Hove Albion" vs "Brighton & Hove Albion", "Pacific" vs "Pacific Tigers"
        for k in (full, short):
            if k and len(k) >= 4 and (k in n or n in k) and (best is None or len(k) > best[0]):
                best = (len(k), logo)
    return best[1] if best else None


if __name__ == "__main__":
    refresh()
