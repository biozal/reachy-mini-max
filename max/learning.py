"""Max learns from conversation: after each exchange, decide what to add/update/delete in memory.

Why a separate step: a chat model asked to call a remember() tool will often just *say*
"I'll remember that" without calling it. So after Max has answered (in the background, so it
never slows him down), one small structured-output request looks at what was said plus the
related memories and returns {add, update, delete}. That covers "remember that ...",
"forget ...", corrections ("my favourite pizza is now Hawaiian") and things mentioned in passing.
"""
from __future__ import annotations

import json
import re
import threading

from openai import OpenAI

from . import config

_lock = threading.Lock()   # one learning step at a time, so updates don't race

SCHEMA = {
    "type": "object",
    "properties": {
        "add": {"type": "array", "items": {"type": "string"}},
        "update": {"type": "array", "items": {
            "type": "object",
            "properties": {"id": {"type": "integer"}, "text": {"type": "string"}},
            "required": ["id", "text"]}},
        "delete": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["add", "update", "delete"],
}

RULES = """\
You maintain the long-term memory of Max, a desk robot assistant. Look at what the speaker just \
said and decide what Max should remember. Output only JSON with "add", "update" and "delete".

Remember lasting facts: names and relationships, birthdays and important dates, preferences \
and favourites, plans with a date, where things are, household routines, answers to questions \
Max asked about the speaker, how the speaker wants Max to behave or answer from now on (e.g. \
"Aaron wants the weather in both Fahrenheit and Celsius."), and anything the speaker \
explicitly asks Max to remember.
Do NOT remember: questions, small talk, jokes, today's weather, news, sports scores, Max's own \
opinions, temporary states ("I'm tired"), or reminders/timers (Max handles those separately).

- Write each fact as one self-contained third-person sentence with names, e.g. "Sam's \
birthday is May 3rd." Resolve "I"/"my" to the speaker's name, and "my wife", "my daughter" etc. \
to names you find in the existing memories when you can.
- If Max had just asked the speaker something, read their message as the answer to it: \
"Journey, for sure" after "Who's your favorite band?" means "Aaron's favorite band is Journey." Keep \
every lasting detail in the answer (a favourite song mentioned along with the band, habits \
like when they get up, reasons) as its own fact.
- If the speaker is unknown, only keep facts that don't depend on who is speaking.
- If new information corrects or replaces an existing memory, put it in "update" with that \
memory's id instead of adding a new one.
- If the speaker asks Max to forget something, put the matching memory ids in "delete".
- Never add something that is already in the existing memories.
- When there is nothing to remember, return empty lists."""


def _parse(text: str) -> dict:
    """JSON from the model, repairing the odd broken \\u escape (e.g. around accented letters)."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return json.loads(re.sub(r"\\u(?![0-9a-fA-F]{4})", "", text))


def _decide(prompt: str) -> dict:
    """Ask the model for {add, update, delete}; one retry if the JSON comes back broken."""
    client = OpenAI(base_url=config.LLM_BASE_URL, api_key="lm-studio", timeout=60)
    for attempt in range(2):
        r = client.chat.completions.create(
            model=config.LLM_MODEL, temperature=0 if attempt == 0 else 0.3, max_tokens=400,
            reasoning_effort=config.LLM_REASONING,
            response_format={"type": "json_schema", "json_schema": {"name": "memory_ops", "strict": True, "schema": SCHEMA}},
            messages=[{"role": "system", "content": RULES}, {"role": "user", "content": prompt}])
        try:
            return _parse(r.choices[0].message.content)
        except json.JSONDecodeError as e:
            print(f"   [learning] unreadable answer ({e}); {'retrying' if attempt == 0 else 'giving up'}", flush=True)
    return {"add": [], "update": [], "delete": []}


def speaker_from(seen: str) -> str:
    """Who is talking, from the [Camera: ...] / [Voice: ...] notes (voice wins: it's the talker)."""
    m = re.search(r"\[Voice: the speaker sounds like ([^.\]]+)", seen or "") or \
        re.search(r"\[Conversation: you recognised (.+?) \d+ seconds ago", seen or "")
    if not m:
        m = re.search(r"\[Camera: the person in front of you is (?!someone)([^.\]]+)", seen or "")
    if m:
        return m.group(1).strip()
    # A desk robot mostly talks to its owner; say so, but flag that it isn't confirmed.
    return f"{config.OWNER} (probably; not confirmed by camera or voice)"


def _confirmed(seen: str) -> bool:
    """Did the camera or voice note actually name the speaker?"""
    return bool(re.search(r"\[Voice: the speaker sounds like |\[Camera: the person in front of you is (?!someone)"
                          r"|\[Conversation: you recognised ", seen or ""))


def learn(user_text: str, max_reply: str, seen: str = "", max_before: str = "") -> dict | None:
    """Update memory from one exchange. Returns the operations applied (or None if skipped).
    max_before: what Max said just before, so an answer to his question can be understood."""
    answering = max_before.strip().endswith("?")
    if len(user_text.split()) < (1 if answering else 3):
        return None
    from .memory import get_memory
    mem = get_memory()
    speaker = speaker_from(seen)
    with _lock:
        related = mem.search((max_before[-200:] + " " + user_text) if answering else user_text,
                             k=8, min_sim=0.45, include_pinned=True)
        known = "\n".join(f"[{h['id']}] {h['text']}" for h in related) or "(none)"
        before = f"Max had just said: {json.dumps(max_before[-300:], ensure_ascii=False)}\n" if max_before else ""
        prompt = (f"Speaker: {speaker}\nExisting related memories:\n{known}\n\n{before}"
                  f"The speaker just said: {json.dumps(user_text, ensure_ascii=False)}\n"
                  f"Max replied: {json.dumps(max_reply, ensure_ascii=False)}")
        ops = _decide(prompt)
        valid = {h["id"] for h in related}       # only touch memories we showed it
        done = {"add": [], "update": [], "delete": []}
        for fid in ops.get("delete", []):
            if fid in valid and (gone := mem.delete(fid)):
                done["delete"].append(gone)
        for u in ops.get("update", []):
            if u.get("id") in valid and u.get("text", "").strip():
                mem.update(u["id"], u["text"])
                done["update"].append(u["text"])
        for fact in ops.get("add", []):
            if fact.strip() and mem.remember(fact, about=speaker.split(" (")[0], source="learned")["action"] != "unchanged":
                done["add"].append(fact)
    for kind, icon in (("add", "+"), ("update", "~"), ("delete", "-")):
        for f in done[kind]:
            print(f"   🧠 {icon} {f}", flush=True)
    return done


def learn_async(user_text: str, max_reply: str, seen: str = "", max_before: str = "") -> None:
    """learn() in the background; errors are logged, never raised."""
    def run():
        if getattr(config, "LOG_CONVERSATIONS", True):
            try:
                from .memory import get_memory
                get_memory().log_exchange(speaker_from(seen).split(" (")[0] if _confirmed(seen) else "",
                                          user_text, max_reply)
            except Exception as e:
                print(f"   [conversation log] {e}", flush=True)
        if not getattr(config, "LEARN_FROM_CONVERSATION", True):
            return
        try:
            learn(user_text, max_reply, seen, max_before)
        except Exception as e:
            print(f"   [learning] {e}", flush=True)
    threading.Thread(target=run, daemon=True).start()
