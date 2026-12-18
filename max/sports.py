"""Live info about the owner's favourite teams from ESPN's public feeds (no account needed).

Teams are set in max/profile.py (FAVORITE_TEAMS). A background thread keeps a short summary
fresh, which goes into Max's prompt so quick questions don't need a lookup.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

import httpx

from . import config

ESPN = "https://site.api.espn.com/apis/site/v2/sports/football"


def _get(path: str, **params) -> dict:
    """GET from ESPN's public football API."""
    return httpx.get(f"{ESPN}/{path}", params=params, timeout=10).json()


def _local(iso: str) -> str:
    """ESPN UTC timestamp -> local 'Saturday December 20 at 3:30 PM'."""
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    return dt.strftime("%A %B %-d at %-I:%M %p")


def _game(event: dict, team_id: str) -> dict:
    """Summarise one game from the team's point of view (opponent, score, result, TV)."""
    comp = event["competitions"][0]
    status = comp["status"]["type"]
    sides = {}
    for c in comp["competitors"]:
        mine = str(c["team"]["id"]) == str(team_id)
        score = c.get("score")
        score = score.get("displayValue") if isinstance(score, dict) else score
        sides["us" if mine else "them"] = {"name": c["team"]["displayName"], "score": score,
                                          "home": c.get("homeAway") == "home", "winner": c.get("winner")}
    us, them = sides.get("us", {}), sides.get("them", {})
    g = {"opponent": them.get("name"), "where": "home" if us.get("home") else "away",
         "when": _local(event["date"]), "status": status.get("description"), "name": event.get("name")}
    if status.get("completed") or status.get("state") == "in":
        g["score"] = f"{us.get('score')}-{them.get('score')}"
        if status.get("completed"):
            g["result"] = "won" if us.get("winner") else "lost"
    tv = [b.get("media", {}).get("shortName") for b in comp.get("broadcasts", []) if b.get("media")]
    if tv:
        g["tv"] = ", ".join(tv)
    return g


def _schedule(league: str, team_id: str) -> list[dict]:
    """Regular season + postseason games for a team, by date."""
    events = []
    for st in (2, 3):  # regular season + postseason
        try:
            events += _get(f"{league}/teams/{team_id}/schedule", seasontype=st).get("events", [])
        except Exception:
            pass
    return sorted({e["id"]: e for e in events}.values(), key=lambda e: e["date"])


def _news(league: str, team_id: str, team_name: str, n: int = 6) -> list[str]:
    """Latest headlines about the team."""
    heads = []
    try:
        arts = _get(f"{league}/news", limit=50).get("articles", [])
        heads = [f"{a['headline']} ({a.get('published', '')[:10]})" for a in arts
                 if any(str(c.get("teamId")) == str(team_id) for c in a.get("categories", []))]
    except Exception:
        pass
    if len(heads) < 3:  # top up with a general news search
        try:
            from ddgs import DDGS
            with DDGS() as d:
                heads += [f"{h['title']} ({(h.get('date') or '')[:10]}, {h.get('source', '')})"
                          for h in d.news(team_name, max_results=n)]
        except Exception:
            pass
    return heads[:n]


def team_report(team_key: str, include_news: bool = True) -> dict:
    """Everything Max knows about a team right now: record, live game, last/next games, news."""
    t = config.FAVORITE_TEAMS[team_key]
    info = _get(f"{t['league']}/teams/{t['id']}")["team"]
    report = {"team": info["displayName"],
              "record": (info.get("record", {}).get("items") or [{}])[0].get("summary"),
              "standing": info.get("standingSummary")}
    events = _schedule(t["league"], t["id"])
    done = [e for e in events if e["competitions"][0]["status"]["type"].get("completed")]
    live = [e for e in events if e["competitions"][0]["status"]["type"].get("state") == "in"]
    upcoming = [e for e in events if e["competitions"][0]["status"]["type"].get("state") == "pre"]
    if live:
        report["LIVE_NOW"] = _game(live[0], t["id"])
    if done:
        report["last_game"] = _game(done[-1], t["id"])
        report["recent_results"] = [f"{g['result']} {g['score']} vs {g['opponent']}"
                                    for g in (_game(e, t["id"]) for e in done[-5:])]
    if upcoming:
        report["next_game"] = _game(upcoming[0], t["id"])
        report["upcoming"] = [f"{g['when']}: vs {g['opponent']} ({g['where']})"
                              for g in (_game(e, t["id"]) for e in upcoming[1:4])]
    else:
        report["next_game"] = "No more games scheduled this season (yet)."
    if include_news:
        report["latest_news"] = _news(t["league"], t["id"], info["displayName"])
    return report


def match_team(name: str) -> str | None:
    """Which favourite team a name refers to (by alias), if any."""
    name = (name or "").lower()
    for key, t in config.FAVORITE_TEAMS.items():
        if any(alias in name for alias in t["aliases"]):
            return key
    return None


def team_update(team: str) -> str:
    """LLM tool: JSON report on one favourite team."""
    key = match_team(team)
    if key is None:
        return ("That isn't one of the teams I track. Use web_search for other teams. "
                f"Tracked teams: {', '.join(t['aliases'][0] for t in config.FAVORITE_TEAMS.values())}")
    return json.dumps(team_report(key))


# --- Background "fan brain": keeps a short summary fresh so Max always knows the basics ---
_summary = {"text": "", "at": 0.0}


def _refresh() -> None:
    """Rebuild the short team summary used in Max's prompt."""
    lines = []
    for key in config.FAVORITE_TEAMS:
        try:
            r = team_report(key, include_news=False)
            line = f"{r['team']}: record {r['record']}" + (f", {r['standing']}" if r.get("standing") else "")
            if "LIVE_NOW" in r:
                g = r["LIVE_NOW"]
                line += f". PLAYING RIGHT NOW vs {g['opponent']}, score {g.get('score')} ({g['status']})"
            if isinstance(r.get("last_game"), dict):
                g = r["last_game"]
                line += f". Last game: {g['result']} {g['score']} vs {g['opponent']} ({g['when']})"
            if isinstance(r.get("next_game"), dict):
                g = r["next_game"]
                line += f". Next game: vs {g['opponent']} ({g['where']}) {g['when']}" + (f" on {g['tv']}" if g.get("tv") else "")
            lines.append(line + ".")
        except Exception as e:
            lines.append(f"{config.FAVORITE_TEAMS[key]['aliases'][0]}: couldn't update ({e}).")
    _summary.update(text="\n".join(lines), at=time.time())


def start_background_updates(every_minutes: float = 15) -> None:
    """Refresh the team summary every few minutes in the background."""
    def loop():
        while True:
            _refresh()
            time.sleep(every_minutes * 60)
    threading.Thread(target=loop, daemon=True).start()


def summary() -> str:
    """The team summary for the prompt ('' until the first refresh)."""
    if not _summary["text"]:
        return ""
    # A fixed clock time, not "N min ago": this sits in the system prompt, and text that changes
    # every minute breaks the model's prompt cache (2-3 s of re-reading per reply).
    at = time.strftime("%-I:%M %p", time.localtime(_summary["at"]))
    return f"Latest on {config.OWNER}'s teams (as of {at}):\n{_summary['text']}"
