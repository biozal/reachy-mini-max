"""Bridge from Max to Hermes Agent (his "deep brain") over its local OpenAI-compatible API.

Two agents:
  local  -> Hermes default profile on the local 31B model (port 8642)
  codex  -> Hermes "codex" profile on OpenAI Codex, used ONLY when the owner says "Codex"

Both are served by one `hermes gateway run` (see README). The API key is read from
config.HERMES_KEY_FILE (git-ignored).
"""
from __future__ import annotations

import queue
import threading
from datetime import date
from pathlib import Path
from typing import Iterator

import httpx
from openai import OpenAI

from . import config

STILL_THINKING = object()  # sentinel yielded when Hermes is slow, so Max can say something

SPOKEN_STYLE = (f"[You are answering through Max, {config.OWNER}'s small desk robot, and your reply will be "
                "SPOKEN ALOUD. Reply in plain conversational sentences, usually 1-4, no markdown, "
                "lists, URLs or emojis.]\n")


def _key() -> str:
    """The API key Hermes' server expects (from the git-ignored key file)."""
    return Path(config.HERMES_KEY_FILE).expanduser().read_text().strip()


def is_up(agent: str) -> bool:
    """True if that Hermes agent answers its health check."""
    try:
        return httpx.get(f"{config.HERMES_AGENTS[agent]}/health", timeout=1).status_code == 200
    except Exception:
        return False


def ask(agent: str, text: str, wait_hint_s: float = 10.0) -> Iterator[object]:
    """Stream Hermes' reply text. Yields str chunks, or STILL_THINKING if nothing arrived for a while."""
    url = config.HERMES_AGENTS[agent]
    client = OpenAI(base_url=f"{url}/v1", api_key=_key(), timeout=config.HERMES_TIMEOUT_S)
    q: queue.Queue = queue.Queue()

    def worker():
        try:
            stream = client.chat.completions.create(
                model="hermes-agent", stream=True,
                messages=[{"role": "user", "content": SPOKEN_STYLE + text}],
                # One continuing voice conversation per day, so Hermes keeps context.
                extra_headers={"X-Hermes-Session-Id": f"max-voice-{agent}-{date.today():%Y%m%d}",
                               "X-Hermes-Session-Key": "max-voice"},
            )
            for chunk in stream:
                d = chunk.choices[0].delta.content if chunk.choices else None
                if d:
                    q.put(d)
        except Exception as e:
            q.put(e)
        finally:
            q.put(None)

    threading.Thread(target=worker, daemon=True).start()
    nudged = False
    while True:
        try:
            item = q.get(timeout=wait_hint_s)
        except queue.Empty:
            if not nudged:
                nudged = True
                yield STILL_THINKING
            continue
        if item is None:
            return
        if isinstance(item, Exception):
            raise item
        yield item


def memory_text() -> str:
    """What Hermes has remembered about the owner, for Max's fast brain."""
    out = []
    for name in ("USER.md", "MEMORY.md"):
        p = Path(config.HERMES_MEMORY_DIR).expanduser() / name
        try:
            t = p.read_text().strip()
            if t:
                out.append(t)
        except FileNotFoundError:
            pass
    return "\n".join(out)
