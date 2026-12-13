"""Tests for T3a: chunk upload."""

import hashlib
import sqlite3
import threading
import uuid

from app import storage

# A 1000-byte "mp4": bytes 4-7 are "ftyp", so it passes the type check.
VIDEO = b"\x00\x00\x00\x18ftyp" + b"a" * 992
OTHER_VIDEO = b"\x00\x00\x00\x18ftyp" + b"b" * 992


def create_upload(upload_client):
    """Start a one-chunk upload and return its id."""
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": len(VIDEO)}
    return upload_client.post("/files", json=body).json()["id"]


def send_chunk(upload_client, file_id, data):
    """Send chunk 0 with the correct checksum for its data."""
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Checksum-SHA256": hashlib.sha256(data).hexdigest(),
    }
    return upload_client.put(f"/files/{file_id}/chunks/0", content=data, headers=headers)


def read_chunk_checksums(database_path):
    """Return the checksum of every saved chunk row."""
    connection = sqlite3.connect(database_path)
    rows = connection.execute("SELECT checksum FROM chunks").fetchall()
    connection.close()
    return [row[0] for row in rows]


def list_files(upload_folder, file_id):
    """Return the names of the files stored for one upload."""
    return sorted(path.name for path in (upload_folder / file_id).iterdir())


def test_same_chunk_twice_at_once_saves_one_row(
    upload_client, database_path, upload_folder, monkeypatch
):
    """AC4: two requests racing on one chunk must save it once."""
    file_id = create_upload(upload_client)
    # Hold both requests until both temp files exist, so they reach the lock together.
    barrier = threading.Barrier(2)
    real_write_temp_chunk = storage.write_temp_chunk

    def write_then_wait(*arguments):
        temp_path = real_write_temp_chunk(*arguments)
        barrier.wait(timeout=5)
        return temp_path

    monkeypatch.setattr(storage, "write_temp_chunk", write_then_wait)
    responses = []

    # 1. Send the same chunk from two threads.
    threads = [
        threading.Thread(
            target=lambda: responses.append(send_chunk(upload_client, file_id, VIDEO))
        )
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # 2. Both requests succeed.
    assert [response.status_code for response in responses] == [200, 200]

    # 3. There is one row, one file and no temp file left.
    assert read_chunk_checksums(database_path) == [hashlib.sha256(VIDEO).hexdigest()]
    assert list_files(upload_folder, file_id) == ["0.chunk"]


def test_saved_chunk_with_different_data_returns_409(
    upload_client, database_path, upload_folder
):
    """AC5: a saved chunk is never overwritten by different bytes."""
    file_id = create_upload(upload_client)
    first = send_chunk(upload_client, file_id, VIDEO)

    second = send_chunk(upload_client, file_id, OTHER_VIDEO)

    assert first.status_code == 200
    assert second.status_code == 409
    assert (upload_folder / file_id / "0.chunk").read_bytes() == VIDEO
    assert read_chunk_checksums(database_path) == [hashlib.sha256(VIDEO).hexdigest()]
    assert list_files(upload_folder, file_id) == ["0.chunk"]


def test_upload_chunk_valid_returns_200_and_saves_file(upload_client, upload_folder):
    """A valid chunk is stored on disk exactly as sent."""
    file_id = create_upload(upload_client)

    response = send_chunk(upload_client, file_id, VIDEO)

    assert response.status_code == 200
    assert response.json() == {"index": 0, "checksum": hashlib.sha256(VIDEO).hexdigest()}
    assert (upload_folder / file_id / "0.chunk").read_bytes() == VIDEO
