"""Chunk files on disk."""

import hashlib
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


class DamagedChunk(Exception):
    """A saved chunk file is missing or no longer matches its checksum."""

    def __init__(self, index: int):
        """Keep the chunk number, so it can be uploaded again."""
        super().__init__(index)
        self.index = index


class WrongMergedSize(Exception):
    """The merged file does not have the size given at the start."""


def video_path(upload_folder: Path, file_id: str) -> Path:
    """Return where the merged video lives."""
    return upload_folder / file_id / "video.mp4"


def read_checked_chunk(upload_folder: Path, file_id: str, index: int, checksum: str) -> bytes:
    """Read one chunk and make sure it is still what was uploaded."""
    try:
        data = chunk_path(upload_folder, file_id, index).read_bytes()
    except FileNotFoundError:
        raise DamagedChunk(index)
    if hashlib.sha256(data).hexdigest() != checksum:
        raise DamagedChunk(index)
    return data


def merge_chunks(upload_folder: Path, file_id: str, chunks: list, expected_size: int) -> None:
    """Join the chunks into the video; it gets its real name only if every check passes."""
    final_path = video_path(upload_folder, file_id)
    part_path = final_path.with_name(f"{final_path.name}.part")

    # The finally block removes a half-written part; after the rename there is none.
    try:
        # Only one chunk is in memory at a time.
        merged_size = 0
        with part_path.open("wb") as part_file:
            for chunk in chunks:
                data = read_checked_chunk(
                    upload_folder, file_id, chunk["chunk_index"], chunk["checksum"]
                )
                part_file.write(data)
                merged_size += len(data)

        if merged_size != expected_size:
            raise WrongMergedSize()
        os.replace(part_path, final_path)
    finally:
        part_path.unlink(missing_ok=True)


def delete_video(upload_folder: Path, file_id: str) -> None:
    """Remove the merged video of a file that must not be used."""
    video_path(upload_folder, file_id).unlink(missing_ok=True)


def delete_chunks(upload_folder: Path, file_id: str, chunks: list) -> None:
    """Remove the chunk files once the video exists."""
    for chunk in chunks:
        chunk_path(upload_folder, file_id, chunk["chunk_index"]).unlink(missing_ok=True)
