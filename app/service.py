"""Business rules and state transitions."""

import hashlib
import logging
import sqlite3
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from app import repository, storage
from app.db import open_connection
from app.scanner import CLEAN, Scanner
from app.schemas import CreateFileRequest

CHUNK_SIZE = 8 * 1024 * 1024
MAX_FILE_SIZE = 10 * 1024**3

logger = logging.getLogger(__name__)


class FileTypeNotAllowed(Exception):
    """The file name does not end in .mp4."""


class FileTooLarge(Exception):
    """The file is over the 10GB limit."""


class RequestIdConflict(Exception):
    """The request_id was already used for a different upload."""


class UnknownFile(Exception):
    """No file has this id."""


class InvalidChunk(Exception):
    """The chunk index, size or checksum is wrong."""


class ChunkConflict(Exception):
    """This chunk cannot be saved over what the server already has."""


class FileUnsafe(Exception):
    """The scanner did not pass this file."""


class MissingChunks(Exception):
    """Some chunks have not been saved yet."""

    def __init__(self, missing_chunks: list[int]):
        """Keep the missing chunk numbers for the response."""
        super().__init__(missing_chunks)
        self.missing_chunks = missing_chunks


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


def check_chunk(file: sqlite3.Row, index: int, data: bytes, checksum: str) -> None:
    """Reject a chunk that does not fit this file."""
    if not 0 <= index < file["total_chunks"]:
        raise InvalidChunk("chunk index is out of range")
    # The last chunk holds only the remaining bytes.
    expected_size = min(file["chunk_size"], file["size_bytes"] - index * file["chunk_size"])
    if len(data) != expected_size:
        raise InvalidChunk("chunk has the wrong size")
    if hashlib.sha256(data).hexdigest() != checksum:
        raise InvalidChunk("checksum does not match")
    if index == 0 and data[4:8] != b"ftyp":
        raise FileTypeNotAllowed()


def store_chunk_once(
    connection: sqlite3.Connection,
    upload_folder: Path,
    temp_path: Path,
    chunk_record: dict,
) -> None:
    """Keep the temporary file only if this chunk is not saved yet."""
    file_id = chunk_record["file_id"]
    index = chunk_record["chunk_index"]

    # The write lock makes "is it saved?" and "save it" one step; commits on exit.
    with connection:
        repository.begin_write(connection)
        saved_chunk = repository.find_chunk(connection, file_id, index)
        if saved_chunk is not None:
            if saved_chunk["checksum"] != chunk_record["checksum"]:
                raise ChunkConflict("chunk already saved with other data")
            return

        if repository.find_file_by_id(connection, file_id)["status"] != "pending":
            raise ChunkConflict("file no longer accepts chunks")

        storage.publish_chunk(temp_path, upload_folder, file_id, index)
        repository.insert_chunk(connection, chunk_record)


def build_chunk_record(
    clock: Callable[[], datetime], file_id: str, index: int, data: bytes, checksum: str
) -> dict:
    """Build the row for a saved chunk."""
    return {
        "file_id": file_id,
        "chunk_index": index,
        "size_bytes": len(data),
        "checksum": checksum,
        "created_at": clock().isoformat(),
    }


def save_chunk(
    connection: sqlite3.Connection,
    clock: Callable[[], datetime],
    upload_folder: Path,
    file_id: str,
    index: int,
    data: bytes,
    checksum: str,
) -> None:
    """Check a chunk and save it once."""
    # 1. Find the upload.
    file = repository.find_file_by_id(connection, file_id)
    if file is None:
        raise UnknownFile()

    # 2. Check the chunk against the upload.
    checksum = checksum.lower()
    check_chunk(file, index, data, checksum)

    # 3. Write to a temporary file first, outside the database lock.
    temp_path = storage.write_temp_chunk(upload_folder, file_id, index, data)

    # 4. Keep it if the chunk is new, and always remove the leftover.
    chunk_record = build_chunk_record(clock, file_id, index, data, checksum)
    try:
        store_chunk_once(connection, upload_folder, temp_path, chunk_record)
    finally:
        temp_path.unlink(missing_ok=True)


def get_file_status(
    connection: sqlite3.Connection, file_id: str
) -> tuple[sqlite3.Row, list[int]]:
    """Return one upload and the chunks the server already has."""
    file = repository.find_file_by_id(connection, file_id)
    if file is None:
        raise UnknownFile()
    return file, repository.list_chunk_indexes(connection, file_id)


def check_all_chunks_saved(connection: sqlite3.Connection, file: sqlite3.Row) -> None:
    """Raise MissingChunks if any chunk of this file has no row."""
    saved_chunks = set(repository.list_chunk_indexes(connection, file["id"]))
    missing_chunks = [i for i in range(file["total_chunks"]) if i not in saved_chunks]
    if missing_chunks:
        raise MissingChunks(missing_chunks)


