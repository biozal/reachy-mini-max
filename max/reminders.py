"""Spoken reminders and timers, used as LLM tools. Stored in data/reminders.json (git-ignored)
so they survive restarts; the main loop polls has_due()/pop_due() and announces them."""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "data" / "reminders.json"
_lock = threading.Lock()


def _load() -> list[dict]:
    """All stored reminders/timers."""
    try:
        return json.loads(FILE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save(items: list[dict]) -> None:
    """Store reminders/timers."""
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(items, indent=1))


def _fmt(ts: float) -> str:
    """Friendly 'today at 6:00 PM' style time."""
    dt = datetime.fromtimestamp(ts)
    day = "today" if dt.date() == datetime.now().date() else (
        "tomorrow" if dt.date() == (datetime.now() + timedelta(days=1)).date() else dt.strftime("%A %B %-d"))
    return f"{day} at {dt.strftime('%-I:%M %p')}"


def set_reminder(when: str, message: str) -> str:
    """LLM tool: remind at an ISO date/time."""
    try:
        dt = datetime.fromisoformat(when.strip())
    except ValueError:
        return f"Couldn't understand the time {when!r}; use ISO format like 2026-12-15T18:00."
    if dt.timestamp() < time.time() - 60:
        return f"That time ({_fmt(dt.timestamp())}) is in the past. Ask them to clarify."
    item = {"id": uuid.uuid4().hex[:6], "at": dt.timestamp(), "message": message, "kind": "reminder"}
    with _lock:
        items = _load(); items.append(item); _save(items)
    return json.dumps({"ok": True, "will_remind": _fmt(item["at"]), "message": message})


def set_timer(minutes: float, label: str = "") -> str:
    """LLM tool: countdown timer in minutes."""
    item = {"id": uuid.uuid4().hex[:6], "at": time.time() + float(minutes) * 60,
            "message": label or "timer", "kind": "timer", "minutes": minutes}
    with _lock:
        items = _load(); items.append(item); _save(items)
    return json.dumps({"ok": True, "timer_minutes": minutes, "label": label, "goes_off": _fmt(item["at"])})


def list_reminders() -> str:
    """LLM tool: upcoming reminders and timers."""
    items = sorted(_load(), key=lambda i: i["at"])
    if not items:
        return "No reminders or timers set."
    return json.dumps([{"id": i["id"], "kind": i["kind"], "when": _fmt(i["at"]), "message": i["message"]}
                       for i in items])


def cancel_reminder(id_or_text: str) -> str:
    """LLM tool: cancel by id, by words in the message, or 'all'."""
    key = id_or_text.lower().strip()
    with _lock:
        items = _load()
        keep = [i for i in items if not (i["id"] == key or key in i["message"].lower()
                                         or (key in ("all", "everything")))]
        _save(keep)
    n = len(items) - len(keep)
    return f"Cancelled {n}." if n else "Didn't find a matching reminder."


def pop_due() -> list[dict]:
    """Remove and return reminders/timers that are due now."""
    now = time.time()
    with _lock:
        items = _load()
        due = [i for i in items if i["at"] <= now]
        if due:
            _save([i for i in items if i["at"] > now])
    return due


def has_due() -> bool:
    """Whether anything is due now (cheap check for the main loop)."""
    now = time.time()
    return any(i["at"] <= now for i in _load())
