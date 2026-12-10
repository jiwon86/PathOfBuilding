"""Journal initialization for the web service's local SQLite stores."""

import sqlite3
import time


def enable_wal(db: sqlite3.Connection) -> None:
    # Simultaneous first connections can receive BUSY immediately during a journal
    # lock upgrade. Only this idempotent step, before any writes, is retried.
    deadline = time.monotonic() + 5
    while True:
        try:
            mode = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            break
        except sqlite3.OperationalError as exc:
            if (
                exc.sqlite_errorcode != sqlite3.SQLITE_BUSY
                or time.monotonic() >= deadline
            ):
                raise
            time.sleep(0.025)
    if mode != "wal":
        raise sqlite3.OperationalError(
            "The web data directory must support SQLite WAL mode"
        )
