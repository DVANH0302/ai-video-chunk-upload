"""Business rules and state transitions."""

import sqlite3
import uuid
from collections.abc import Callable
from datetime import datetime

from app import repository
from app.schemas import CreateFileRequest

CHUNK_SIZE = 8 * 1024 * 1024
MAX_FILE_SIZE = 10 * 1024**3


class FileTypeNotAllowed(Exception):
    """The file name does not end in .mp4."""


class FileTooLarge(Exception):
    """The file is over the 10GB limit."""


class RequestIdConflict(Exception):
    """The request_id was already used for a different upload."""


def check_health(connection: sqlite3.Connection) -> bool:
    """Say whether the database answers."""
    try:
        repository.ping_database(connection)
    except sqlite3.Error:
        return False
    return True


def check_file_is_allowed(file_name: str, size: int) -> None:
    """Reject a file that is not an mp4 or is too large."""
    if not file_name.lower().endswith(".mp4"):
        raise FileTypeNotAllowed()
    if size > MAX_FILE_SIZE:
        raise FileTooLarge()


def build_file_record(clock: Callable[[], datetime], new_file: CreateFileRequest) -> dict:
    """Build the row for a new pending upload."""
    now = clock().isoformat()
    return {
        "id": str(uuid.uuid4()),
        "request_id": str(new_file.request_id),
        "file_name": new_file.file_name,
        "size_bytes": new_file.size,
        "chunk_size": CHUNK_SIZE,
        # Division rounded up: the last chunk may be smaller.
        "total_chunks": (new_file.size + CHUNK_SIZE - 1) // CHUNK_SIZE,
        "status": "pending",
        "created_at": now,
        "updated_at": now,
    }


def find_replayed_file(
    connection: sqlite3.Connection, new_file: CreateFileRequest
) -> sqlite3.Row | None:
    """Return the file this request_id already created, if it is the same upload."""
    saved_file = repository.find_file_by_request_id(connection, str(new_file.request_id))
    if saved_file is None:
        return None

    same_name = saved_file["file_name"] == new_file.file_name
    same_size = saved_file["size_bytes"] == new_file.size
    if not (same_name and same_size):
        raise RequestIdConflict()
    return saved_file


def create_file(
    connection: sqlite3.Connection,
    clock: Callable[[], datetime],
    new_file: CreateFileRequest,
) -> tuple[dict | sqlite3.Row, bool]:
    """Create an upload once per request_id; the flag is False for a replay."""
    # 1. Reject a wrong file type or size.
    check_file_is_allowed(new_file.file_name, new_file.size)

    # 2. Try to save the file; UNIQUE on request_id stops duplicates.
    file_record = build_file_record(clock, new_file)
    try:
        repository.insert_file(connection, file_record)
    except sqlite3.IntegrityError:
        # 3. If the request_id is taken, answer with the first upload.
        saved_file = find_replayed_file(connection, new_file)
        if saved_file is None:
            raise
        return saved_file, False

    return file_record, True
