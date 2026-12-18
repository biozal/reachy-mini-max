"""Max's long-term memory: everything he learns, in one SQLite file with vector search.

data/max.db (git-ignored) holds:
  facts         things Max knows or was told ("Sam's birthday is May 3rd"), each with a source
                (profile / hermes / told) and a pinned flag (pinned facts are always in his prompt)
  fact_vectors  a sqlite-vec index of the facts' embeddings, for "what do I know about X?" search
  people        everyone Max has learned to recognise
  face_prints   face embeddings per person (128 numbers each; never photos)
  voice_prints  voice embeddings per person (192 numbers each; never recordings)
  meta          schema version and which embedding model built the index

Text embeddings come from a local embedding model served by LM Studio (nomic-embed-text by
default), so nothing leaves the Mac. If it's unavailable, facts are still saved and their
vectors are filled in later (reindex()).

Build or update the database with scripts/init_memory.py; back it up with
scripts/backup_memory.py.
"""
from __future__ import annotations

import sqlite3
import threading
import time
from pathlib import Path

import httpx
import numpy as np

from . import config

SCHEMA_VERSION = 1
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
            self.db.execute("INSERT OR IGNORE INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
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

    def search(self, query: str, k: int | None = None, min_sim: float | None = None,
               include_pinned: bool = False) -> list[dict]:
        """Facts most related to query: [{'id', 'text', 'sim', 'source', 'pinned'}], best first."""
        k = k or config.MEMORY_TOP_K
        min_sim = config.MEMORY_MIN_SIM if min_sim is None else min_sim
        vec = self.embed([query], kind="query")
        if vec is None:
            return []
        with self._lock:
            hits = self._nearest(vec[0], k + (0 if include_pinned else len(self.pinned())))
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

    def count(self) -> dict:
        """How much Max knows: facts, people, face and voice prints."""
        with self._lock:
            q = lambda sql: self.db.execute(sql).fetchone()[0]  # noqa: E731
            return {"facts": q("SELECT count(*) FROM facts"), "pinned": q("SELECT count(*) FROM facts WHERE pinned=1"),
                    "people": q("SELECT count(*) FROM people"), "face_prints": q("SELECT count(*) FROM face_prints"),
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


_memory: Memory | None = None


def get_memory() -> Memory:
    """The shared Memory for this process (opened on first use)."""
    global _memory
    if _memory is None:
        _memory = Memory()
    return _memory
