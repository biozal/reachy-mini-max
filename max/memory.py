"""Max's long-term memory: everything he learns, in one SQLite file with vector search.

data/max.db (git-ignored) holds:
  facts         things Max knows or was told ("Sam's birthday is May 3rd"), each with a source
                (profile / hermes / told) and a pinned flag (pinned facts are always in his prompt)
  fact_vectors  a sqlite-vec index of the facts' embeddings, for "what do I know about X?" search
  people        everyone Max has learned to recognise
  face_prints   face embeddings per person (128 numbers each; never photos)
  voice_prints  voice embeddings per person (192 numbers each; never recordings)
  knowledge     reference cards and style examples loaded from knowledge/ (pop culture, how Max
                talks), with their own vector index knowledge_vectors; kept apart from personal
                facts so they never crowd them out
  conversations what was said (who, when, their words, Max's reply), with a vector index
                conversation_vectors, so Max can recall past conversations; kept
                CONVERSATION_DAYS days (config.LOG_CONVERSATIONS turns it off)
  meta          schema version and which embedding model built the index

Text embeddings come from a local embedding model served by LM Studio (nomic-embed-text by
default), so nothing leaves the Mac. If it's unavailable, facts are still saved and their
vectors are filled in later (reindex()).

Build or update the database with scripts/init_memory.py; back it up with
scripts/backup_memory.py.
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path

import httpx
import numpy as np

from . import config

SCHEMA_VERSION = 3
DUPLICATE_SIM = 0.95   # a new fact this similar to an old one replaces it (newer info wins).
                       # Measured with nomic-embed: favourite colour blue->green 0.97, May 3rd->4th 0.995,
                       # but "likes pepperoni pizza" vs "likes mushroom pizza" (both true) 0.91.
RELATED_SIM = 0.85     # above this, the caller is told about the similar existing fact


class Memory:
    """Thread-safe access to data/max.db (one connection, one lock, WAL mode)."""

    def __init__(self, path: Path | str | None = None):
        import sqlite_vec

        self.path = Path(path or config.MEMORY_DB)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self.db.enable_load_extension(True)
        sqlite_vec.load(self.db)
        self.db.enable_load_extension(False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self._create()

    # --- schema ------------------------------------------------------------------------
    def _create(self) -> None:
        """Create the tables if they don't exist yet (safe to run every time)."""
        with self._lock, self.db:
            self.db.executescript(f"""
                CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE IF NOT EXISTS facts (
                    id      INTEGER PRIMARY KEY,
                    text    TEXT NOT NULL UNIQUE,
                    about   TEXT NOT NULL DEFAULT '',
                    source  TEXT NOT NULL,              -- profile | hermes | told
                    pinned  INTEGER NOT NULL DEFAULT 0, -- 1 = always in Max's prompt
                    created REAL NOT NULL,
                    updated REAL NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS fact_vectors USING vec0(
                    embedding float[{config.EMBED_DIM}] distance_metric=cosine
                );
                CREATE TABLE IF NOT EXISTS knowledge (
                    id      INTEGER PRIMARY KEY,
                    key     TEXT NOT NULL UNIQUE,         -- pack:card-id
                    pack    TEXT NOT NULL,                -- file it came from, e.g. robots
                    kind    TEXT NOT NULL,                -- card | style | doc
                    title   TEXT NOT NULL,
                    text    TEXT NOT NULL,                -- what Max is shown
                    hash    TEXT NOT NULL,                -- to skip unchanged entries on reload
                    updated REAL NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_vectors USING vec0(
                    kind text partition key,              -- search each kind on its own
                    embedding float[{config.EMBED_DIM}] distance_metric=cosine
                );
                -- Full-text index over knowledge, for exact words (API names like ObserverDiffer or
                -- PN_COUNTER) that vector search alone tends to miss. Kept in sync by triggers.
                CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
                    title, text, content='knowledge', content_rowid='id', tokenize="unicode61 tokenchars '_'"
                );
                CREATE TRIGGER IF NOT EXISTS knowledge_fts_ins AFTER INSERT ON knowledge BEGIN
                    INSERT INTO knowledge_fts(rowid, title, text) VALUES (new.id, new.title, new.text);
                END;
                CREATE TRIGGER IF NOT EXISTS knowledge_fts_del AFTER DELETE ON knowledge BEGIN
                    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, text) VALUES ('delete', old.id, old.title, old.text);
                END;
                CREATE TRIGGER IF NOT EXISTS knowledge_fts_upd AFTER UPDATE ON knowledge BEGIN
                    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, text) VALUES ('delete', old.id, old.title, old.text);
                    INSERT INTO knowledge_fts(rowid, title, text) VALUES (new.id, new.title, new.text);
                END;
                CREATE TABLE IF NOT EXISTS conversations (
                    id      INTEGER PRIMARY KEY,
                    ts      REAL NOT NULL,
                    speaker TEXT NOT NULL,                -- who Max thought it was ('' if unknown)
                    said    TEXT NOT NULL,
                    reply   TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS conversations_ts ON conversations(ts);
                CREATE VIRTUAL TABLE IF NOT EXISTS conversation_vectors USING vec0(
                    embedding float[{config.EMBED_DIM}] distance_metric=cosine
                );
                CREATE TABLE IF NOT EXISTS people (
                    id      INTEGER PRIMARY KEY,
                    name    TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    created REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS face_prints (
                    id        INTEGER PRIMARY KEY,
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    embedding BLOB NOT NULL,
                    created   REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS voice_prints (
                    id        INTEGER PRIMARY KEY,
                    person_id INTEGER NOT NULL REFERENCES people(id) ON DELETE CASCADE,
                    embedding BLOB NOT NULL,
                    created   REAL NOT NULL
                );
            """)
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
            if not self.db.execute("SELECT 1 FROM meta WHERE key = 'fts_built'").fetchone():
                self.db.execute("INSERT INTO knowledge_fts(knowledge_fts) VALUES ('rebuild')")   # index existing rows
                self.db.execute("INSERT INTO meta VALUES ('fts_built', '1')")
            self.db.execute("INSERT OR IGNORE INTO meta VALUES ('embed_model', ?)", (config.EMBED_MODEL,))

    # --- embeddings ----------------------------------------------------------------------
    def embed(self, texts: list[str], kind: str = "document") -> np.ndarray | None:
        """Unit-length embeddings for texts (kind: 'document' to store, 'query' to search),
        or None if the embedding model can't be reached."""
        prefix = "search_query: " if kind == "query" else "search_document: "   # nomic-embed convention
        try:
            r = httpx.post(f"{config.EMBED_BASE_URL}/embeddings", timeout=60,
                           json={"model": config.EMBED_MODEL, "input": [prefix + t for t in texts]})
            r.raise_for_status()
            e = np.array([d["embedding"] for d in r.json()["data"]], dtype=np.float32)
        except Exception as ex:
            print(f"[memory] embedding model unavailable: {ex}", flush=True)
            return None
        return e / (np.linalg.norm(e, axis=1, keepdims=True) + 1e-9)

    # --- facts ---------------------------------------------------------------------------
    def remember(self, text: str, about: str = "", source: str = "told", pinned: bool = False) -> dict:
        """Store a fact. A near-duplicate of an existing fact replaces it (e.g. a changed
        favourite colour). Returns {'action': 'added'|'updated'|'unchanged', 'id', and 'replaced'
        (the old text) or 'similar_existing' (a related fact that was kept)}."""
        text = " ".join(text.split())
        if not text:
            return {"action": "unchanged", "id": None}
        vec = self.embed([text])
        now = time.time()
        with self._lock, self.db:
            row = self.db.execute("SELECT id FROM facts WHERE text = ?", (text,)).fetchone()
            if row:
                return {"action": "unchanged", "id": row[0]}
            related = None
            if vec is not None:
                hit = self._nearest(vec[0], 1)
                if hit and RELATED_SIM <= hit[0][1] < DUPLICATE_SIM:
                    related = self.db.execute("SELECT text FROM facts WHERE id = ?", (hit[0][0],)).fetchone()[0]
                if hit and hit[0][1] >= DUPLICATE_SIM:
                    fid, _ = hit[0]
                    old = self.db.execute("SELECT text FROM facts WHERE id = ?", (fid,)).fetchone()[0]
                    self.db.execute("UPDATE facts SET text=?, about=?, updated=? WHERE id=?", (text, about, now, fid))
                    self.db.execute("DELETE FROM fact_vectors WHERE rowid = ?", (fid,))
                    self.db.execute("INSERT INTO fact_vectors (rowid, embedding) VALUES (?, ?)", (fid, vec[0].tobytes()))
                    return {"action": "updated", "id": fid, "replaced": old}
            cur = self.db.execute(
                "INSERT INTO facts (text, about, source, pinned, created, updated) VALUES (?,?,?,?,?,?)",
                (text, about, source, int(pinned), now, now))
            fid = cur.lastrowid
            if vec is not None:
                self.db.execute("INSERT INTO fact_vectors (rowid, embedding) VALUES (?, ?)", (fid, vec[0].tobytes()))
        return {"action": "added", "id": fid, **({"similar_existing": related} if related else {})}

    def _nearest(self, vec: np.ndarray, k: int) -> list[tuple[int, float]]:
        """[(fact id, cosine similarity)] of the k closest facts."""
        rows = self.db.execute(
            "SELECT rowid, distance FROM fact_vectors WHERE embedding MATCH ? AND k = ? ORDER BY distance",
            (vec.astype(np.float32).tobytes(), k)).fetchall()
        return [(rid, 1.0 - dist) for rid, dist in rows]

    def query_vector(self, query: str) -> np.ndarray | None:
        """Embedding of a search query (compute once, pass to several searches)."""
        vec = self.embed([query], kind="query")
        return None if vec is None else vec[0]

    def search(self, query: str, k: int | None = None, min_sim: float | None = None,
               include_pinned: bool = False, vec: np.ndarray | None = None) -> list[dict]:
        """Facts most related to query: [{'id', 'text', 'sim', 'source', 'pinned'}], best first."""
        k = k or config.MEMORY_TOP_K
        min_sim = config.MEMORY_MIN_SIM if min_sim is None else min_sim
        if vec is None:
            vec = self.query_vector(query)
        if vec is None:
            return []
        with self._lock:
            hits = self._nearest(vec, k + (0 if include_pinned else len(self.pinned())))
            out = []
            for fid, sim in hits:
                row = self.db.execute("SELECT text, source, pinned FROM facts WHERE id = ?", (fid,)).fetchone()
                if row and sim >= min_sim and (include_pinned or not row[2]):
                    out.append({"id": fid, "text": row[0], "sim": round(sim, 3), "source": row[1], "pinned": bool(row[2])})
        return out[:k]

    def update(self, fid: int, text: str) -> None:
        """Replace the text of fact fid (and its vector)."""
        text = " ".join(text.split())
        vec = self.embed([text])
        with self._lock, self.db:
            self.db.execute("UPDATE facts SET text=?, updated=? WHERE id=?", (text, time.time(), fid))
            self.db.execute("DELETE FROM fact_vectors WHERE rowid = ?", (fid,))
            if vec is not None:
                self.db.execute("INSERT INTO fact_vectors (rowid, embedding) VALUES (?, ?)", (fid, vec[0].tobytes()))

    def delete(self, fid: int) -> str | None:
        """Delete fact fid; return its text (None if there was no such fact)."""
        with self._lock, self.db:
            row = self.db.execute("SELECT text FROM facts WHERE id = ?", (fid,)).fetchone()
            self.db.execute("DELETE FROM facts WHERE id = ?", (fid,))
            self.db.execute("DELETE FROM fact_vectors WHERE rowid = ?", (fid,))
        return row[0] if row else None

    def forget(self, description: str, min_sim: float = 0.6) -> str | None:
        """Delete the fact that best matches description; return its text, or None if none is close."""
        hits = self.search(description, k=1, min_sim=min_sim, include_pinned=True)
        if not hits:
            return None
        with self._lock, self.db:
            self.db.execute("DELETE FROM facts WHERE id = ?", (hits[0]["id"],))
            self.db.execute("DELETE FROM fact_vectors WHERE rowid = ?", (hits[0]["id"],))
        return hits[0]["text"]

    def pinned(self) -> list[str]:
        """Facts that are always in Max's prompt (the core things about his people)."""
        with self._lock:
            return [r[0] for r in self.db.execute("SELECT text FROM facts WHERE pinned = 1 ORDER BY id")]

    def facts_about(self, name: str, limit: int = 6) -> list[str]:
        """The latest unpinned facts about one person (pinned ones are already in the prompt)."""
        with self._lock:
            rows = self.db.execute("SELECT text FROM facts WHERE about = ? COLLATE NOCASE AND pinned = 0 "
                                   "ORDER BY updated DESC LIMIT ?", (name, limit)).fetchall()
        return [r[0] for r in rows]

    def count(self) -> dict:
        """How much Max knows: facts, people, face and voice prints."""
        with self._lock:
            q = lambda sql: self.db.execute(sql).fetchone()[0]  # noqa: E731
            return {"facts": q("SELECT count(*) FROM facts"), "pinned": q("SELECT count(*) FROM facts WHERE pinned=1"),
                    "cards": q("SELECT count(*) FROM knowledge WHERE kind='card'"),
                    "style": q("SELECT count(*) FROM knowledge WHERE kind='style'"),
                    "docs": q("SELECT count(*) FROM knowledge WHERE kind='doc'"),
                    "conversations": q("SELECT count(*) FROM conversations"),
                    "people": q("SELECT count(*) FROM people WHERE name NOT LIKE '%~auto'"), "face_prints": q("SELECT count(*) FROM face_prints"),
                    "voice_prints": q("SELECT count(*) FROM voice_prints")}

    def reindex(self, everything: bool = False) -> int:
        """Embed facts that have no vector yet (or all of them, e.g. after changing the model)."""
        with self._lock:
            if everything:
                with self.db:
                    self.db.execute("DELETE FROM fact_vectors")
            rows = self.db.execute("SELECT id, text FROM facts WHERE id NOT IN (SELECT rowid FROM fact_vectors)").fetchall()
        if not rows:
            return 0
        vecs = self.embed([t for _, t in rows])
        if vecs is None:
            return 0
        with self._lock, self.db:
            self.db.executemany("INSERT INTO fact_vectors (rowid, embedding) VALUES (?, ?)",
                                [(fid, v.tobytes()) for (fid, _), v in zip(rows, vecs)])
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('embed_model', ?)", (config.EMBED_MODEL,))
        return len(rows)

    # --- conversation log ------------------------------------------------------------------
    def log_exchange(self, speaker: str, said: str, reply: str, ts: float | None = None) -> int:
        """Record one exchange (and its embedding, for search by meaning)."""
        ts = ts or time.time()
        vec = self.embed([f"{speaker or 'Someone'} said: {said}\nMax replied: {reply}"])
        with self._lock, self.db:
            cid = self.db.execute("INSERT INTO conversations (ts, speaker, said, reply) VALUES (?,?,?,?)",
                                  (ts, speaker, said, reply)).lastrowid
            if vec is not None:
                self.db.execute("INSERT INTO conversation_vectors (rowid, embedding) VALUES (?, ?)", (cid, vec[0].tobytes()))
        return cid

    @staticmethod
    def _fmt_exchange(ts: float, speaker: str, said: str, reply: str) -> str:
        when = time.strftime("%a %b %-d, %-I:%M %p", time.localtime(ts))
        return f"{when}: {speaker or 'someone'} said \"{said}\"; you replied \"{reply}\""

    def search_conversations(self, query: str, k: int = 5, min_sim: float = 0.55,
                             vec: np.ndarray | None = None, before: float | None = None) -> list[str]:
        """Past exchanges most related to query, as dated one-liners, oldest first.
        before: skip exchanges from that time on (the ones still in the live conversation)."""
        vec = self.query_vector(query) if vec is None else vec
        if vec is None:
            return []
        with self._lock:
            rows = self.db.execute(
                "SELECT rowid, distance FROM conversation_vectors WHERE embedding MATCH ? AND k = ? ORDER BY distance",
                (vec.astype(np.float32).tobytes(), k * 3 if before else k)).fetchall()
            hits = [self.db.execute("SELECT ts, speaker, said, reply FROM conversations WHERE id = ?", (cid,)).fetchone()
                    for cid, dist in rows if 1 - dist >= min_sim]
        hits = [h for h in hits if h and (before is None or h[0] < before)][:k]
        return [self._fmt_exchange(*h) for h in sorted(hits)]

    def conversations_between(self, start: float, end: float, limit: int = 40) -> list[str]:
        """Exchanges in a time range (e.g. one day), as dated one-liners."""
        with self._lock:
            rows = self.db.execute("SELECT ts, speaker, said, reply FROM conversations WHERE ts >= ? AND ts < ? "
                                   "ORDER BY ts LIMIT ?", (start, end, limit)).fetchall()
        return [self._fmt_exchange(*r) for r in rows]

    def prune_conversations(self, days: int) -> int:
        """Delete exchanges older than days; returns how many."""
        cutoff = time.time() - days * 86400
        with self._lock, self.db:
            ids = [i for (i,) in self.db.execute("SELECT id FROM conversations WHERE ts < ?", (cutoff,))]
            self.db.executemany("DELETE FROM conversation_vectors WHERE rowid = ?", [(i,) for i in ids])
            self.db.execute("DELETE FROM conversations WHERE ts < ?", (cutoff,))
        return len(ids)

    # --- knowledge (packs and style examples from knowledge/) -----------------------------
    def load_knowledge_file(self, path: Path, kind: str) -> dict:
        """Load one JSONL file: a card pack (kind 'card'), style examples ('style') or documentation
        sections from scripts/ingest_docs.py ('doc'). Unchanged
        entries are skipped, changed ones re-embedded, and entries gone from the file removed.
        Returns {'added', 'changed', 'removed', 'skipped'}."""
        import hashlib
        import json
        pack = path.stem
        entries = {}
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                print(f"[memory] {path.name}:{n}: invalid JSON, skipped", flush=True)
                continue
            if kind == "style":
                if not (e.get("user") and e.get("max")):
                    continue
                key = f"{pack}:{hashlib.sha1(e['user'].encode()).hexdigest()[:12]}"
                title, text = e["user"], f"Someone says: {e['user']} / Max: {e['max']}"
                embed_text = e["user"]
            elif kind == "doc":
                if not (e.get("id") and e.get("text")):
                    continue
                key, title = f"{pack}:{e['id']}", e.get("title", "")
                text = f"{title} ({e.get('source', '')}): {e['text']}"
                embed_text = f"{title}\n{e['text']}"
            else:
                if not (e.get("id") and e.get("title")):
                    continue
                key, title, text = f"{pack}:{e['id']}", e["title"], card_text(e)
                embed_text = card_embed_text(e)
            entries[key] = (title, text, embed_text, hashlib.sha1((text + embed_text).encode()).hexdigest())
        with self._lock:
            old = dict(self.db.execute("SELECT key, hash FROM knowledge WHERE pack = ? AND kind = ?", (pack, kind)))
        todo = [k for k, v in entries.items() if old.get(k) != v[3]]
        stats = {"added": sum(k not in old for k in todo), "changed": sum(k in old for k in todo),
                 "removed": 0, "skipped": len(entries) - len(todo)}
        step = 16 if kind == "doc" else 64
        for i in range(0, len(todo), step):                    # embed in batches
            batch = todo[i:i + step]
            if len(todo) > 200 and i % 320 == 0:
                print(f"  embedding {path.name}: {i}/{len(todo)}", flush=True)
            vecs = self.embed([entries[k][2] for k in batch])
            if vecs is None:
                raise RuntimeError(f"embedding model unavailable ({config.EMBED_MODEL}); is LM Studio running?")
            now = time.time()
            with self._lock, self.db:
                for k, v in zip(batch, vecs):
                    title, text, _, h = entries[k]
                    row = self.db.execute("SELECT id FROM knowledge WHERE key = ?", (k,)).fetchone()
                    if row:
                        self.db.execute("UPDATE knowledge SET title=?, text=?, hash=?, updated=? WHERE id=?",
                                        (title, text, h, now, row[0]))
                        self.db.execute("DELETE FROM knowledge_vectors WHERE rowid = ?", (row[0],))
                        kid = row[0]
                    else:
                        kid = self.db.execute(
                            "INSERT INTO knowledge (key, pack, kind, title, text, hash, updated) VALUES (?,?,?,?,?,?,?)",
                            (k, pack, kind, title, text, h, now)).lastrowid
                    self.db.execute("INSERT INTO knowledge_vectors (rowid, kind, embedding) VALUES (?, ?, ?)",
                                    (kid, kind, v.tobytes()))
        gone = [k for k in old if k not in entries]
        with self._lock, self.db:
            for k in gone:
                kid = self.db.execute("SELECT id FROM knowledge WHERE key = ?", (k,)).fetchone()[0]
                self.db.execute("DELETE FROM knowledge WHERE id = ?", (kid,))
                self.db.execute("DELETE FROM knowledge_vectors WHERE rowid = ?", (kid,))
        stats["removed"] = len(gone)
        return stats

    def load_knowledge(self, root: Path | None = None) -> dict[str, dict]:
        """Load every pack and style file under knowledge/ (and knowledge/local/). Packs whose
        file was deleted are removed from the database too."""
        root = Path(root or config.KNOWLEDGE_DIR)
        files = sorted((root / "packs").glob("*.jsonl")) + sorted((root / "local").glob("*.jsonl"))
        files += [root / "style.jsonl"] if (root / "style.jsonl").exists() else []
        out = {}
        for f in files:
            kind = "style" if f.name.startswith("style") else "doc" if f.name.startswith("docs-") else "card"
            out[f.name] = self.load_knowledge_file(f, kind)
        present = {f.stem for f in files}
        with self._lock:
            stale = [p for (p,) in self.db.execute("SELECT DISTINCT pack FROM knowledge") if p not in present]
        for p in stale:
            with self._lock, self.db:
                ids = [i for (i,) in self.db.execute("SELECT id FROM knowledge WHERE pack = ?", (p,))]
                self.db.executemany("DELETE FROM knowledge_vectors WHERE rowid = ?", [(i,) for i in ids])
                self.db.execute("DELETE FROM knowledge WHERE pack = ?", (p,))
            out[f"{p} (file gone)"] = {"removed": len(ids)}
        return out

    def search_knowledge(self, vec: np.ndarray, kind: str, k: int, min_sim: float,
                         query: str | None = None) -> list[dict]:
        """Closest knowledge entries of one kind ('card', 'style' or 'doc') to a query vector.

        With query (hybrid search), full-text matches are fused in by reciprocal rank, and an
        entry that contains an exact identifier from the query (ObserverDiffer, PN_COUNTER, ADVISE)
        is kept even if its vector similarity is below min_sim."""
        with self._lock:
            rows = self.db.execute(
                "SELECT rowid, distance FROM knowledge_vectors WHERE embedding MATCH ? AND k = ? AND kind = ? "
                "ORDER BY distance", (vec.astype(np.float32).tobytes(), max(k * 4, 30 if query else 0), kind)).fetchall()
            sims = {kid: 1 - dist for kid, dist in rows}
            order = [kid for kid, _ in rows]
            idents: list[str] = []
            if query:
                words = [w for w in re.findall(r"[A-Za-z0-9_]{2,}", query) if w.lower() not in _STOPWORDS]
                idents = [w for w in words if _IDENT.search(w)]
                if words:
                    fts = self.db.execute(
                        "SELECT k.id FROM knowledge_fts f JOIN knowledge k ON k.id = f.rowid "
                        "WHERE knowledge_fts MATCH ? AND k.kind = ? ORDER BY bm25(knowledge_fts) LIMIT 30",
                        (" OR ".join(f'"{w}"' for w in words), kind)).fetchall()
                    fts_ids = [r[0] for r in fts]
                    score: dict[int, float] = {}
                    for rank_list in (order, fts_ids):            # reciprocal rank fusion
                        for rank, kid in enumerate(rank_list):
                            score[kid] = score.get(kid, 0) + 1 / (60 + rank)
                    order = sorted(score, key=score.get, reverse=True)
                    for kid in fts_ids:
                        if kid not in sims:
                            emb = self.db.execute("SELECT embedding FROM knowledge_vectors WHERE rowid = ?", (kid,)).fetchone()
                            sims[kid] = float(np.frombuffer(emb[0], dtype=np.float32) @ vec) if emb else 0.0
            out, bodies = [], set()
            for kid in order:
                r = self.db.execute("SELECT title, text, pack FROM knowledge WHERE id = ?", (kid,)).fetchone()
                if not r:
                    continue
                exact = any(re.search(rf"(?<![A-Za-z0-9_]){re.escape(w)}(?![A-Za-z0-9_])", r[1], re.I) for w in idents)
                dist = 1 - sims.get(kid, 0.0)
                if 1 - dist < min_sim and not exact:
                    continue
                body = r[1].split("): ", 1)[-1][:300]    # docs repeat sections (e.g. release notes per SDK)
                if body in bodies:
                    continue
                bodies.add(body)
                out.append({"title": r[0], "text": r[1], "pack": r[2], "sim": round(1 - dist, 3), "exact": exact})
                if len(out) == k * 3:
                    break
        if idents:                       # sections naming the exact identifier first (stable sort)
            out.sort(key=lambda h: not h["exact"])
        return out[:k]

    # --- imports -------------------------------------------------------------------------
    def sync_profile(self) -> int:
        """Pin the bullet points of ABOUT_OWNER (max/profile.py) as facts; returns how many are new."""
        new = 0
        for line in config.ABOUT_OWNER.splitlines():
            fact = line.strip().lstrip("-• ").strip()
            if fact and self.remember(fact, about=config.OWNER, source="profile", pinned=True)["action"] == "added":
                new += 1
        return new

    def import_hermes(self) -> int:
        """Copy what Hermes Agent remembered (its USER.md / MEMORY.md, entries split by '§')."""
        new = 0
        for name in ("USER.md", "MEMORY.md"):
            p = Path(config.HERMES_MEMORY_DIR).expanduser() / name
            if not p.exists():
                continue
            for entry in p.read_text().split("§"):
                fact = " ".join(entry.split())
                if fact and self.remember(fact, about=config.OWNER, source="hermes", pinned=True)["action"] == "added":
                    new += 1
        return new

    # --- face & voice prints -------------------------------------------------------------
    def load_prints(self, kind: str) -> dict[str, list[np.ndarray]]:
        """{name: [embedding, ...]} for kind 'face' or 'voice'."""
        table = {"face": "face_prints", "voice": "voice_prints"}[kind]
        out: dict[str, list[np.ndarray]] = {}
        with self._lock:
            for name, blob in self.db.execute(
                    f"SELECT p.name, t.embedding FROM {table} t JOIN people p ON p.id = t.person_id ORDER BY t.id"):
                out.setdefault(name, []).append(np.frombuffer(blob, dtype=np.float32).copy())
        return out

    def save_prints(self, kind: str, known: dict[str, list[np.ndarray]]) -> None:
        """Replace all prints of this kind with known ({name: [embedding, ...]})."""
        table = {"face": "face_prints", "voice": "voice_prints"}[kind]
        now = time.time()
        with self._lock, self.db:
            self.db.execute(f"DELETE FROM {table}")
            for name, embs in known.items():
                self.db.execute("INSERT OR IGNORE INTO people (name, created) VALUES (?, ?)", (name, now))
                pid = self.db.execute("SELECT id FROM people WHERE name = ?", (name,)).fetchone()[0]
                self.db.executemany(f"INSERT INTO {table} (person_id, embedding, created) VALUES (?, ?, ?)",
                                    [(pid, np.asarray(e, dtype=np.float32).tobytes(), now) for e in embs])

    def import_npz(self, kind: str, path: Path) -> int:
        """One-time import of the old data/faces.npz or data/voices.npz files; renames them *.imported."""
        if not path.exists():
            return 0
        data = np.load(path)
        known = self.load_prints(kind)
        for name in data.files:
            known[name] = known.get(name, []) + list(data[name])
        self.save_prints(kind, known)
        path.rename(path.with_suffix(path.suffix + ".imported"))
        return sum(len(data[n]) for n in data.files)


