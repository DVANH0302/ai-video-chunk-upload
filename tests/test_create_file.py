"""Tests for T2: create upload."""

import sqlite3
import threading
import uuid

import pytest

from app.db import get_connection, open_connection
from app.main import app


@pytest.fixture
def upload_client(client, database_path):
    """Point the app at the test database, with one connection per request."""

    def connect_to_test_database():
        connection = open_connection(database_path)
        try:
            yield connection
        finally:
            connection.close()

    app.dependency_overrides[get_connection] = connect_to_test_database
    return client


def read_file_rows(database_path):
    """Return every saved file as (id, size_bytes)."""
    connection = sqlite3.connect(database_path)
    rows = connection.execute("SELECT id, size_bytes FROM files").fetchall()
    connection.close()
    return rows


def test_same_request_id_at_once_creates_one_file(upload_client, database_path):
    """AC6: two requests racing on one request_id must not create two files."""
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": 1000}
    # The barrier releases both threads together, so the requests overlap.
    barrier = threading.Barrier(2)
    responses = []

    def send_request():
        barrier.wait()
        responses.append(upload_client.post("/files", json=body))

    # 1. Send the same request from two threads.
    threads = [threading.Thread(target=send_request) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    # 2. One request created the file and the other got it back.
    assert sorted(response.status_code for response in responses) == [200, 201]
    assert responses[0].json() == responses[1].json()

    # 3. Only one row was saved.
    assert read_file_rows(database_path) == [(responses[0].json()["id"], 1000)]


def test_same_request_id_different_size_returns_409(upload_client, database_path):
    """AC7: a request_id cannot be reused for another upload."""
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": 1000}
    first = upload_client.post("/files", json=body)

    second = upload_client.post("/files", json={**body, "size": 2000})

    assert first.status_code == 201
    assert second.status_code == 409
    assert read_file_rows(database_path) == [(first.json()["id"], 1000)]


def test_create_file_20_mib_returns_201_with_3_chunks(upload_client):
    """A 20 MiB file is split into three 8 MiB chunks, the last one smaller."""
    body = {"request_id": str(uuid.uuid4()), "file_name": "meeting.mp4", "size": 20971520}

    response = upload_client.post("/files", json=body)

    result = response.json()
    assert response.status_code == 201
    assert uuid.UUID(result.pop("id"))
    assert result == {"chunk_size": 8388608, "total_chunks": 3, "status": "pending"}
