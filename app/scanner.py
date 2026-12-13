"""The virus scanner interface and its mock."""

from pathlib import Path

CLEAN = "clean"
INFECTED = "infected"


class Scanner:
    """Anything that can check a video; a real scanner would implement this."""

    def scan(self, path: Path) -> str:
        """Return CLEAN or INFECTED for the file at this path."""
        raise NotImplementedError


class MockScanner(Scanner):
    """Stand-in that passes every file."""

    def scan(self, path: Path) -> str:
        """Always report the file as clean."""
        return CLEAN


def get_scanner() -> Scanner:
    """Provide the scanner, so tests can replace it."""
    return MockScanner()
