"""Tests for T6: what happens when the merge fails."""

import errno
import sqlite3
from pathlib import Path

from tests.test_upload_flow import CHUNKS, VIDEO, create_upload, send_chunk


def upload_all_chunks(upload_client):
    """Start the 20 MiB upload, send its three chunks and return the id."""
    file_id = create_upload(upload_client).json()["id"]
    for index in range(3):
        response = send_chunk(upload_client, file_id, index, CHUNKS[index], CHUNKS[index])
        assert response.status_code == 200
    return file_id


def count_chunk_rows(database_path):
    """Return how many chunks the database knows about."""
    connection = sqlite3.connect(database_path)
    count = connection.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    connection.close()
    return count


def list_files(upload_folder, file_id):
    """Return the names of the files stored for one upload."""
    return sorted(path.name for path in (upload_folder / file_id).iterdir())


def test_merge_with_damaged_chunk_asks_for_it_again(upload_client, upload_folder):
    """AC8: a chunk damaged on disk is forgotten, resent and merged."""
    file_id = upload_all_chunks(upload_client)

    # 1. Damage chunk 1 on disk, after it was accepted.
    (upload_folder / file_id / "1.chunk").write_bytes(b"damaged")

    # 2. The merge fails, so the upload goes back to pending without chunk 1.
    assert upload_client.post(f"/files/{file_id}/complete").status_code == 202
    status = upload_client.get(f"/files/{file_id}").json()
    assert status["status"] == "pending"
    assert status["uploaded_chunks"] == [0, 2]
    assert list_files(upload_folder, file_id) == ["0.chunk", "1.chunk", "2.chunk"]

    # 3. The next complete names the chunk to resend.
    refused = upload_client.post(f"/files/{file_id}/complete")
    assert refused.status_code == 409
    assert refused.json() == {"missing_chunks": [1]}

    # 4. Resend it and complete.
    assert send_chunk(upload_client, file_id, 1, CHUNKS[1], CHUNKS[1]).status_code == 200
    assert upload_client.post(f"/files/{file_id}/complete").status_code == 202
    assert upload_client.get(f"/files/{file_id}").json()["status"] == "ready"
    assert (upload_folder / file_id / "video.mp4").read_bytes() == VIDEO


def test_merge_write_error_retries_without_reupload(
    upload_client, upload_folder, database_path, monkeypatch
):
    """AC9: a write error leaves no half file and keeps every uploaded chunk."""
    file_id = upload_all_chunks(upload_client)
    real_open = Path.open

    class DiskFullOnSecondWrite:
        """Wrap the part file so that its second write fails."""

        def __init__(self, part_file):
            self.part_file = part_file
            self.writes = 0

        def __enter__(self):
            return self

        def __exit__(self, *error_details):
            self.part_file.close()

        def write(self, data):
            self.writes += 1
            if self.writes == 2:
                raise OSError(errno.ENOSPC, "disk full")
            return self.part_file.write(data)

    def open_with_full_disk(path, *arguments, **keywords):
        opened_file = real_open(path, *arguments, **keywords)
        if path.name.endswith(".part"):
            return DiskFullOnSecondWrite(opened_file)
        return opened_file

    # 1. The disk fills up during the first merge only.
    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", open_with_full_disk)
        assert upload_client.post(f"/files/{file_id}/complete").status_code == 202

    # 2. Back to pending: no part file, and every chunk is still there.
    assert upload_client.get(f"/files/{file_id}").json()["status"] == "pending"
    assert list_files(upload_folder, file_id) == ["0.chunk", "1.chunk", "2.chunk"]
    assert count_chunk_rows(database_path) == 3

    # 3. Complete again, without sending any chunk.
    assert upload_client.post(f"/files/{file_id}/complete").status_code == 202
    assert upload_client.get(f"/files/{file_id}").json()["status"] == "ready"
    assert (upload_folder / file_id / "video.mp4").read_bytes() == VIDEO
