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
