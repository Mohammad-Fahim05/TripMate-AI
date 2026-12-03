"""Safe online SQLite backup helper using Python's sqlite3 .backup() API."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import UTC, datetime
from pathlib import Path


def backup_sqlite_database(
    db_path: Path,
    backup_dir: Path,
    *,
    keep: int = 14,
) -> Path:
    """Create a consistent SQLite snapshot using the sqlite3 online backup API.

    Safe to run alongside active WAL readers/writers and verifies integrity with
    ``PRAGMA quick_check`` before pruning older backups beyond ``keep``.
    """
    if not db_path.exists():
        raise FileNotFoundError(f"SQLite database not found: {db_path}")

    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    destination = backup_dir / f"{db_path.stem}-{timestamp}.db"

    source_conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30.0)
    dest_conn = sqlite3.connect(str(destination), timeout=30.0)
    try:
        with dest_conn:
            source_conn.backup(dest_conn, pages=100, sleep=0.05)
        check_row = dest_conn.execute("PRAGMA quick_check;").fetchone()
        if not check_row or check_row[0] != "ok":
            raise RuntimeError(f"Backup integrity check failed: {check_row}")
    finally:
        dest_conn.close()
        source_conn.close()

    if keep > 0:
        existing = sorted(
            backup_dir.glob(f"{db_path.stem}-*.db"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in existing[keep:]:
            stale.unlink(missing_ok=True)

    return destination


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a consistent SQLite .backup snapshot.")
    parser.add_argument(
        "--db-path",
        type=Path,
        default=Path("/data/db/tripmate.db"),
        help="Path to the source SQLite database file.",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=Path("/data/backups"),
        help="Directory where timestamped SQLite backups are stored.",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=14,
        help="Number of recent backups to retain (0 disables pruning).",
    )
    args = parser.parse_args()

    out_path = backup_sqlite_database(args.db_path, args.backup_dir, keep=args.keep)
    print(f"SQLite backup created and verified: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
