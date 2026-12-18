"""Restore Max's memory from a backup made by scripts/backup_memory.py.

    .venv/bin/python scripts/restore_memory.py latest
    .venv/bin/python scripts/restore_memory.py max-20261218-033000
    .venv/bin/python scripts/restore_memory.py /Volumes/Backup/max-20261218-033000 --with-profile

Stop Max first. The current data/max.db is kept as data/max.db.before-restore-<time>, so a
restore can itself be undone. Reminders come back too; max/profile.py only with --with-profile.
"""
import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from max import config  # noqa: E402
from backup_memory import backup_dir, backups  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("backup", help="'latest', a backup folder name, or a path")
    ap.add_argument("--with-profile", action="store_true", help="also restore max/profile.py")
    args = ap.parse_args()

    if subprocess.run(["pgrep", "-f", "python -m max.main"], capture_output=True).returncode == 0:
        sys.exit("Max is running: stop him first (Ctrl-C in his terminal).")
    if args.backup == "latest":
        if not backups():
            sys.exit(f"No backups in {backup_dir()}")
        src = backups()[-1]
    else:
        src = Path(args.backup)
        src = src if src.is_dir() else backup_dir() / args.backup
    if not (src / "max.db").exists():
        sys.exit(f"Not a Max backup: {src}")

    db = Path(config.MEMORY_DB)
    if db.exists():
        keep = db.with_name(f"{db.name}.before-restore-{time.strftime('%Y%m%d-%H%M%S')}")
        db.rename(keep)
        print(f"  current database kept as {keep.name}")
    for suffix in ("-wal", "-shm"):
        Path(str(db) + suffix).unlink(missing_ok=True)
    shutil.copy2(src / "max.db", db)
    if (src / "reminders.json").exists():
        shutil.copy2(src / "reminders.json", ROOT / "data" / "reminders.json")
    dest = Path(config.KNOWLEDGE_DIR) / "local"
    archive = src / "knowledge-local.tar.gz"
    if archive.exists() or (src / "knowledge-local").exists():
        if dest.exists():
            shutil.rmtree(dest)
        if archive.exists():
            shutil.unpack_archive(archive, dest, filter="data")   # refuses odd paths and links
        else:                                       # older backups: a plain folder
            shutil.copytree(src / "knowledge-local", dest)
    if args.with_profile and (src / "profile.py").exists():
        shutil.copy2(src / "profile.py", ROOT / "max" / "profile.py")
    print(f"✓ restored from {src}")
    print("  Knowledge (packs, style, docs) isn't in backups: it's rebuilt from knowledge/ when Max")
    print("  starts, or now with scripts/init_memory.py (LM Studio must be running; a few minutes).")


if __name__ == "__main__":
    main()
