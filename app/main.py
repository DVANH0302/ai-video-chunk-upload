"""FastAPI app and routes."""

import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, HTTPException, Response

from app import service
from app.db import get_connection, init_schema
from app.schemas import CreateFileRequest, CreateFileResponse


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