def card_text(c: dict) -> str:
    """How a reference card is shown to Max: compact, one line."""
    head = c["title"] + (f" ({c['year']})" if c.get("year") else "")
    parts = [f"{head}: {c.get('about', '')}"]
    if c.get("quotes"):
        parts.append("Lines: " + " / ".join(f'"{q}"' for q in c["quotes"]))
    if c.get("max_take"):
        parts.append(f"Your take: {c['max_take']}")
    return " ".join(parts)


def card_embed_text(c: dict) -> str:
    """What a card is searched by: title, themes, situations it fits, summary and lines."""
    return ". ".join(filter(None, [
        c["title"], ", ".join(c.get("themes", [])), "; ".join(c.get("use_when", [])),
        c.get("about", ""), " ".join(c.get("quotes", [])), ", ".join(c.get("characters", []))]))


# Words that carry no meaning for full-text search, and what makes a word look like an
# identifier (camelCase, snake_case, ALLCAPS, digits): those are matched exactly.
_STOPWORDS = set("""a an and are as at be but by can do does for from how i if in is it its me my of on
or so that the this to was what when where which who why will with you your max hey please tell about
use using there their them they we our us should would could just like get""".split())
_IDENT = re.compile(r"[a-z][A-Z]|_|^[A-Z]{3,}$|\d")


_memory: Memory | None = None


def get_memory() -> Memory:
    """The shared Memory for this process (opened on first use)."""
    global _memory
    if _memory is None:
        _memory = Memory()
    return _memory
