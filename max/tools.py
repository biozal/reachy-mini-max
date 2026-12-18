"""Max's internet tools. Only the search words / town name / URL ever leave the Mac."""
from __future__ import annotations

import json
from datetime import datetime

import httpx

from . import config

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15"}

WMO = {0: "clear sky", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
       61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "rain showers",
       81: "rain showers", 82: "violent rain showers", 85: "snow showers", 86: "heavy snow showers",
       95: "thunderstorms", 96: "thunderstorms with hail", 99: "thunderstorms with hail"}

_TEAM_NAMES = ", ".join(t.get("name", k) for k, t in config.FAVORITE_TEAMS.items()) or "none set up"
_TEAM_EXAMPLE = " or ".join(repr(t["aliases"][0].title()) for t in config.FAVORITE_TEAMS.values()) or "'Packers'"

TOOLS = [
    {"type": "function", "function": {
        "name": "system_status",
        "description": "Live readings from the computer you run on: CPU, memory and storage in use, uptime, the AI "
                       "models loaded right now and how much memory they take, and your own CPU and memory use. "
                       "ALWAYS use for any question about the computer, the Mac, CPU, memory, RAM, disk, storage, "
                       "load, how hard it's working, or how much you are using. Never guess these numbers.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "about_myself",
        "description": "How you, Max, are built: your body, which AI model does each job (brain, hearing, voice, "
                       "eyes, voice and face recognition, memory), what you remember, and your code. ALWAYS use "
                       "when asked what you run on, what models you use, how you work, how you're programmed, or "
                       "what you're made of. Never guess about yourself.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "get_weather",
        "description": "Current weather and the forecast for the next few days for a place. "
                       "ALWAYS use for any question about weather, temperature, tonight's low, rain, snow, or whether to bring an umbrella or jacket. Never answer weather questions without calling this.",
        "parameters": {"type": "object", "properties": {
            "location": {"type": "string", "description": "Town and state or country, e.g. 'Portland, Oregon'. "
                                                          "Leave empty for the owner's home town (" + config.HOME_LOCATION + ")."}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "web_search",
        "description": "Search the internet. Use for news, recent events, sports scores, facts you're unsure of, "
                       "opening hours, prices, or anything that may have changed after your training.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to search for"},
            "news": {"type": "boolean", "description": "True to search recent news articles"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "team_update",
        "description": "Live info on the owner's favourite teams (" + _TEAM_NAMES + "): record, standing, "
                       "live score, last game result, recent results, next games with time and TV channel, "
                       "and the latest news headlines. Use for ANY question about these teams.",
        "parameters": {"type": "object", "properties": {
            "team": {"type": "string", "description": "Which team, e.g. " + _TEAM_EXAMPLE}}, "required": ["team"]}}},
    {"type": "function", "function": {
        "name": "set_reminder",
        "description": "Set a spoken reminder at a specific date/time. Max will say it out loud then.",
        "parameters": {"type": "object", "properties": {
            "when": {"type": "string", "description": "Local date and time, ISO 8601, e.g. 2026-12-15T18:00"},
            "message": {"type": "string", "description": "What the reminder is about"}},
            "required": ["when", "message"]}}},
    {"type": "function", "function": {
        "name": "set_timer",
        "description": "Start a countdown timer (e.g. cooking). Max announces it when it ends.",
        "parameters": {"type": "object", "properties": {
            "minutes": {"type": "number"}, "label": {"type": "string", "description": "e.g. 'pizza'"}},
            "required": ["minutes"]}}},
    {"type": "function", "function": {
        "name": "list_reminders",
        "description": "List upcoming reminders and timers.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "cancel_reminder",
        "description": "Cancel a reminder or timer by id or by words in its message ('all' cancels everything).",
        "parameters": {"type": "object", "properties": {"id_or_text": {"type": "string"}}, "required": ["id_or_text"]}}},
    {"type": "function", "function": {
        "name": "ask_hermes",
        "description": "Hand the request to your deeper, smarter brain (Hermes). Use it "
                       "for planning, thorough multi-step research, writing something longer, careful "
                       "reasoning or math, or anything you're not confident about. It takes a while; it "
                       "answers directly. Don't use it for simple chat, weather, or team scores.",
        "parameters": {"type": "object", "properties": {
            "request": {"type": "string", "description": "The full request, with any needed context"}},
            "required": ["request"]}}},
    {"type": "function", "function": {
        "name": "recall",
        "description": "Search your long-term memory (facts you were told, and past conversations) for "
                       "something. Use it when asked what you remember, what someone said or what you talked "
                       "about, or for personal details that aren't in your notes.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to look for, e.g. 'Sam birthday' or 'the movie we discussed'"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "conversation_log",
        "description": "What was said on a given day (your conversation log). Use it for 'what did we talk "
                       "about yesterday / this morning / on Monday'. Work out the date from the current date.",
        "parameters": {"type": "object", "properties": {
            "date": {"type": "string", "description": "The day, YYYY-MM-DD"}},
            "required": ["date"]}}},
    {"type": "function", "function": {
        "name": "read_webpage",
        "description": "Read the main text of a web page, e.g. a search result, when the snippet isn't enough.",
        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
]

HOME_ALIASES = {"home", "here", "my home", "my house", "my location", "current location", "local",
                "my town", "where i am", "where i live", "owner's home town", "home town", "hometown"}

FILLERS = {"get_weather": "Let me check the weather!", "web_search": "Ooh, let me look that up!",
           "read_webpage": "Reading that now.",
           "team_update": "Ooh, let me check on the team!",
           "recall": "Let me search my memory banks!", "conversation_log": "Checking my logs!", "search_docs": "Checking the docs!",
           "ask_hermes": "Hmm, let me think about that one.", "ask_codex": "Okay, asking Codex!",
           "system_status": "Checking my vitals!", "about_myself": "Running a self-diagnostic!"}


def _geocode(location: str) -> dict | None:
    """Town name or US ZIP -> Open-Meteo place (lat/lon), preferring a matching state/country."""
    if location.strip().isdigit() and len(location.strip()) == 5:   # US ZIP code
        r = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                      params={"name": location.strip(), "count": 1, "countryCode": "US"}, timeout=10).json()
        return (r.get("results") or [None])[0]
    parts = [p.strip() for p in location.split(",") if p.strip()]
    r = httpx.get("https://geocoding-api.open-meteo.com/v1/search",
                  params={"name": parts[0], "count": 10, "language": "en"}, timeout=10).json()
    results = r.get("results") or []
    if len(parts) > 1:  # prefer a match on state / country
        hint = parts[1].lower()
        for res in results:
            if hint in (res.get("admin1", "") + " " + res.get("country", "") + " " + res.get("country_code", "")).lower():
                return res
    return results[0] if results else None


def get_weather(location: str = "") -> str:
    """LLM tool: current weather and 3-day forecast (owner's home if no place is given)."""
    loc = location.strip().lower()
    home_town = config.HOME_LOCATION.split(",")[0].strip().lower()
    if (loc in HOME_ALIASES or any(w in loc for w in ("home", config.OWNER.lower(), "my ", "owner"))
            or (home_town and loc.split(",")[0].strip() == home_town)):
        location = ""   # the owner's home: use the ZIP if there is one (more precise)
    location = location or config.HOME_ZIP or config.HOME_LOCATION
    place = _geocode(location)
    if not place:
        return f"Couldn't find a place called {location}."
    r = httpx.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": place["latitude"], "longitude": place["longitude"],
        "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,relative_humidity_2m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "hourly": "temperature_2m,weather_code",
        "temperature_unit": config.TEMPERATURE_UNIT, "wind_speed_unit": "mph",
        "timezone": "auto", "forecast_days": 3}, timeout=10).json()
    c, d = r["current"], r["daily"]
    unit = "°F" if config.TEMPERATURE_UNIT == "fahrenheit" else "°C"
    out = {
        "place (mention it if it is not the owner's home town)": f"{place['name']}, {place.get('admin1', '')}, {place.get('country', '')}",
        "now": f"{c['temperature_2m']:.0f}{unit} (feels like {c['apparent_temperature']:.0f}{unit}), "
               f"{WMO.get(c['weather_code'], 'unknown')}, wind {c['wind_speed_10m']:.0f} mph, "
               f"humidity {c['relative_humidity_2m']}%",
        "forecast": [
            f"{datetime.fromisoformat(day).strftime('%A')}: {WMO.get(code, '?')}, high {hi:.0f}{unit}, "
            f"low {lo:.0f}{unit}, {rain}% chance of rain"
            for day, code, hi, lo, rain in zip(d["time"], d["weather_code"], d["temperature_2m_max"],
                                               d["temperature_2m_min"], d["precipitation_probability_max"])],
        "next_hours": [f"{datetime.fromisoformat(t).strftime('%-I %p')}: {temp:.0f}{unit}, {WMO.get(code, '?')}"
                       for t, temp, code in list(zip(r["hourly"]["time"], r["hourly"]["temperature_2m"],
                                                     r["hourly"]["weather_code"]))
                       if t >= c["time"]][:24:3],
    }
    return json.dumps(out)


def web_search(query: str, news: bool = False) -> str:
    """LLM tool: DuckDuckGo web or news search, top results as JSON."""
    from ddgs import DDGS
    with DDGS() as ddgs:
        hits = list(ddgs.news(query, max_results=5) if news else ddgs.text(query, max_results=6))
    if not hits:
        return "No results."
    return json.dumps([{"title": h.get("title"), "snippet": h.get("body") or h.get("excerpt"),
                        "url": h.get("href") or h.get("url"), "date": h.get("date")} for h in hits])


def read_webpage(url: str) -> str:
    """LLM tool: main text of a web page (first 6000 characters)."""
    import trafilatura
    html = httpx.get(url, headers=UA, timeout=15, follow_redirects=True).text
    text = trafilatura.extract(html) or ""
    return text[:6000] or "Couldn't read that page."


def recall(query: str) -> str:
    """LLM tool: search Max's long-term memory: facts, then past conversations."""
    from .memory import get_memory
    mem = get_memory()
    vec = mem.query_vector(query)
    facts = mem.search(query, k=8, min_sim=0.45, include_pinned=True, vec=vec)
    talks = mem.search_conversations(query, k=5, vec=vec) if vec is not None else []
    out = {}
    if facts:
        out["facts"] = [h["text"] for h in facts]
    if talks:
        out["past conversations"] = talks
    return json.dumps(out) if out else "Nothing in memory about that."


def conversation_log(date: str) -> str:
    """LLM tool: the exchanges on one day (YYYY-MM-DD)."""
    from datetime import datetime, timedelta
    from .memory import get_memory
    try:
        day = datetime.strptime(date.strip()[:10], "%Y-%m-%d")
    except ValueError:
        return "Give the date as YYYY-MM-DD."
    rows = get_memory().conversations_between(day.timestamp(), (day + timedelta(days=1)).timestamp())
    return "\n".join(rows) if rows else f"No conversations logged on {date}."


def _docs_tool() -> dict | None:
    """The search_docs tool, described by the sources studied (None if there are none)."""
    sources = doc_sources()
    if not sources:
        return None
    what = "; ".join(s.get("description") or s["name"] for s in sources)
    return {"type": "function", "function": {
        "name": "search_docs",
        "description": "Search the documentation you have studied: " + what + ". Use it for any "
                       "question about these topics, before answering from memory, and explain the "
                       "answer conversationally (no code read aloud unless asked).",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to look up, as a specific question or keywords"}},
            "required": ["query"]}}}


