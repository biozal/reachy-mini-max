"""Tests for Max's memory database, knowledge loading, backups and helpers.

    .venv/bin/python -m pytest -q

They run without LM Studio or the robot: embeddings come from a small deterministic fake
(hashed bag of words), and every test uses its own temporary database and folders.
"""
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from max import config  # noqa: E402
from max import memory as memory_mod  # noqa: E402
from max.memory import Memory  # noqa: E402


def fake_embed(self, texts, kind="document"):
    """Hashed bag of words: texts sharing words are similar, identical texts score 1.0."""
    out = np.zeros((len(texts), config.EMBED_DIM), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in re.findall(r"[a-z0-9_]+", t.lower()):
            out[i, int(hashlib.md5(w.encode()).hexdigest(), 16) % config.EMBED_DIM] += 1
    return out / (np.linalg.norm(out, axis=1, keepdims=True) + 1e-9)


@pytest.fixture
def mem(tmp_path, monkeypatch):
    monkeypatch.setattr(Memory, "embed", fake_embed)
    monkeypatch.setattr(config, "MEMORY_DB", tmp_path / "max.db")
    monkeypatch.setattr(config, "KNOWLEDGE_DIR", tmp_path / "knowledge")
    return Memory(tmp_path / "max.db")


# --- facts ----------------------------------------------------------------------------
def test_remember_add_unchanged_and_forget(mem):
    assert mem.remember("Sam's birthday is May 3rd.")["action"] == "added"
    assert mem.remember("Sam's  birthday is May 3rd.")["action"] == "unchanged"   # whitespace-normalised
    hits = mem.search("Sam birthday", min_sim=0.1)
    assert hits and hits[0]["text"] == "Sam's birthday is May 3rd."
    assert mem.forget("Sam's birthday", min_sim=0.1) == "Sam's birthday is May 3rd."
    assert mem.count()["facts"] == 0


def test_near_duplicate_replaces_old_fact(mem, monkeypatch):
    monkeypatch.setattr(memory_mod, "DUPLICATE_SIM", 0.8)
    mem.remember("Sam's favorite color for the kitchen walls is blue.")
    r = mem.remember("Sam's favorite color for the kitchen walls is green.")
    assert r["action"] == "updated" and "blue" in r["replaced"]
    assert [t for (t,) in mem.db.execute("SELECT text FROM facts")] == ["Sam's favorite color for the kitchen walls is green."]


def test_pinned_facts_are_excluded_from_search_unless_asked(mem):
    mem.remember("The dog is called Biscuit.", pinned=True)
    assert mem.pinned() == ["The dog is called Biscuit."]
    assert mem.search("dog called", min_sim=0.1) == []
    assert mem.search("dog called", min_sim=0.1, include_pinned=True)[0]["pinned"]


def test_update_and_delete(mem):
    fid = mem.remember("Alex likes tea.")["id"]
    mem.update(fid, "Alex likes coffee.")
    assert mem.search("Alex coffee", min_sim=0.1)[0]["text"] == "Alex likes coffee."
    assert mem.delete(fid) == "Alex likes coffee."
    assert mem.delete(fid) is None


def test_facts_saved_without_embedding_model_are_reindexed(mem, monkeypatch):
    monkeypatch.setattr(Memory, "embed", lambda self, texts, kind="document": None)
    mem.remember("Offline fact.")
    monkeypatch.setattr(Memory, "embed", fake_embed)
    assert mem.reindex() == 1
    assert mem.search("offline fact", min_sim=0.1)


# --- face & voice prints ----------------------------------------------------------------
def test_prints_round_trip(mem, tmp_path):
    a, b = np.random.rand(128).astype(np.float32), np.random.rand(192).astype(np.float32)
    mem.save_prints("face", {"Sam": [a]})
    mem.save_prints("voice", {"Sam": [b, b]})
    assert np.allclose(mem.load_prints("face")["Sam"][0], a)
    assert len(mem.load_prints("voice")["Sam"]) == 2
    assert mem.count()["people"] == 1
    np.savez(tmp_path / "old.npz", Alex=np.stack([a, a]))
    assert mem.import_npz("face", tmp_path / "old.npz") == 2
    assert set(mem.load_prints("face")) == {"Sam", "Alex"}
    assert (tmp_path / "old.npz.imported").exists()


# --- knowledge --------------------------------------------------------------------------
CARD = {"id": "short-circuit-1986", "title": "Short Circuit", "year": 1986, "kind": "movie",
        "themes": ["robots", "80s"], "about": "A military robot gets struck by lightning and comes alive.",
        "quotes": ["Number 5 is alive!"], "max_take": "Hero.", "use_when": ["someone needs input"]}


def write_knowledge(root: Path, cards=(CARD,), style=None, docs=None):
    (root / "packs").mkdir(parents=True, exist_ok=True)
    (root / "local").mkdir(parents=True, exist_ok=True)
    (root / "packs" / "robots.jsonl").write_text("".join(json.dumps(c) + "\n" for c in cards))
    if style is not None:
        (root / "style.jsonl").write_text("".join(json.dumps(s) + "\n" for s in style))
    if docs is not None:
        (root / "local" / "docs-acme.jsonl").write_text("".join(json.dumps(d) + "\n" for d in docs))


DOCS = [{"id": "a-0", "title": "Observers", "source": "x", "text": "Use the ObserverDiffer to compute changes between query results."},
        {"id": "a-1", "title": "Sync", "source": "x", "text": "Devices sync changes between query results peer to peer."},
        {"id": "a-2", "title": "Counters", "source": "x", "text": "The PN_COUNTER type supports increments."}]


def test_knowledge_load_is_incremental(mem):
    root = config.KNOWLEDGE_DIR
    write_knowledge(root, style=[{"user": "Good morning", "max": "Morning, soft-body."}], docs=DOCS)
    first = mem.load_knowledge()
    assert first["robots.jsonl"]["added"] == 1 and first["docs-acme.jsonl"]["added"] == 3
    again = mem.load_knowledge()
    assert all(v.get("added", 0) == 0 and v.get("changed", 0) == 0 for v in again.values())
    write_knowledge(root, cards=[dict(CARD, max_take="Still my hero.")], style=[], docs=DOCS)
    st = mem.load_knowledge()
    assert st["robots.jsonl"]["changed"] == 1 and st["style.jsonl"]["removed"] == 1
    (root / "local" / "docs-acme.jsonl").unlink()
    mem.load_knowledge()
    assert mem.count()["docs"] == 0 and mem.count()["cards"] == 1


def test_knowledge_search_is_partitioned_by_kind(mem):
    write_knowledge(config.KNOWLEDGE_DIR, docs=DOCS)
    mem.load_knowledge()
    vec = mem.query_vector("short circuit robot alive")
    assert all(h["pack"] == "robots" for h in mem.search_knowledge(vec, "card", 3, 0))
    assert all(h["pack"] == "docs-acme" for h in mem.search_knowledge(vec, "doc", 3, 0))


def test_hybrid_search_puts_exact_identifier_first(mem):
    write_knowledge(config.KNOWLEDGE_DIR, docs=DOCS)
    mem.load_knowledge()
    q = "changes between query results ObserverDiffer"
    hits = mem.search_knowledge(mem.query_vector(q), "doc", 2, 0.99, query=q)   # threshold only exact can pass
    assert hits and hits[0]["title"] == "Observers" and hits[0]["exact"]
    q2 = "what is PN_COUNTER"
    assert mem.search_knowledge(mem.query_vector(q2), "doc", 1, 0.99, query=q2)[0]["title"] == "Counters"


# --- conversation log ---------------------------------------------------------------------
def test_conversation_log(mem):
    now = time.time()
    mem.log_exchange("Sam", "recommend a robot movie", "Watch Short Circuit.", now - 2 * 86400)
    mem.log_exchange("", "what's the weather", "Sunny.", now - 60)
    assert "Short Circuit" in mem.search_conversations("robot movie recommend", min_sim=0.1)[0]
    assert len(mem.conversations_between(now - 3600, now + 1)) == 1
    assert mem.prune_conversations(1) == 1
    assert mem.count()["conversations"] == 1


# --- backup & restore -----------------------------------------------------------------------
def test_backup_leaves_out_knowledge_and_restore_rebuilds(mem, tmp_path, monkeypatch):
    import backup_memory
    import restore_memory
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(config, "BACKUP_KEEP", 2)
    monkeypatch.setattr(backup_memory, "EXTRA_FILES", [])
    monkeypatch.delenv("MAX_BACKUP_DIR", raising=False)
    write_knowledge(config.KNOWLEDGE_DIR, docs=DOCS)
    mem.load_knowledge()
    mem.remember("Sam's birthday is May 3rd.", pinned=True)
    mem.db.execute("PRAGMA wal_checkpoint(FULL)")

    dest = backup_memory.make_backup()
    names = {p.name for p in dest.iterdir()}
    assert names == {"max.db", "knowledge-local.tar.gz"}
    import sqlite3
    b = sqlite3.connect(dest / "max.db")
    assert b.execute("SELECT count(*) FROM facts").fetchone()[0] == 1
    assert b.execute("SELECT count(*) FROM knowledge").fetchone()[0] == 0
    b.close()

    for _ in range(3):                          # pruning keeps BACKUP_KEEP
        time.sleep(1.05)
        backup_memory.make_backup()
    backup_memory.prune()
    assert len(backup_memory.backups()) == 2

    mem.db.close()
    (config.KNOWLEDGE_DIR / "local" / "docs-acme.jsonl").unlink()
    monkeypatch.setattr(sys, "argv", ["restore_memory.py", "latest"])
    monkeypatch.setattr(restore_memory.subprocess, "run", lambda *a, **k: type("R", (), {"returncode": 1})())
    restore_memory.main()
    assert (config.KNOWLEDGE_DIR / "local" / "docs-acme.jsonl").exists()
    restored = Memory(config.MEMORY_DB)
    assert restored.pinned() == ["Sam's birthday is May 3rd."]
    assert restored.count()["docs"] == 0
    restored.load_knowledge()
    assert restored.count()["docs"] == 3 and restored.count()["cards"] == 1


# --- helpers ----------------------------------------------------------------------------
def test_check_packs_validator():
    from check_packs import check_card, check_style
    assert check_card(CARD) == []
    bad = dict(CARD, id="Bad Id", kind="song", themes=["nope"])
    errs = " ".join(check_card(bad))
    assert "bad id" in errs and "unknown themes" in errs and "songs must not have quotes" in errs
    assert check_style({"user": "hi"}) == ["missing max"]


def test_doc_chunking_keeps_code_blocks_whole():
    from ingest_docs import doc_entries
    md = "# Title\n\nIntro text that is long enough to keep around for sure.\n\n## Setup\n\n" \
         "```python\n# not a heading\nx = 1\n```\n\n" + "More words here. " * 30 + "\n\n<Note>\n\nInside a note.\n\n</Note>\n"
    entries = doc_entries("t", "Title", "src", md)
    text = "\n".join(e["text"] for e in entries)
    assert "# not a heading" in text and "<Note>" not in text
    assert all(len(e["text"]) <= 2400 for e in entries)
    assert any("Setup" in e["title"] or "Setup:" in e["text"] for e in entries)   # small sections merge, heading kept inline


def test_learning_json_repair():
    from max.learning import _parse
    assert _parse('{"add": ["jalape\\u00f1os"], "update": [], "delete": []}')["add"] == ["jalapeños"]
    assert _parse('{"add": ["bad \\u00f escape"], "update": [], "delete": []}')["add"] == ["bad 00f escape"]


def test_rocky_question_marker_kept_once_and_only_on_questions():
    from max.brain import Brain
    b = Brain.__new__(Brain)
    b._reply = lambda *a, **k: iter(["You eat lunch, question?", "Timer set, question?", "You sleep, question?"])
    assert list(b.reply("x")) == ["You eat lunch, question?", "Timer set.", "You sleep?"]
