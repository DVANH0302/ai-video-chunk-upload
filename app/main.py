"""FastAPI app and routes."""

import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Response

from app import service
from app.db import get_connection, init_schema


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
