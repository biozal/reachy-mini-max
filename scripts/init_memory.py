"""Build (or update) Max's memory database, data/max.db.

    .venv/bin/python scripts/init_memory.py            # create / update
    .venv/bin/python scripts/init_memory.py --reindex  # re-embed every fact (after changing EMBED_MODEL)
    .venv/bin/python scripts/init_memory.py --list     # show everything Max knows

It is safe to run any number of times. It:
  1. creates the tables (facts + sqlite-vec index, people, face/voice prints),
  2. pins the facts from ABOUT_OWNER in max/profile.py,
  3. imports Hermes Agent's memories (~/.hermes/memories), if Hermes is enabled,
  4. imports face/voice prints from the old data/faces.npz and data/voices.npz files, if present,
  5. embeds any fact that has no vector yet,
  6. loads Max's knowledge: pop-culture packs (knowledge/packs/*.jsonl), style examples
     (knowledge/style.jsonl) and your private additions (knowledge/local/*.jsonl). Only new or
     changed entries are embedded, so re-running after an edit is quick.

To teach Max about yourself, run scripts/interview.py afterwards.

Embedding needs LM Studio running with the embedding model (EMBED_MODEL in max/config.py);
without it, facts are stored now and embedded on a later run (or when Max starts).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from max import config  # noqa: E402
from max.memory import Memory  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--reindex", action="store_true", help="re-embed every fact")
    ap.add_argument("--list", action="store_true", help="print all facts and people")
    args = ap.parse_args()

    mem = Memory()
    print(f"Memory database: {mem.path}")
    if args.list:
        for fid, text, source, pinned in mem.db.execute("SELECT id, text, source, pinned FROM facts ORDER BY id"):
            print(f"  {fid:4} {'📌' if pinned else '  '} [{source}] {text}")
        for (name,) in mem.db.execute("SELECT name FROM people ORDER BY name"):
            print(f"  person: {name}")
        for pack, kind, n in mem.db.execute("SELECT pack, kind, count(*) FROM knowledge GROUP BY pack, kind"):
            print(f"  knowledge: {pack} ({kind}) {n}")
        return

    print(f"  profile facts pinned:   {mem.sync_profile()} new")
    if config.HERMES_ENABLED:
        print(f"  Hermes memories:        {mem.import_hermes()} new")
    from max.faces import OLD_NPZ as FACES_NPZ
    from max.voices import OLD_NPZ as VOICES_NPZ
    print(f"  face prints imported:   {mem.import_npz('face', FACES_NPZ)}")
    print(f"  voice prints imported:  {mem.import_npz('voice', VOICES_NPZ)}")
    print(f"  facts embedded:         {mem.reindex(everything=args.reindex)}")
    if args.reindex:
        with mem.db:
            mem.db.execute("UPDATE knowledge SET hash = ''")   # forces every entry to be re-embedded
    try:
        for name, st in mem.load_knowledge().items():
            print(f"  knowledge {name + ':':22} " + ", ".join(f"{v} {k}" for k, v in st.items() if v))
    except RuntimeError as e:
        print(f"  ⚠ knowledge not loaded: {e}")
    missing = mem.db.execute("SELECT count(*) FROM facts WHERE id NOT IN (SELECT rowid FROM fact_vectors)").fetchone()[0]
    if missing:
        print(f"  ⚠ {missing} facts have no vector yet: is LM Studio running with {config.EMBED_MODEL}?")
    print("✓", mem.count())


if __name__ == "__main__":
    main()