def doc_sources() -> list[dict]:
    """Documentation sources Max has studied (knowledge/local/sources.json, from ingest_docs.py)."""
    p = config.KNOWLEDGE_DIR / "local" / "sources.json"
    try:
        return json.loads(p.read_text()) if p.exists() else []
    except Exception:
        return []


def search_docs(query: str) -> str:
    """LLM tool: the documentation sections closest to query."""
    from .memory import get_memory
    mem = get_memory()
    vec = mem.query_vector(query)
    hits = mem.search_knowledge(vec, "doc", 5, 0.5, query=query) if vec is not None else []
    return "\n\n".join(h["text"] for h in hits) if hits else "Nothing relevant in the documentation."


def run_tool(name: str, args_json: str) -> str:
    """Run a tool call from the LLM; errors come back as text for the LLM to handle."""
    from .sports import team_update
    from . import reminders
    from .self_status import about_myself, system_status
    fn = {"system_status": system_status, "about_myself": about_myself, "get_weather": get_weather, "web_search": web_search, "read_webpage": read_webpage,
          "team_update": team_update, "set_reminder": reminders.set_reminder,
          "set_timer": reminders.set_timer, "list_reminders": reminders.list_reminders,
          "cancel_reminder": reminders.cancel_reminder,
          "recall": recall, "conversation_log": conversation_log, "search_docs": search_docs}.get(name)
    if fn is None:
        return f"Unknown tool {name}"
    try:
        args = json.loads(args_json or "{}")
        print(f"\n   🌐 {name}({args})", flush=True)
        return fn(**args)
    except Exception as e:
        return f"Tool error: {e}"


_dt = _docs_tool()
if _dt:
    TOOLS.append(_dt)
