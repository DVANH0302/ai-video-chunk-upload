"""Tests for T7: what happens when the scanner does not pass a file."""

import hashlib
import uuid

from app.main import app
from app.scanner import INFECTED, Scanner, get_scanner

# A 1000-byte "mp4": bytes 4-7 are "ftyp", so it passes the type check.
VIDEO = b"\x00\x00\x00\x18ftyp" + b"a" * 992


def upload_and_complete(upload_client):
    """Upload a one-chunk file, call complete and return the file id."""
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": len(VIDEO)}
    file_id = upload_client.post("/files", json=body).json()["id"]
    headers = {
        "Content-Type": "application/octet-stream",
        "X-Checksum-SHA256": hashlib.sha256(VIDEO).hexdigest(),
    }
    sent = upload_client.put(f"/files/{file_id}/chunks/0", content=VIDEO, headers=headers)
    assert sent.status_code == 200
    assert upload_client.post(f"/files/{file_id}/complete").status_code == 202
    return file_id


def test_scan_infected_marks_unsafe_and_deletes_video(upload_client, upload_folder):
    """AC10: an infected file can never be used."""

    class InfectedScanner(Scanner):
        """Report every file as infected."""

        def scan(self, path):
            """Return the infected result."""
            return INFECTED

    app.dependency_overrides[get_scanner] = InfectedScanner

    # 1. Upload and complete; the scan finds a problem.
    file_id = upload_and_complete(upload_client)

    # 2. The file is unsafe, cannot be completed again and has no video.
    assert upload_client.get(f"/files/{file_id}").json()["status"] == "unsafe"
    refused = upload_client.post(f"/files/{file_id}/complete")
    assert refused.status_code == 409
    assert refused.json() == {"detail": "file is unsafe"}
    assert list((upload_folder / file_id).iterdir()) == []


def test_scan_error_marks_unsafe(upload_client, upload_folder):
    """AC11: a scanner that crashes must not let the file through."""

    class BrokenScanner(Scanner):
        """Fail on every file."""

        def scan(self, path):
            """Raise, as a scanner that is down would."""
            raise RuntimeError("scanner is down")

    app.dependency_overrides[get_scanner] = BrokenScanner

    # 1. Upload and complete; the scan crashes.
    file_id = upload_and_complete(upload_client)

    # 2. The file is unsafe and cannot be completed again.
    assert upload_client.get(f"/files/{file_id}").json()["status"] == "unsafe"
    refused = upload_client.post(f"/files/{file_id}/complete")
    assert refused.status_code == 409
    assert refused.json() == {"detail": "file is unsafe"}
    assert list((upload_folder / file_id).iterdir()) == []
