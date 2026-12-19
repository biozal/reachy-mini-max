---
name: max-brain-and-speed
description: How Max's brain builds the prompt, runs tools and streams replies, how to add a tool, how the optional Hermes and Codex hand-offs work, and how to keep replies fast (LM Studio prompt cache, per-message notes, timing lines). Use when changing brain.py, tools, or anything that affects reply latency.
---

# The brain, tools and reply speed

## Prompt layout (`max/brain.py`)

```
system:  PERSONALITY + persona.md + pinned facts + team summary     ← must stay byte-identical
history: last HISTORY_TURNS exchanges (spoken text only)
user:    [Now: date and time]
         [Camera …] [Voice …] [Conversation: still X …]
         [Memory …] [Pop culture …] [Earlier conversations …] [Docs …] [Style examples …]
         [Tone …] [What you know about X …] [Get to know X …]
         what was said
```

`clean_for_speech()` strips every `[...]` note, markdown, links, emoji and `|` separators
before anything is spoken.

## Speed: protect the prompt cache

LM Studio caches the processed prompt prefix. A reply's first token takes ~0.4–1 s when the
system prompt and history are reused, 2–3+ s when they must be re-read.

- **Never put text that changes per message or per minute in the system prompt.** "updated 12
  min ago" in the team summary broke the cache every minute (fixed: "as of 3:12 PM"). The time
  goes in the per-message `[Now: …]` note.
- Pinned facts are in the system prompt: each change costs one re-read; keep them few.
- Per-message notes are always re-read (~500–800 tokens, ~0.7 s). Keep them lean: earlier
  conversations are capped at 2 and skip what's already in history.
- Timing in the log: `⏱ notes X s · model first token Y s`, plus whisper/first words/total.
  LM Studio's own log (`~/.lmstudio/server-logs/`) shows `Prompt cache restore:
  cached_tokens=… uncached_tokens=…` per request: a large `uncached` number means a cache miss.
- Background calls (learning, embeddings) to the same server do not evict the chat cache.
- `brain.warm_up()` at startup avoids a slow first answer.

## Tools (`max/tools.py`)

Schemas in `TOOLS`, functions in `run_tool()`'s map, a spoken filler in `FILLERS` ("Checking
my vitals!") so he's never silent during a lookup. Tools return text (often JSON) for the
model to turn into speech. To add one: write the function (return a string; errors are caught
and returned as text), add its schema with a description that says **when** to use it
("ALWAYS use for …; never guess"), add it to the map and to `FILLERS`, and mention it in
`PERSONALITY` if the model tends to answer from memory instead.

Current tools: `system_status`, `about_myself` (`max/self_status.py`: live CPU, memory pressure,
storage, loaded models, how Max is built), `get_weather`, `web_search`, `read_webpage`,
`team_update`, reminders/timers, `ask_hermes`, `recall`, `conversation_log`, `search_docs`
(only when docs were ingested).

Memory readings: judge macOS memory by **memory pressure**, not percent used (macOS fills
spare memory with cache on purpose).

## Hermes and Codex

`ask_hermes` hands long or complex jobs to Hermes Agent (`HERMES_AGENTS["local"]`, a bigger
local model). Saying "Codex" routes the request to the `codex` profile instead; that path is
only used when the user says "Codex" (enforced by `CODEX_RE` in brain.py). No paid API keys
are used by default.

## Follow-ups and SILENT

Within `FOLLOW_UP_SECONDS` after a reply, speech without his name still reaches the brain
with a note asking it to answer `SILENT` if the speech clearly wasn't meant for Max.
