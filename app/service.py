"""Business rules and state transitions."""

import sqlite3

from app import repository


def check_health(connection: sqlite3.Connection) -> bool:
    """Say whether the database answers."""
    try:
        repository.ping_database(connection)
    except sqlite3.Error:
        return False
    return True
