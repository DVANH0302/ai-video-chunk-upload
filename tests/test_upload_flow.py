"""Tests for T5b: the whole upload, from POST to ready."""

import hashlib
import sqlite3
import uuid

from app.main import app
from app.scanner import CLEAN, Scanner, get_scanner

CHUNK_SIZE = 8 * 1024 * 1024
SIZE = 20 * 1024 * 1024
# A 20 MiB "mp4" with a different letter per chunk, so a wrong order changes it.
VIDEO = (
    b"\x00\x00\x00\x18ftyp"
    + b"a" * (CHUNK_SIZE - 8)
    + b"b" * CHUNK_SIZE
    + b"c" * (SIZE - 2 * CHUNK_SIZE)
)
CHUNKS = [VIDEO[start : start + CHUNK_SIZE] for start in range(0, SIZE, CHUNK_SIZE)]


def create_upload(upload_client):
    """Start the 20 MiB upload and return the response."""
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": SIZE}
    return upload_client.post("/files", json=body)


def send_chunk(upload_client, file_id, index, data, checksum_of):
    """Send data as one chunk, with the checksum of checksum_of."""
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Checksum-SHA256": hashlib.sha256(checksum_of).hexdigest(),
    }
    return upload_client.put(
        f"/files/{file_id}/chunks/{index}", content=data, headers=headers
    )


def test_upload_20_mib_correctly_ends_ready(upload_client, upload_folder):
    """AC1: a correct upload becomes ready and is byte for byte the original."""
    # 1. Start the upload.
    created = create_upload(upload_client)
    assert created.status_code == 201
    assert created.json()["total_chunks"] == 3
    file_id = created.json()["id"]

    # 2. Send all three chunks.
    for index in range(3):
        response = send_chunk(upload_client, file_id, index, CHUNKS[index], CHUNKS[index])
        assert response.status_code == 200

    # 3. Complete it.
    completed = upload_client.post(f"/files/{file_id}/complete")
    assert completed.status_code == 202

    # 4. It is ready, and the merged file is the original.
    status = upload_client.get(f"/files/{file_id}").json()
    assert status["status"] == "ready"
    assert status["uploaded_chunks"] == [0, 1, 2]
    assert (upload_folder / file_id / "video.mp4").read_bytes() == VIDEO


def test_upload_with_wrong_and_missing_chunk_retries_to_ready(upload_client, upload_folder):
    """AC2: the client finds which chunks are missing, resends them and succeeds."""
    file_id = create_upload(upload_client).json()["id"]

    # 1. Chunk 0 is fine, chunk 1 arrives damaged, chunk 2 is never sent.
    assert send_chunk(upload_client, file_id, 0, CHUNKS[0], CHUNKS[0]).status_code == 200
    damaged_chunk = b"x" * len(CHUNKS[1])
    assert send_chunk(upload_client, file_id, 1, damaged_chunk, CHUNKS[1]).status_code == 422

    # 2. Complete is refused and names the missing chunks.
    refused = upload_client.post(f"/files/{file_id}/complete")
    assert refused.status_code == 409
    assert refused.json() == {"missing_chunks": [1, 2]}

    # 3. The client asks the server what it has.
    status = upload_client.get(f"/files/{file_id}").json()
    assert status["status"] == "pending"
    assert status["uploaded_chunks"] == [0]

    # 4. It resends the two chunks.
    for index in [1, 2]:
        response = send_chunk(upload_client, file_id, index, CHUNKS[index], CHUNKS[index])
        assert response.status_code == 200

    # 5. Complete now works and the file is the original.
    assert upload_client.post(f"/files/{file_id}/complete").status_code == 202
    assert upload_client.get(f"/files/{file_id}").json()["status"] == "ready"
    assert (upload_folder / file_id / "video.mp4").read_bytes() == VIDEO


def test_complete_scans_merged_video_before_ready(
    upload_client, upload_folder, database_path
):
    """The file is scanned once, and it is not ready while being scanned."""
    seen_by_scanner = []

    class RecordingScanner(Scanner):
        """Remember the path and the file status at the time of the scan."""

        def scan(self, path):
            """Record what was scanned, then pass it."""
            connection = sqlite3.connect(database_path)
            status = connection.execute("SELECT status FROM files").fetchone()[0]
            connection.close()
            seen_by_scanner.append((path, status))
            return CLEAN

    app.dependency_overrides[get_scanner] = RecordingScanner
    file_id = create_upload(upload_client).json()["id"]
    for index in range(3):
        send_chunk(upload_client, file_id, index, CHUNKS[index], CHUNKS[index])

    upload_client.post(f"/files/{file_id}/complete")

    assert seen_by_scanner == [(upload_folder / file_id / "video.mp4", "scanning")]