def start_processing(
    connection: sqlite3.Connection, clock: Callable[[], datetime], file_id: str
) -> tuple[str, bool]:
    """Move a complete upload to merging; the flag is True only for the call that did it."""
    # The write lock keeps the checks and the status change together; commits on exit.
    with connection:
        repository.begin_write(connection)

        # 1. Find the upload.
        file = repository.find_file_by_id(connection, file_id)
        if file is None:
            raise UnknownFile()

        # 2. Refuse a file the scanner did not pass.
        if file["status"] == "unsafe":
            raise FileUnsafe()

        # 3. Already started or finished: just report it.
        if file["status"] != "pending":
            return file["status"], False

        # 4. Every chunk must be saved.
        check_all_chunks_saved(connection, file)

        # 5. Only the call that changes pending to merging starts the work.
        now = clock().isoformat()
        if repository.change_status(connection, file_id, "pending", "merging", now):
            return "merging", True
        return repository.find_file_by_id(connection, file_id)["status"], False


def return_to_pending(
    connection: sqlite3.Connection,
    clock: Callable[[], datetime],
    file_id: str,
    damaged_index: int | None,
) -> None:
    """Undo a failed merge; a damaged chunk is forgotten in the same transaction."""
    # One transaction, so nobody sees pending while the bad row still exists.
    with connection:
        repository.begin_write(connection)
        repository.change_status(
            connection, file_id, "merging", "pending", clock().isoformat()
        )
        if damaged_index is not None:
            repository.delete_chunk(connection, file_id, damaged_index)


def try_merge_chunks(
    connection: sqlite3.Connection,
    clock: Callable[[], datetime],
    upload_folder: Path,
    file: sqlite3.Row,
    chunks: list[sqlite3.Row],
) -> bool:
    """Build the video; on any failure put the upload back to pending."""
    file_id = file["id"]
    try:
        storage.merge_chunks(upload_folder, file_id, chunks, file["size_bytes"])
    except storage.DamagedChunk as error:
        logger.warning("chunk %s of file %s is damaged", error.index, file_id)
        return_to_pending(connection, clock, file_id, error.index)
        return False
    except Exception:
        # For example a full disk: the chunks are fine, so keep their rows.
        logger.exception("merge of file %s failed", file_id)
        return_to_pending(connection, clock, file_id, None)
        return False
    return True


def merge_upload(
    connection: sqlite3.Connection,
    clock: Callable[[], datetime],
    upload_folder: Path,
    file_id: str,
) -> bool:
    """Join the chunks and move the upload to scanning; False if the merge failed."""
    # 1. Merge the chunks into the video.
    file = repository.find_file_by_id(connection, file_id)
    chunks = repository.list_chunks(connection, file_id)
    if not try_merge_chunks(connection, clock, upload_folder, file, chunks):
        return False

    # 2. Move the upload on to scanning.
    with connection:
        repository.change_status(
            connection, file_id, "merging", "scanning", clock().isoformat()
        )

    # 3. Delete the chunk files; their rows stay.
    storage.delete_chunks(upload_folder, file_id, chunks)
    return True


def mark_unsafe(
    connection: sqlite3.Connection,
    clock: Callable[[], datetime],
    upload_folder: Path,
    file_id: str,
) -> None:
    """Block the file for good and remove the video."""
    # Status first: if the server stops here, the file is already unusable.
    with connection:
        repository.change_status(
            connection, file_id, "scanning", "unsafe", clock().isoformat()
        )
    storage.delete_video(upload_folder, file_id)


def scan_upload(
    connection: sqlite3.Connection,
    clock: Callable[[], datetime],
    upload_folder: Path,
    scanner: Scanner,
    file_id: str,
) -> None:
    """Mark the upload ready if the scanner says it is clean, otherwise unsafe."""
    # 1. Scan the merged video; a crashing scanner never passes a file.
    try:
        result = scanner.scan(storage.video_path(upload_folder, file_id))
    except Exception:
        logger.exception("scan of file %s failed", file_id)
        mark_unsafe(connection, clock, upload_folder, file_id)
        return

    # 2. Anything but clean is unsafe.
    if result != CLEAN:
        mark_unsafe(connection, clock, upload_folder, file_id)
        return

    # 3. Make the file ready.
    with connection:
        repository.change_status(
            connection, file_id, "scanning", "ready", clock().isoformat()
        )


def process_file(
    file_id: str,
    database_path: Path,
    upload_folder: Path,
    clock: Callable[[], datetime],
    scanner: Scanner,
) -> None:
    """Merge and scan one upload after complete."""
    # This runs after the response, so it needs its own connection.
    connection = open_connection(database_path)
    try:
        if merge_upload(connection, clock, upload_folder, file_id):
            scan_upload(connection, clock, upload_folder, scanner, file_id)
    finally:
        connection.close()
