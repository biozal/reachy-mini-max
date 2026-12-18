"""Get-to-know questions: cooldown, no repeats, skipped when answered in the interview."""
import json

import pytest

from max import config, curiosity


@pytest.fixture
def mem(tmp_path, monkeypatch):
    from max import memory
    m = memory.Memory(tmp_path / "t.db")
    monkeypatch.setattr(memory, "get_memory", lambda: m)
    monkeypatch.setattr(curiosity, "_already_known", lambda *a: False)
    return m


def test_cooldown_and_no_repeats(mem):
    q = curiosity.offer("Zed", False, "I just got back from a walk.", turns_so_far=5)
    assert q and q.get("guest")
    assert curiosity.asked("Zed", q, "Nice walk. " + q["q"])
    assert curiosity.offer("Zed", False, "It was really nice out today.", 6) is None   # cooldown
    asked = json.loads(mem.db.execute("SELECT value FROM meta WHERE key='get_to_know_asked:zed'").fetchone()[0])
    assert q["id"] in asked


def test_not_asked_if_reply_has_no_question(mem):
    q = curiosity.offer("Zed", False, "I just got back from a walk.", 5)
    assert not curiosity.asked("Zed", q, "Nice walk. Glad you enjoyed it.")


def test_waits_for_a_few_turns_and_skips_questions(mem):
    assert curiosity.offer("Zed", False, "I just got back from a walk.", 0) is None
    assert curiosity.offer("Zed", False, "What time is it right now?", 5) is None


def test_ask_me_something_forces_and_interview_answers_skip(mem):
    with mem.db:
        mem.db.execute("INSERT INTO meta VALUES ('interview_done:zed', ?)", (json.dumps(["fav-bands"]),))
    for _ in range(20):
        q = curiosity.offer("Zed", True, "Max, ask me something", 0)
        assert q and q["forced"] and q.get("interview") != "fav-bands"
