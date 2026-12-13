"""Fixtures shared by all tests."""

import pytest
from fastapi.testclient import TestClient

from app.db import get_connection, get_database_path, init_schema, open_connection
from app.main import app
from app.storage import get_upload_folder


@pytest.fixture
def database_path(tmp_path):
    """Make a fresh database for one test."""
    path = tmp_path / "test.db"
    init_schema(path)
    return path


@pytest.fixture
def client():
    """Make a test client and remove dependency overrides afterwards."""
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def upload_folder(tmp_path):
    """Give each test its own folder for chunk files."""
    return tmp_path / "uploads"


@pytest.fixture
def upload_client(client, database_path, upload_folder):
    """Point the app at the test database and folder, one connection per request."""

    def connect_to_test_database():
        connection = open_connection(database_path)
        try:
            yield connection
        finally:
            connection.close()

    app.dependency_overrides[get_connection] = connect_to_test_database
    app.dependency_overrides[get_upload_folder] = lambda: upload_folder
    app.dependency_overrides[get_database_path] = lambda: database_path
    return client
