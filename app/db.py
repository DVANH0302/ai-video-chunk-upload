"""SQLite connection and schema."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

DATABASE_PATH = Path("data/app.db")

# IF NOT EXISTS because this runs on every startup.
SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    id           TEXT PRIMARY KEY,
    request_id   TEXT NOT NULL UNIQUE,
    file_name    TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL CHECK (size_bytes BETWEEN 1 AND 10737418240),
    chunk_size   INTEGER NOT NULL CHECK (chunk_size > 0),
    total_chunks INTEGER NOT NULL CHECK (total_chunks > 0),
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'merging', 'scanning', 'ready', 'unsafe')),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    file_id     TEXT NOT NULL REFERENCES files (id),
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    size_bytes  INTEGER NOT NULL CHECK (size_bytes > 0),
    checksum    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (file_id, chunk_index)
);
"""


def open_connection(database_path: Path) -> sqlite3.Connection:
    """Open a SQLite connection with foreign keys on."""
    # FastAPI may run a dependency and its endpoint in different threads.
    connection = sqlite3.connect(database_path, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def get_database_path() -> Path:
    """Provide the database path for background jobs, so tests can replace it."""
    return DATABASE_PATH


def get_connection() -> Iterator[sqlite3.Connection]:
    """Give one request its own connection and close it afterwards."""
    connection = open_connection(DATABASE_PATH)
    try:
        yield connection
    finally:
        connection.close()


def init_schema(database_path: Path = DATABASE_PATH) -> None:
    """Create the database folder and tables if they are missing."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = open_connection(database_path)
    try:
        connection.executescript(SCHEMA)
    finally:
        connection.close()
