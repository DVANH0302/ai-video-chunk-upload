"""Chunk files on disk."""

import os
import uuid
from pathlib import Path

UPLOAD_FOLDER = Path("data/uploads")


def get_upload_folder() -> Path:
    """Provide the upload folder, so tests can replace it."""
    return UPLOAD_FOLDER


def chunk_path(upload_folder: Path, file_id: str, index: int) -> Path:
    """Return where a saved chunk lives."""
    return upload_folder / file_id / f"{index}.chunk"


def write_temp_chunk(upload_folder: Path, file_id: str, index: int, data: bytes) -> Path:
    """Write the bytes to a temporary file that no other request uses."""
    final_path = chunk_path(upload_folder, file_id, index)
    final_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = final_path.with_name(f"{final_path.name}.{uuid.uuid4().hex}.tmp")
    temp_path.write_bytes(data)
    return temp_path


def publish_chunk(temp_path: Path, upload_folder: Path, file_id: str, index: int) -> None:
    """Rename the temporary file to the real chunk file in one atomic step."""
    os.replace(temp_path, chunk_path(upload_folder, file_id, index))
