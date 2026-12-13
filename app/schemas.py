"""Pydantic request and response models."""

from uuid import UUID

from pydantic import BaseModel, Field


class CreateFileRequest(BaseModel):
    """Body of POST /files."""

    request_id: UUID
    file_name: str = Field(min_length=1, max_length=255)
    size: int = Field(ge=1)


class CreateFileResponse(BaseModel):
    """What the client needs to start sending chunks."""

    id: str
    chunk_size: int
    total_chunks: int
    status: str


class UploadChunkResponse(BaseModel):
    """Confirms which chunk is saved."""

    index: int
    checksum: str


class FileStatusResponse(BaseModel):
    """Progress of one upload, without any file bytes."""

    id: str
    file_name: str
    size: int
    status: str
    chunk_size: int
    total_chunks: int
    uploaded_chunks: list[int]


class CompleteUploadResponse(BaseModel):
    """Where the upload is after a complete call."""

    id: str
    status: str
