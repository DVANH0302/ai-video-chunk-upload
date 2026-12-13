"""Tests for T4: complete an upload."""

import hashlib
import threading
import uuid

import pytest

from app import service

CHUNK_SIZE = 8 * 1024 * 1024


@pytest.fixture
def processed_files(monkeypatch):
    """Replace the background job with a list of the file ids it was started for."""
    calls = []
    monkeypatch.setattr(service, "process_file", lambda file_id, *others: calls.append(file_id))
    return calls


def create_upload(upload_client, size):
    """Start an upload and return its id."""
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": size}
    return upload_client.post("/files", json=body).json()["id"]


def send_first_chunk(upload_client, file_id, size):
    """Send chunk 0 of the given size, with "ftyp" at bytes 4-7."""
    data = b"\x00\x00\x00\x18ftyp" + b"a" * (size - 8)
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Checksum-SHA256": hashlib.sha256(data).hexdigest(),
    }
    response = upload_client.put(f"/files/{file_id}/chunks/0", content=data, headers=headers)
    assert response.status_code == 200


def test_two_completes_at_once_starts_processing_once(upload_client, processed_files):
    """AC3: two complete calls racing must not start the merge twice."""
    file_id = create_upload(upload_client, 1000)
    send_first_chunk(upload_client, file_id, 1000)
    # The barrier releases both threads together, so the requests overlap.
    barrier = threading.Barrier(2)
    responses = []

    def send_complete():
        barrier.wait()
        responses.append(upload_client.post(f"/files/{file_id}/complete"))

    # 1. Call complete from two threads.
    threads = [threading.Thread(target=send_complete) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # 2. One call started the work and the other only saw it.
    assert sorted(response.status_code for response in responses) == [200, 202]
    for response in responses:
        assert response.json() == {"id": file_id, "status": "merging"}

    # 3. The background job ran exactly once.
    assert processed_files == [file_id]


def test_complete_with_missing_chunks_returns_409_and_stays_pending(
    upload_client, processed_files
):
    """The client is told which chunks to send, and nothing starts."""
    file_id = create_upload(upload_client, 20 * 1024 * 1024)
    send_first_chunk(upload_client, file_id, CHUNK_SIZE)

    response = upload_client.post(f"/files/{file_id}/complete")

    assert response.status_code == 409
    assert response.json() == {"missing_chunks": [1, 2]}
    assert upload_client.get(f"/files/{file_id}").json()["status"] == "pending"
    assert processed_files == []
