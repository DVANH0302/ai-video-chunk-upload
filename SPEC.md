# SPEC: Reliable video upload (chunked, scanned before use)

## 1. Requirements
<!-- AI: Do not build anything listed as out of scope. Items marked (assumed) are unconfirmed; treat them as true until changed. -->
### Functional
   - user can upload record video to cloud
   - before files is used (after uploaded) (asynchronous scanner should scan it first)
   - user can resume an interrupted upload by asking which chunks the server already has
   - user can check the upload and scan status of a file

### Non-functional
   - video files are uploaded reliably
   - file up to 10GB
   - filetype fixed : mp4
   - (assumed) 10GB = 10 * 1024^3 = 10,737,418,240 bytes
   - (assumed) "reliably" means: each chunk is checked by SHA-256; retrying any write is safe; an interrupted upload resumes without resending saved chunks
   - (assumed) chunk size is fixed at 8 MiB (the last chunk may be smaller), so at most 1280 chunks
   - (assumed) mp4 is checked by the `.mp4` name and by the bytes `ftyp` at offset 4 of chunk 0
   - (assumed) "cloud" is the local disk in this build
### Out of scope
   - user  auth , management
   - (assumed) real cloud storage and direct-to-storage (presigned) uploads
   - (assumed) a real virus scanner (only an interface with a mock)
   - download, playback, streaming, transcoding
   - (assumed) listing, deleting, and cleanup of abandoned uploads
   - (assumed) rate limits and storage quotas

## 2. Core entities and schema
<!-- AI: I write the main entities. Check them against Requirements and API and point out anything missing or wrong. Then write the schema: SQL, plus one line on why for each constraint and index. -->
### Entities
   - Files
   - Chunk
### Schema
(assumed) One file has many chunks. The scan result is kept in `files.status`, so there is no Scan entity.

```sql
CREATE TABLE files (
    id           TEXT PRIMARY KEY,
    request_id   TEXT NOT NULL UNIQUE,
    file_name    TEXT NOT NULL,
    size_bytes   INTEGER NOT NULL CHECK (size_bytes BETWEEN 1 AND 10737418240),
    chunk_size   INTEGER NOT NULL CHECK (chunk_size > 0),
    total_chunks INTEGER NOT NULL CHECK (total_chunks > 0),
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'merging', 'scanning', 'ready', 'unsafe')),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE chunks (
    file_id     TEXT NOT NULL REFERENCES files (id),
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    size_bytes  INTEGER NOT NULL CHECK (size_bytes > 0),
    checksum    TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (file_id, chunk_index)
);
```

| Constraint / index | Why |
|---|---|
| `files.id` primary key | Server-made UUID; also names the folder on disk, so `file_name` is never used in a path |
| `files.request_id` UNIQUE | A retried `POST /files` cannot create a second file; its index serves the replay lookup |
| `files.size_bytes` CHECK | The 10GB limit holds even if app validation is wrong |
| `files.chunk_size`, `total_chunks` CHECK | A file always has at least one real chunk to wait for |
| `files.status` CHECK | No unknown state can be stored |
| `chunks.file_id` foreign key | No chunk without a file (needs `PRAGMA foreign_keys = ON`) |
| `chunks` primary key `(file_id, chunk_index)` | A chunk is saved only once; its index also serves "all chunks of a file", so no extra index |
| `chunks.chunk_index`, `size_bytes` CHECK | Rejects impossible positions and empty chunks |

## 3. API endpoints
| Method | Path | Request | Success | Errors |
|---|---|---|---|---|
| GET | `/health` | none | 200 `{status: "ok"}` | 503 `{status: "unavailable"}` when the database does not answer |
| POST | `/files` | JSON `{request_id, file_name, size}` | 201 `{id, chunk_size, total_chunks, status}`; 200 same body on replay | 409 `request_id` reused with other data; 413 over 10GB; 415 not `.mp4`; 422 bad body |
| PUT | `/files/{id}/chunks/{index}` | raw bytes; header `X-Checksum-SHA256` | 200 `{index, checksum}`, also on a repeat with the same checksum | 404 unknown file; 409 other checksum already saved (in any status); 415 chunk 0 not mp4; 422 bad index, size or checksum |
| POST | `/files/{id}/complete` | none | 202 `{id, status}` when work starts; 200 `{id, status}` if already started or finished | 404 unknown file; 409 `{missing_chunks}`; 409 file `unsafe` |
| GET | `/files/{id}` | none | 200 `{id, file_name, size, status, chunk_size, total_chunks, uploaded_chunks}` (metadata only, no file bytes) | 404 unknown file |

Draft notes (replaced by the table above):

POST /files
   body : { file_name, size}

PUT /files/<id>
   body : { checksum }

POST /files/<id>/complete -> server merge the file if not already merge

### Validation
All items are (assumed).

