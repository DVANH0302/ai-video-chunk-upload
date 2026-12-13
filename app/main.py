"""FastAPI app and routes."""

import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import BackgroundTasks, Body, Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import JSONResponse

from app import service
from app.db import get_connection, get_database_path, init_schema
from app.scanner import Scanner, get_scanner
from app.schemas import (
    CompleteUploadResponse,
    CreateFileRequest,
    CreateFileResponse,
    FileStatusResponse,
    UploadChunkResponse,
)
from app.storage import get_upload_folder


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Create the tables before the first request."""
    init_schema()
    yield


app = FastAPI(lifespan=lifespan)


def utc_now() -> datetime:
    """Return the current time in UTC."""
    return datetime.now(timezone.utc)


def get_clock() -> Callable[[], datetime]:
    """Provide the clock, so tests can replace it."""
    return utc_now


@app.get("/health")
def health(
    response: Response,
    connection: sqlite3.Connection = Depends(get_connection),
) -> dict[str, str]:
    """Report 200 if the database answers, otherwise 503."""
    if not service.check_health(connection):
        response.status_code = 503
        return {"status": "unavailable"}
    return {"status": "ok"}


@app.post("/files", status_code=201)
def create_file(
    body: CreateFileRequest,
    response: Response,
    connection: sqlite3.Connection = Depends(get_connection),
    clock: Callable[[], datetime] = Depends(get_clock),
) -> CreateFileResponse:
    """Start an upload: 201 for a new file, 200 for a replayed request_id."""
    try:
        saved_file, created = service.create_file(connection, clock, body)
    except service.FileTypeNotAllowed:
        raise HTTPException(415, "only .mp4 files are allowed")
    except service.FileTooLarge:
        raise HTTPException(413, "file is over 10GB")
    except service.RequestIdConflict:
        raise HTTPException(409, "request_id was used for a different upload")

    if not created:
        response.status_code = 200
    return CreateFileResponse(
        id=saved_file["id"],
        chunk_size=saved_file["chunk_size"],
        total_chunks=saved_file["total_chunks"],
        status=saved_file["status"],
    )


@app.put("/files/{file_id}/chunks/{index}")
def upload_chunk(
    file_id: str,
    index: int,
    data: bytes = Body(media_type="application/octet-stream"),
    x_checksum_sha256: str = Header(),
    connection: sqlite3.Connection = Depends(get_connection),
    clock: Callable[[], datetime] = Depends(get_clock),
    upload_folder: Path = Depends(get_upload_folder),
) -> UploadChunkResponse:
    """Save one chunk; sending the same bytes again also gives 200."""
    try:
        service.save_chunk(
            connection, clock, upload_folder, file_id, index, data, x_checksum_sha256
        )
    except service.UnknownFile:
        raise HTTPException(404, "unknown file")
    except service.InvalidChunk as error:
        raise HTTPException(422, str(error))
    except service.FileTypeNotAllowed:
        raise HTTPException(415, "chunk 0 is not an mp4")
    except service.ChunkConflict as error:
        raise HTTPException(409, str(error))

    return UploadChunkResponse(index=index, checksum=x_checksum_sha256.lower())


@app.get("/files/{file_id}")
def get_file(
    file_id: str,
    connection: sqlite3.Connection = Depends(get_connection),
) -> FileStatusResponse:
    """Show the status of an upload and which chunks are saved."""
    try:
        file, uploaded_chunks = service.get_file_status(connection, file_id)
    except service.UnknownFile:
        raise HTTPException(404, "unknown file")

    return FileStatusResponse(
        id=file["id"],
        file_name=file["file_name"],
        size=file["size_bytes"],
        status=file["status"],
        chunk_size=file["chunk_size"],
        total_chunks=file["total_chunks"],
        uploaded_chunks=uploaded_chunks,
    )


@app.post("/files/{file_id}/complete", status_code=202)
def complete_upload(
    file_id: str,
    response: Response,
    background_tasks: BackgroundTasks,
    connection: sqlite3.Connection = Depends(get_connection),
    clock: Callable[[], datetime] = Depends(get_clock),
    database_path: Path = Depends(get_database_path),
    upload_folder: Path = Depends(get_upload_folder),
    scanner: Scanner = Depends(get_scanner),
) -> CompleteUploadResponse:
    """Start the merge once: 202 when this call starts it, 200 if already started."""
    try:
        status, started = service.start_processing(connection, clock, file_id)
    except service.UnknownFile:
        raise HTTPException(404, "unknown file")
    except service.FileUnsafe:
        raise HTTPException(409, "file is unsafe")
    except service.MissingChunks as error:
        return JSONResponse({"missing_chunks": error.missing_chunks}, status_code=409)

    if started:
        background_tasks.add_task(
            service.process_file, file_id, database_path, upload_folder, clock, scanner
        )
    else:
        response.status_code = 200
    return CompleteUploadResponse(id=file_id, status=status)
