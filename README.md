# Reliable video upload

Upload mp4 files up to 10GB in chunks. A file is `ready` only after a scanner passes it. The scanner is a mock, and files are stored on local disk.

Design, decisions and known gaps are in [SPEC.md](SPEC.md).

## Functional requirements

- Upload a recorded video.
- Resume an interrupted upload by asking which chunks the server already has.
- Check the upload and scan status of a file.
- Scan every file asynchronously before it can be used.

Out of scope: authentication, download and playback, real cloud storage, a real virus scanner, cleanup of abandoned uploads, rate limits and quotas.

## Non-functional requirements

| Requirement | How it is met |
|---|---|
| Files up to 10GB (10,737,418,240 bytes) | 8 MiB chunks, at most 1280; the merge holds one chunk in memory at a time |
| Reliable upload | SHA-256 check per chunk; a damaged chunk is resent alone |
| Safe retries | `request_id` is unique; a repeated chunk or `complete` does not run twice |
| Correct under concurrency | SQLite transactions, unique keys and conditional `UPDATE` |
| mp4 only | `.mp4` name, and `ftyp` at byte 4 of chunk 0 |

## High-level design

```
          POST /files, PUT chunks, complete, GET status
Client ───────────────────────────────────────────────> FastAPI app
                                                          │
                             ┌────────────────────────────┼───────────────────┐
                             ▼                            ▼                   ▼
                        SQLite (data/app.db)      Disk (data/uploads)   Background job
                        files, chunks             chunks, video.mp4     merge, then scan
                                                                              │
                                                                              ▼
                                                                      Scanner (mock)
```

1. `POST /files` saves the file as `pending`.
2. Each chunk is checked, written to a temporary file, then saved once.
3. `complete` checks that no chunk is missing, moves the file to `merging` and answers 202.
4. The background job merges the chunks, scans the video and sets `ready` or `unsafe`.

## Run

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv run fastapi dev app/main.py   # API docs at http://127.0.0.1:8000/docs
uv run pytest -q                 # tests
```

The database and uploads are written to `data/`, under the folder you run from.

## Upload a file

| Step | Call | Notes |
|---|---|---|
| 1 | `POST /files` `{request_id, file_name, size}` | Returns `id`, `chunk_size` (8 MiB) and `total_chunks` |
| 2 | `PUT /files/{id}/chunks/{index}` | Raw bytes, header `X-Checksum-SHA256`; index starts at 0; safe to repeat |
| 3 | `POST /files/{id}/complete` | Starts merge and scan; 409 lists any `missing_chunks` |
| 4 | `GET /files/{id}` | Status and `uploaded_chunks`, used to check progress or resume |

`GET /health` reports whether the service is up.

## File status

```
pending -> merging -> scanning -> ready
   ^          |            \----> unsafe   (infected or scanner error; video deleted)
   \----------/  merge failed: call complete again, resend any missing chunk
```

## Layout

| File | Holds |
|---|---|
| `app/main.py` | Routes |
| `app/service.py` | Rules and status changes |
| `app/repository.py` | All SQL |
| `app/storage.py` | Chunk and video files |
| `app/scanner.py` | Scanner interface and mock |
| `app/db.py`, `app/schemas.py` | Schema and connection; request and response models |

## Main limits

- No authentication.
- A server stop during merge or scan leaves the file stuck in that status.
- A scanner error deletes the video, and it must be uploaded again.