| Field | Rule | Error |
|---|---|---|
| `request_id` | UUID | 422 |
| `file_name` | 1-255 characters | 422 |
| `file_name` | ends in `.mp4`, any letter case | 415 |
| `size` | integer, at least 1 | 422 |
| `size` | at most 10,737,418,240 | 413 |
| `index` | `0 <= index < total_chunks` | 422 |
| chunk body length | equals `chunk_size`; the last chunk equals the remaining bytes | 422 |
| `X-Checksum-SHA256` | 64 hex characters and equal to the hash of the body | 422 |
| chunk 0 | bytes 4-7 are `ftyp` | 415 |

## 4. High-level design
1. Post /files 
   upload metadata in db with status pending
2. Sending each chunk - POST /files/id
   - do check_sum 
   - save in chunk entities
3. Post /files/id/complete 
   - try merge chunks into file
   - do the scanner (mock just interface)

### Detailed flow (assumed)

```
Client                        API                               Disk / DB / Scanner
  |-- POST /files ------------->| insert file (pending)            DB
  |<- id, chunk_size -----------|
  |-- PUT chunks/{i} (repeat) ->| check size + SHA-256
  |                             | write temp file                  Disk
  |                             | BEGIN IMMEDIATE:
  |                             |   file still pending?
  |                             |   rename temp file, insert chunk Disk + DB
  |-- GET /files/{id} --------->| uploaded_chunks (to resume)
  |-- POST complete ----------->| all chunks saved?
  |                             | UPDATE pending -> merging
  |<- 202 ----------------------|
  |                             | background: merge by index       Disk
  |                             | merging -> scanning              DB
  |                             | Scanner.scan(path)               Scanner (mock)
  |                             | scanning -> ready / unsafe       DB
  |-- GET /files/{id} --------->| status
```

Status changes:

```
pending --complete--> merging --merged--> scanning --clean---------------> ready
   ^                     |                    +------infected or error---> unsafe
   +----merge error------+
```

- Every status change is one conditional `UPDATE ... WHERE id = ? AND status = ?` with a `rowcount` check, so two `complete` calls start the work only once.
- Merge and scan run after the response, using FastAPI `BackgroundTasks`.
- The merge copies chunk by chunk into a temp file, then renames it, so a 10GB file is never held in memory and a half-merged file is never visible.
- The scanner is an interface `scan(path) -> clean | infected`; `infected` or an exception means `unsafe`. It is injected with `Depends`.
- Known limit: if the server stops during `merging` or `scanning`, the file stays in that status.

## 5. Deep dives
<!-- AI: Build "Built" items exactly as written. "Discussed" items are for conversation only; do not build them. -->
### Built

**B1. Two `complete` calls at the same time**
- `pending -> merging` is one conditional `UPDATE`. Only the call with `rowcount = 1` starts the merge and gets 202.
- The other call gets 200 with the current status.

**B2. The same chunk sent again, at the same time or later**
- Inside one `BEGIN IMMEDIATE` transaction: look for the chunk row; if there is none and the file is `pending`, rename the temp file and insert the row.
- Same checksum as the saved row: 200, disk not touched. This also covers a late retry that arrives after `complete`.
- Different checksum: 409, disk not touched.

**B3. Two `POST /files` with the same `request_id`**
- `request_id` is UNIQUE. Catch `IntegrityError` and return the first file with 200.
- Same `request_id` with a different `file_name` or `size`: 409.

**B4. `complete` with missing chunks**
- Missing = indexes `0` to `total_chunks - 1` that have no chunk row.
- If any are missing: 409 `{missing_chunks}`, status stays `pending`, no merge.

**B5. The merge fails**
- Merge in the background into a `.part` file, and rename it only when everything passes.
- While merging, check each chunk file against its saved checksum. At the end, check that the merged size equals `size_bytes`.
- On any failure: delete the `.part` file and set status back to `pending`.
- If a chunk file is missing or damaged, also delete its row, in the same transaction as the status change. `GET` then shows it as not uploaded, the next `complete` returns 409 `{missing_chunks}`, and the client resends it.
- If the failure is not a bad chunk (for example a full disk), the next `complete` retries the merge without any re-upload.
- (assumed) Delete the chunk files after the rename succeeds. Keep the chunk rows.

**B6. The scanner finds a problem or throws an error**
- Both set status `unsafe`. There is no rescan: `complete` returns 409.
- (assumed) Delete the merged video and keep the file row.

### Discussed

| Scenario | Direction |
|---|---|
| Server stops during `merging` or `scanning` | A timeout (lease) on the status, so another `complete` can take over |
| Abandoned uploads fill the disk | A cleanup job for old `pending` files |
| Many large uploads at once | Clients upload straight to object storage with presigned multipart URLs |
| Slow or numerous scans | A job queue with separate scan workers |
| A scanner error marks a good file `unsafe` | A separate `scan_failed` status that can be rescanned |

