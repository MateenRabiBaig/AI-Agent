"""Consistent backup of the SQLite database (safe while the app is running).

    python -m scripts.backup_db BACKUP_DIR [--db PATH] [--keep N]

Uses SQLite's online backup API, so the copy is a consistent snapshot even with pending WAL data (a plain file
copy of app.db would miss it). The backup contains personal data (leads): it is created readable by its owner only.
"""
import argparse
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

DEFAULT_DB = Path(os.environ.get("DATABASE_PATH", Path(__file__).resolve().parents[1] / "data" / "app.db"))


def backup_database(source: Path, dest_dir: Path, now: datetime | None = None, keep: int = 14) -> Path:
    source = Path(source)
    if not source.is_file():
        raise FileNotFoundError(f"Database not found: {source}")      # connect() would silently create an empty one
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    target = dest_dir / f"app-{stamp}.db"
    suffix = 1
    while target.exists():                                              # never overwrite an earlier backup
        target = dest_dir / f"app-{stamp}-{suffix}.db"
        suffix += 1

    src = sqlite3.connect(source)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
        if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise sqlite3.DatabaseError("Backup failed its integrity check")
    except Exception:
        dst.close(); src.close()
        target.unlink(missing_ok=True)                                  # do not leave a half-written backup behind
        raise
    finally:
        try: dst.close()
        except Exception: pass
        try: src.close()
        except Exception: pass
    if os.name == "posix":
        os.chmod(target, 0o600)

    for old in sorted(dest_dir.glob("app-*.db"))[:-keep] if keep > 0 else []:
        old.unlink()                                                    # keep only the newest `keep` backups
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description="Back up the Shellsort assistant database")
    parser.add_argument("dest", type=Path, help="folder to write the backup into")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="database file (default: $DATABASE_PATH or data/app.db)")
    parser.add_argument("--keep", type=int, default=14, help="how many backups to keep (0 = keep all)")
    args = parser.parse_args()
    try:
        print(backup_database(args.db, args.dest, keep=args.keep))
    except (OSError, sqlite3.Error) as exc:
        print(f"Backup failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())