"""All SQL lives here."""

import sqlite3


def ping_database(connection: sqlite3.Connection) -> None:
    """Run the smallest query, which raises if the connection is unusable."""
    connection.execute("SELECT 1").fetchone()


def insert_file(connection: sqlite3.Connection, file_record: dict) -> None:
    """Save a new file; raises IntegrityError if the request_id is already used."""
    with connection:
        connection.execute(
            """
            INSERT INTO files (id, request_id, file_name, size_bytes, chunk_size,
                               total_chunks, status, created_at, updated_at)
            VALUES (:id, :request_id, :file_name, :size_bytes, :chunk_size,
                    :total_chunks, :status, :created_at, :updated_at)
            """,
            file_record,
        )


def find_file_by_request_id(
    connection: sqlite3.Connection, request_id: str
) -> sqlite3.Row | None:
    """Return the file created by this request_id, if there is one."""
    return connection.execute(
        "SELECT * FROM files WHERE request_id = ?", (request_id,)
    ).fetchone()


def find_file_by_id(connection: sqlite3.Connection, file_id: str) -> sqlite3.Row | None:
    """Return one file, if it exists."""
    return connection.execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()


def begin_write(connection: sqlite3.Connection) -> None:
    """Start a transaction that takes the write lock immediately."""
    connection.execute("BEGIN IMMEDIATE")


def find_chunk(
    connection: sqlite3.Connection, file_id: str, index: int
) -> sqlite3.Row | None:
    """Return one saved chunk, if it exists."""
    return connection.execute(
        "SELECT * FROM chunks WHERE file_id = ? AND chunk_index = ?", (file_id, index)
    ).fetchone()


def insert_chunk(connection: sqlite3.Connection, chunk_record: dict) -> None:
    """Add a chunk row; the caller commits."""
    connection.execute(
        """
        INSERT INTO chunks (file_id, chunk_index, size_bytes, checksum, created_at)
        VALUES (:file_id, :chunk_index, :size_bytes, :checksum, :created_at)
        """,
        chunk_record,
    )


def list_chunk_indexes(connection: sqlite3.Connection, file_id: str) -> list[int]:
    """Return the saved chunk numbers of one file, lowest first."""
    rows = connection.execute(
        "SELECT chunk_index FROM chunks WHERE file_id = ? ORDER BY chunk_index", (file_id,)
    ).fetchall()
    return [row["chunk_index"] for row in rows]


def change_status(
    connection: sqlite3.Connection, file_id: str, old_status: str, new_status: str, now: str
) -> bool:
    """Change the status only if it is still old_status; the caller commits."""
    cursor = connection.execute(
        "UPDATE files SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
        (new_status, now, file_id, old_status),
    )
    return cursor.rowcount == 1


def list_chunks(connection: sqlite3.Connection, file_id: str) -> list[sqlite3.Row]:
    """Return the chunk rows of one file in merge order."""
    return connection.execute(
        "SELECT * FROM chunks WHERE file_id = ? ORDER BY chunk_index", (file_id,)
    ).fetchall()


def delete_chunk(connection: sqlite3.Connection, file_id: str, index: int) -> None:
    """Forget one chunk, so it has to be uploaded again; the caller commits."""
    connection.execute(
        "DELETE FROM chunks WHERE file_id = ? AND chunk_index = ?", (file_id, index)
    )
