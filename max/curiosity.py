"""Max gets to know people: now and then he asks one question from knowledge/get_to_know.json.

How it fits together:
  - brain.py asks offer(speaker, ...) before each reply. When the moment allows it, it returns a
    question, and the reply gets a note: "if this is casual chat, end by asking this, in your own
    words". The model decides whether the moment is right.
  - If the reply really ended with a question, asked() records it (meta table, per person) and
    starts the cooldown, so the same question is never asked twice.
  - The answer comes in the next message. learning.py sees what Max just asked and turns the
    answer into facts about that person, which are recalled whenever they're relevant.
Questions already answered in the typed interview (scripts/interview.py), or whose answer Max
already has in memory, are skipped.
"""
from __future__ import annotations

import json
import random
import re
import time

from . import config

ASK_ME_RE = re.compile(r"\b(ask me (something|anything|a question)|get to know me|quiz me about me)\b", re.I)


def _bank() -> list[dict]:
    try:
        return json.loads((config.KNOWLEDGE_DIR / "get_to_know.json").read_text())["questions"]
    except Exception as e:
        print(f"   [curiosity] no question bank ({e})", flush=True)
        return []


def _meta(mem, key: str, default):
    with mem._lock:
        row = mem.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def _set_meta(mem, key: str, value) -> None:
    with mem._lock, mem.db:
        mem.db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, json.dumps(value)))


def _already_known(mem, name: str, q: str) -> bool:
    """Does Max already hold a fact that answers this (e.g. 'Aaron's favorite band is Journey')?"""
    try:
        hits = mem.search(f"{name}: {q}", k=3, min_sim=config.GET_TO_KNOW_KNOWN_SIM, include_pinned=True)
    except Exception:
        return False
    return any(name.lower() in h["text"].lower() for h in hits)


def offer(name: str, is_owner: bool, user_text: str, turns_so_far: int) -> dict | None:
    """A question to ask this person now, or None. Never for an unidentified speaker."""
    if not getattr(config, "GET_TO_KNOW", True) or not name:
        return None
    from .memory import get_memory
    mem = get_memory()
    key = name.lower()
    forced = bool(ASK_ME_RE.search(user_text))
    if not forced:
        last = _meta(mem, f"get_to_know_last:{key}", 0)
        wait = (config.GET_TO_KNOW_MINUTES if is_owner else config.GET_TO_KNOW_GUEST_MINUTES) * 60
        if time.time() - last < wait or turns_so_far < config.GET_TO_KNOW_AFTER_TURNS:
            return None
        if len(user_text.split()) < 3 or "?" in user_text:   # they asked something: just answer
            return None
    asked = _meta(mem, f"get_to_know_asked:{key}", {})
    interviewed = set(_meta(mem, f"interview_done:{key}", []))
    todo = [q for q in _bank() if q["id"] not in asked and q.get("interview") not in interviewed
            and (is_owner or q.get("guest"))]
    random.shuffle(todo)
    for q in todo[:6]:                       # a few tries; skip what memory already answers
        if _already_known(mem, name, q["q"]):
            asked[q["id"]] = "known"
            continue
        _set_meta(mem, f"get_to_know_asked:{key}", asked)
        return {**q, "forced": forced}
    _set_meta(mem, f"get_to_know_asked:{key}", asked)
    return None


def note(name: str, q: dict) -> str:
    """The private note that goes in front of the message."""
    if q.get("forced"):
        return (f"[Get to know {name}: they asked you to ask them something. Ask this, in your own words "
                f"and voice: \"{q['q']}\"]\n")
    return (f"[Get to know {name}: if this is relaxed chat (not a request, not bad news), react to what they "
            f"said, then end with this question in your own words, because you're genuinely curious: "
            f"\"{q['q']}\". If the moment isn't right, don't ask it.]\n")


def asked(name: str, q: dict, reply: str) -> bool:
    """Record the question if the reply actually asked something; returns whether it did."""
    if not reply.strip().rstrip('"\'').endswith("?"):   # it has to end on the question
        return False
    from .memory import get_memory
    mem = get_memory()
    key = name.lower()
    done = _meta(mem, f"get_to_know_asked:{key}", {})
    done[q["id"]] = time.time()
    _set_meta(mem, f"get_to_know_asked:{key}", done)
    _set_meta(mem, f"get_to_know_last:{key}", time.time())
    print(f"   🙋 asked {name}: {q['q']}", flush=True)
    return True
