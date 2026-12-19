---
name: max-memory
description: Max's long-term memory - the SQLite + sqlite-vec database, how facts are learned after each exchange, how they're recalled into each reply, the typed interview, get-to-know questions, the conversation log, managing facts and backups. Use when working on anything Max remembers or learns.
---

# Memory and learning

## The database (`data/max.db`, `max/memory.py`)

| Table | Holds |
|---|---|
| `facts` + `fact_vectors` | Sentences about people ("Sam's birthday is May 3rd."), `about` (whose), `source` (`profile`, `hermes`, `told`, `learned`, `interview`), `pinned` |
| `knowledge` + `knowledge_vectors` + `knowledge_fts` | Pop-culture cards, style examples, ingested docs; vector + FTS5 hybrid search |
| `conversations` + `conversation_vectors` | Log of exchanges (90 days), searchable by meaning or day |
| `people`, `face_prints`, `voice_prints` | Recognition embeddings (no photos or recordings). Automatic voice prints are stored under `Name~auto`; never show those as a person |
| `meta` | Schema version, embedding model, interview progress (`interview_done:<name>`), get-to-know progress (`get_to_know_asked:<name>`, `get_to_know_last:<name>`) |

Embeddings come from `text-embedding-nomic-embed-text-v1.5` in LM Studio (768-d). Changing
`EMBED_MODEL` needs `scripts/init_memory.py --reindex`.

## How a fact gets in

1. **Learning** (`max/learning.py`): after every answer, a background structured-output
   request sees the speaker, related memories, **what Max had just said** and the exchange, and
   returns `{add, update, delete}`. It keeps lasting facts, answers to Max's questions and
   how people want Max to answer; it skips questions, small talk, today's weather, news,
   temporary states. Duplicates (similarity ≥ 0.95) become updates.
   A `remember()` tool was tried and dropped: the model would say "noted" without calling it.
2. **Interview**: `scripts/interview.py` (typed; `knowledge/interview.json`). Questions marked
   `pin` produce pinned facts.
3. **Get-to-know questions** (`max/curiosity.py`, `knowledge/get_to_know.json`): before a reply
   to an identified person, `offer()` may return a question (cooldown `GET_TO_KNOW_MINUTES`
   for the owner / `GET_TO_KNOW_GUEST_MINUTES` for others, not before `GET_TO_KNOW_AFTER_TURNS`,
   not when they asked something, skipping questions answered in the interview or already in
   memory). The brain adds a `[Get to know …]` note; the model decides if the moment fits. Only
   if the reply **ends with a question** is it recorded (`asked()`). "Ask me something" forces one.
4. **By hand**: `scripts/manage_memory.py add [--pin] "…"`.

## How a fact comes back

- **Pinned** facts are in the system prompt every time. Keep them few: each change to a pinned
  fact breaks the prompt cache once, and they make every prompt longer.
- Each message gets a `[Memory (background…)]` note with the closest facts
  (`MEMORY_TOP_K`, `MEMORY_MIN_SIM`), labelled as background so Max doesn't recite them.
- For an identified person other than the owner, `[What you know about Name: …]` adds their
  latest unpinned facts.
- `[Earlier conversations…]`: up to 2 related past exchanges, **excluding** ones still in the
  live history window, labelled "for what was said only; don't copy your old wording or
  tone" (old replies with a bad habit otherwise teach it back to him).
- Tools: `recall` (search facts) and `conversation_log` (a day's talk).

## Managing it (safe while Max runs)

```sh
.venv/bin/python scripts/manage_memory.py stats | facts --source learned | search "…"
.venv/bin/python scripts/manage_memory.py edit ID "…" | delete ID | pin ID | add --pin "…"
.venv/bin/python scripts/manage_memory.py log --days 1 | forget-log --all
.venv/bin/python scripts/interview.py --list            # interview progress
```

Sensitive facts (a death in the family, health) should be phrased gently in the database
itself ("Sam lost her father in 2019; be gentle, no dates"): the model tends to repeat a
stored sentence's wording.

## Backups

`scripts/backup_memory.py` (online SQLite backup + integrity check; knowledge left out and
rebuilt), `scripts/schedule_backup.sh` (launchd, 03:30 daily), `scripts/restore_memory.py latest`
(stop Max first).
