"""Tests for T5a: what happens to an upload after complete."""

import hashlib
import uuid

CHUNK_SIZE = 8 * 1024 * 1024


def send_chunk(upload_client, file_id, index, data):
    """Send one chunk with the correct checksum."""
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Checksum-SHA256": hashlib.sha256(data).hexdigest(),
    }
    response = upload_client.put(
        f"/files/{file_id}/chunks/{index}", content=data, headers=headers
    )
    assert response.status_code == 200


def test_complete_merges_chunks_into_original_bytes(upload_client, upload_folder):
    """The merged video is byte for byte what the client uploaded."""
    # Each chunk uses a different letter, so a wrong order changes the result.
    size = 20 * 1024 * 1024
    video = (
        b"\x00\x00\x00\x18ftyp"
        + b"a" * (CHUNK_SIZE - 8)
        + b"b" * CHUNK_SIZE
        + b"c" * (size - 2 * CHUNK_SIZE)
    )
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": size}
    file_id = upload_client.post("/files", json=body).json()["id"]
    for index in range(3):
        start = index * CHUNK_SIZE
        send_chunk(upload_client, file_id, index, video[start : start + CHUNK_SIZE])

    response = upload_client.post(f"/files/{file_id}/complete")

    assert response.status_code == 202
    assert upload_client.get(f"/files/{file_id}").json()["status"] == "scanning"
    assert (upload_folder / file_id / "video.mp4").read_bytes() == video
    assert [path.name for path in (upload_folder / file_id).iterdir()] == ["video.mp4"]
