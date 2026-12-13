"""Fixtures shared by all tests."""

import pytest
from fastapi.testclient import TestClient

from app.db import init_schema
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
