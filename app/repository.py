"""All SQL lives here."""

import sqlite3


def ping_database(connection: sqlite3.Connection) -> None:
    """Run the smallest query, which raises if the connection is unusable."""
    connection.execute("SELECT 1").fetchone()
