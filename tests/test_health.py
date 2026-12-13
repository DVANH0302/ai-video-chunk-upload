"""Tests for T1: setup and health check."""

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.db import get_connection, init_schema, open_connection
from app.main import app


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


def test_health_database_ok_returns_200(client, database_path):
    """A working database gives 200 ok."""
    connection = open_connection(database_path)
    app.dependency_overrides[get_connection] = lambda: connection

    response = client.get("/health")

    connection.close()
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_database_unavailable_returns_503(client, database_path):
    """A database that cannot answer gives 503 unavailable."""
    # A closed connection raises sqlite3.ProgrammingError on any query.
    closed_connection = open_connection(database_path)
    closed_connection.close()
    app.dependency_overrides[get_connection] = lambda: closed_connection

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_init_schema_creates_tables_files_and_chunks(database_path):
    """Startup creates exactly the two tables in the spec."""
    connection = sqlite3.connect(database_path)
    rows = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
    ).fetchall()
    connection.close()

    assert rows == [("chunks",), ("files",)]