## 6. Acceptance criteria
<!-- AI: Each row needs at least one test. -->
| AC | Scenario | Expected |
|---|---|---|
| AC1 | **Key:** upload a 20 MiB mp4 correctly: `POST /files`, send chunks 0, 1, 2, `complete` | 201 with `total_chunks` 3; each chunk 200; `complete` 202; `GET` shows `ready` and `uploaded_chunks` `[0,1,2]`; merged file is byte-for-byte the original |
| AC2 | **Key:** same file; chunk 1 is sent with wrong data for its checksum, chunk 2 is never sent; client calls `complete`, then `GET`, then resends 1 and 2 | Chunk 1 gets 422; `complete` 409 `{missing_chunks: [1,2]}`; `GET` shows `pending`, `uploaded_chunks` `[0]`; resends 200; `complete` 202; `ready`; merged file matches the original |
| AC3 | B1: two `complete` calls at once | One 202, one 200; merge and scan run exactly once |
| AC4 | B2: the same chunk sent twice at once | Both 200; exactly one chunk row |
| AC5 | B2: a saved chunk index is sent again with different data | 409; saved file and checksum unchanged |
| AC6 | B3: two `POST /files` at once with the same `request_id` | One 201, one 200, same `id`; exactly one file row |
| AC7 | B3: same `request_id` with a different `size` | 409; no new row |
| AC8 | B5: chunk 1 is damaged on disk before the merge | Status back to `pending`; `GET` shows `uploaded_chunks` `[0,2]`; `complete` 409 `[1]`; resend, `complete`, `ready` |
| AC9 | B5: the merge fails once with a write error | Status back to `pending`; no `.part` file; 3 chunk rows remain; next `complete` ends `ready` without re-upload |
| AC10 | B6: the scanner returns infected | `unsafe`; `complete` 409; merged video deleted |
| AC11 | B6: the scanner throws an error | `unsafe`; `complete` 409 |

## 7. Tasks
<!-- AI: Tick a task only after its tests pass. -->
Do the tasks in order. (assumed) Disk code goes in `app/storage.py` and the scanner interface in `app/scanner.py`.

- [x] **T1. Setup:** project dependencies, `db.py` with the schema, injected clock and DB connection, `GET /health`, app starts. No AC.
- [x] **T2. Create upload:** `POST /files` with its validation and `request_id` replay. AC6, AC7.
- [x] **T3a. Upload a chunk:** `PUT /files/{id}/chunks/{index}` with its validation. AC4, AC5.
- [x] **T3b. Read status:** `GET /files/{id}`. No AC of its own.
- [x] **T4. Complete:** missing-chunk check, `pending -> merging`, start the background job once. AC3.
- [x] **T5a. Merge, success path:** merge into `.part`, check chunks and size, rename, delete chunk files. No AC of its own.
- [x] **T5b. Scan, success path:** mock scanner, `ready`. AC1, AC2.
- [x] **T6. Merge failures:** back to `pending`, delete `.part`, drop a damaged chunk's row. AC8, AC9.
- [x] **T7. Scanner failures:** infected or error sets `unsafe`, delete the video. AC10, AC11.
- [x] **T8. Final check:** all tests pass, race tests pass 10 runs in a row, happy path by hand through `/docs`.

## 8. Definition of done
- All tests pass with one command, and every AC row has a passing test.
- Race tests pass 10 runs in a row.
- Each test uses a fresh temporary database and doesn't depend on other tests.
- The service starts, and the happy path works by hand through `/docs` or curl.
- No debug prints or dead code; work committed in small commits.

## 9. Changes during the session
<!-- AI: These override earlier sections. -->
### Follow-ups
### Known gaps
Main problems first.

| # | Gap | Effect | Possible fix |
|---|---|---|---|
| 1 | Merge and scan run as an in-memory `BackgroundTasks` job | If the server stops, or the job fails outside the merge and scan, the file stays `merging` or `scanning` for good | A timeout (lease) on the status, or a job queue |
| 2 | The scanner is a mock | Every file passes, so nothing is really scanned | Plug a real scanner into the `Scanner` interface |
| 3 | A scanner error sets `unsafe` | A short scanner outage blocks good files; the user must upload again | A `scan_failed` status that can be rescanned |
| 4 | Abandoned uploads are never cleaned up, and free disk space is not checked | Chunk files fill the disk; a merge needs about twice the file size | A cleanup job and a space check on `POST /files` |
| 5 | The whole chunk body is read into memory before its size is checked | A very large request can use up the server's memory | Limit the body size while reading it |
| 6 | `GET /health` only runs `SELECT 1` | It can report `ok` with a damaged or deleted database; if the database cannot be opened it returns 500, not 503 | Query a real table and handle the open error |
| 7 | Not tested: a 10GB file, a server stop during merge or scan, the 413 and 415 errors | Problems there would not be noticed | Add tests and one large manual run |