"""Tests for T3b: read upload status."""

import hashlib
import uuid

CHUNK_SIZE = 8 * 1024 * 1024


def send_chunk(upload_client, file_id, index, data):
    """Send one chunk with the correct checksum."""
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Checksum-SHA256": hashlib.sha256(data).hexdigest(),
    }
    return upload_client.put(f"/files/{file_id}/chunks/{index}", content=data, headers=headers)


def test_get_file_after_chunks_2_and_0_returns_uploaded_chunks_in_order(upload_client):
    """The client can see exactly which chunks are saved, so it can resume."""
    size = 20 * 1024 * 1024
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": size}
    file_id = upload_client.post("/files", json=body).json()["id"]
    last_chunk = b"c" * (size - 2 * CHUNK_SIZE)
    # Chunk 0 must carry "ftyp" at bytes 4-7.
    first_chunk = b"\x00\x00\x00\x18ftyp" + b"a" * (CHUNK_SIZE - 8)
    assert send_chunk(upload_client, file_id, 2, last_chunk).status_code == 200
    assert send_chunk(upload_client, file_id, 0, first_chunk).status_code == 200

    response = upload_client.get(f"/files/{file_id}")

    assert response.status_code == 200
    assert response.json() == {
        "id": file_id,
        "file_name": "meeting.mp4",
        "size": 20971520,
        "status": "pending",
        "chunk_size": 8388608,
        "total_chunks": 3,
        "uploaded_chunks": [0, 2],
    }


def test_get_file_unknown_id_returns_404(upload_client):
    """Asking about an upload that does not exist is an error."""
    response = upload_client.get(f"/files/{uuid.uuid4()}")

    assert response.status_code == 404
    assert response.json() == {"detail": "unknown file"}
