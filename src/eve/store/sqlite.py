from __future__ import annotations

import sqlite3
from pathlib import Path

STORAGE_VERSION = 1
BUSY_TIMEOUT_MS = 250
CONNECT_TIMEOUT_S = 0.25

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    lineage_id TEXT NOT NULL,
    head_revision INTEGER NOT NULL,
    head_state_id TEXT NOT NULL,
    language_version TEXT NOT NULL,
    storage_version INTEGER NOT NULL,
    source_kind TEXT NOT NULL,
    source_path TEXT,
    source_root TEXT,
    source_relpath TEXT,
    source_version TEXT,
    original_source TEXT,
    filename TEXT NOT NULL,
    discarded INTEGER NOT NULL DEFAULT 0,
    load_failed INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS discarded_sessions (
    session_id TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS revisions (
    session_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    parent_revision INTEGER,
    state_id TEXT NOT NULL,
    parent_state_id TEXT,
    lineage_id TEXT NOT NULL,
    language_version TEXT NOT NULL,
    graph_json TEXT NOT NULL,
    diagnostics_json TEXT NOT NULL,
    failed_publication INTEGER NOT NULL DEFAULT 0,
    change_json TEXT NOT NULL,
    PRIMARY KEY (session_id, revision),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id)
);

CREATE TABLE IF NOT EXISTS receipts (
    session_id TEXT NOT NULL,
    op_id TEXT NOT NULL,
    request_fingerprint TEXT NOT NULL,
    method TEXT NOT NULL,
    result_json TEXT NOT NULL,
    result_revision INTEGER NOT NULL,
    PRIMARY KEY (session_id, op_id),
    FOREIGN KEY (session_id) REFERENCES sessions(session_id)
);
"""


class StoreError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def initialize_store(path: str | Path) -> Path:
    store_path = Path(path)
    store_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(store_path)
    try:
        conn.executescript(SCHEMA)
        row = conn.execute("SELECT value FROM meta WHERE key = 'storage_version'").fetchone()
        if row is None:
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('storage_version', ?)",
                (str(STORAGE_VERSION),),
            )
            conn.execute(
                "INSERT OR IGNORE INTO meta(key, value) VALUES ('language_version', ?)",
                ("0.1",),
            )
            stored = conn.execute("SELECT value FROM meta WHERE key = 'storage_version'").fetchone()
            if stored is not None:
                _reject_incompatible(int(stored["value"]))
        else:
            _reject_incompatible(int(row["value"]))
        conn.commit()
    finally:
        conn.close()
    return store_path


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(
        str(path),
        timeout=CONNECT_TIMEOUT_S,
        isolation_level=None,
        check_same_thread=True,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def require_compatible(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT value FROM meta WHERE key = 'storage_version'").fetchone()
    if row is None:
        raise StoreError("STORAGE_VERSION", "session store is not initialized")
    _reject_incompatible(int(row["value"]))


def is_busy_error(exc: BaseException) -> bool:
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    message = str(exc).lower()
    return "locked" in message or "busy" in message


def _reject_incompatible(version: int) -> None:
    if version != STORAGE_VERSION:
        raise StoreError(
            "STORAGE_VERSION",
            f"incompatible storage version {version}; expected {STORAGE_VERSION}",
        )
