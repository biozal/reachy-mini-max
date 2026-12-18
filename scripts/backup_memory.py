"""Back up everything Max has learned: data/max.db (facts, knowledge, face & voice prints), reminders,
profile and knowledge/local/ (private persona, packs and ingested docs).

    .venv/bin/python scripts/backup_memory.py          # make a backup now
    .venv/bin/python scripts/backup_memory.py --list   # list backups

Safe while Max is running: it uses SQLite's online backup API, then checks the copy with
PRAGMA integrity_check. Each backup is a folder max-YYYYMMDD-HHMMSS/ in BACKUP_DIR
(max/config.py, default data/backups; override with the MAX_BACKUP_DIR environment variable,
e.g. an external drive). Only the newest BACKUP_KEEP backups are kept.

Run it on a schedule with scripts/schedule_backup.sh; restore with scripts/restore_memory.py.
Exits non-zero if the backup failed, so a scheduler can notice.
"""
import argparse
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from max import config  # noqa: E402

EXTRA_FILES = [ROOT / "data" / "reminders.json", ROOT / "max" / "profile.py"]


def backup_dir() -> Path:
    return Path(os.environ.get("MAX_BACKUP_DIR") or config.BACKUP_DIR).expanduser()


def backups() -> list[Path]:
    """Existing backups, oldest first."""
    d = backup_dir()
    return sorted(p for p in d.glob("max-*") if p.is_dir()) if d.exists() else []


def make_backup() -> Path:
    src = Path(config.MEMORY_DB)
    if not src.exists():
        raise FileNotFoundError(f"{src} doesn't exist yet (run scripts/init_memory.py or start Max)")
    dest = backup_dir() / time.strftime("max-%Y%m%d-%H%M%S")
    tmp = dest.with_name(dest.name + ".partial")
    tmp.mkdir(parents=True)
    # Online backup: consistent even while Max is writing. Then switch the copy out of WAL mode
    # and close everything, so the backup is one self-contained max.db file (no -wal/-shm).
    s, d = sqlite3.connect(src), sqlite3.connect(tmp / "max.db")
    try:
        s.backup(d)
        d.execute("PRAGMA journal_mode=DELETE")
        # Knowledge (packs, style, docs) is rebuilt from its files, so it's left out: this keeps
        # each backup a few MB instead of tens. Needs sqlite-vec to touch the vector table.
        import sqlite_vec
        d.enable_load_extension(True)
        sqlite_vec.load(d)
        with d:                                    # Max recreates these tables when he opens it
            for t in ("knowledge_vectors", "knowledge_fts"):
                d.execute(f"DROP TABLE IF EXISTS {t}")
            for t in ("knowledge_fts_ins", "knowledge_fts_del", "knowledge_fts_upd"):
                d.execute(f"DROP TRIGGER IF EXISTS {t}")
            d.execute("DELETE FROM knowledge")
            d.execute("DELETE FROM meta WHERE key = 'fts_built'")
        d.execute("VACUUM")
    finally:
        d.close()
        s.close()
    d = sqlite3.connect(tmp / "max.db")
    try:
        ok = d.execute("PRAGMA integrity_check").fetchone()[0]
        facts = d.execute("SELECT count(*) FROM facts").fetchone()[0]
        prints = d.execute("SELECT (SELECT count(*) FROM face_prints) + (SELECT count(*) FROM voice_prints)").fetchone()[0]
    finally:
        d.close()
    leftovers = [p.name for p in tmp.iterdir() if p.name != "max.db"]
    if leftovers:
        shutil.rmtree(tmp)
        raise RuntimeError(f"backup isn't self-contained (found {leftovers})")
    if ok != "ok":
        shutil.rmtree(tmp)
        raise RuntimeError(f"backup failed its integrity check: {ok}")
    for f in EXTRA_FILES:
        if f.exists():
            shutil.copy2(f, tmp / f.name)
    local = Path(config.KNOWLEDGE_DIR) / "local"  # private persona, packs and ingested docs
    if local.exists():
        shutil.make_archive(str(tmp / "knowledge-local"), "gztar", local)
    tmp.rename(dest)   # only complete, verified backups get the final name
    print(f"✓ {time.strftime('%Y-%m-%d %H:%M:%S')} backed up {facts} facts and {prints} face/voice prints to {dest}")
    return dest


def prune() -> None:
    old = backups()[:-config.BACKUP_KEEP] if config.BACKUP_KEEP > 0 else []
    for p in old:
        shutil.rmtree(p)
    if old:
        print(f"  removed {len(old)} old backup(s); keeping the newest {config.BACKUP_KEEP}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--list", action="store_true", help="list backups")
    args = ap.parse_args()
    if args.list:
        for p in backups():
            size = sum(f.stat().st_size for f in p.iterdir()) / 1e6
            print(f"  {p.name}  {size:.1f} MB")
        print(f"{len(backups())} backup(s) in {backup_dir()}")
        return
    try:
        make_backup()
        prune()
    except Exception as e:
        print(f"✗ {time.strftime('%Y-%m-%d %H:%M:%S')} backup failed: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
