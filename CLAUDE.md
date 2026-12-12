# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# Commands
- Run all tests: `uv run pytest -q`
- Run one test file: `uv run pytest tests/test_<name>.py -q`
- Run the server: `uv run fastapi dev app/main.py`

# Code layout
app/
  main.py        # FastAPI app and routes (add an APIRouter only if it gets long)
  schemas.py     # Pydantic request/response models
  service.py     # business rules and state transitions
  repository.py  # all SQL lives here
  db.py          # connection and schema init
tests/
  test_<feature>.py

- Routes are thin: validate, call the service, return.
- SQL only in repository.py. No SQL in routes or service.
- Inject the clock and the DB connection with Depends, so tests can use dependency_overrides.
- Plain `def` endpoints with sync sqlite3.
- If SPEC.md needs a different layout, SPEC.md wins.


# Working rules

## Decisions
- Implement the decisions in SPEC.md exactly. If you think one is wrong or missing, say so and wait. Do not pick alternatives yourself.
- State every assumption explicitly. Do not fill gaps in a spec or plan with your own choices.
- Do not change anything I did not ask for. If an extra change seems necessary, ask first.

## Process
- Work on one task at a time.
- Before writing code, list your plan in 3-5 bullets and wait for my approval.
- Run the tests before saying a task is done. Never claim "done" without showing the result.
- Do not commit. After the tests pass and you have reported, stop. I review the diff and tell you when to commit.


## Tests
- I give the key scenarios. Write tests for those first, exactly as described.
- Then you may add edge cases, but list the ones you added so I can cut or keep them.
- Every test needs a real assertion. Assert exact values, not loose ones (`== 1`, not `>= 1`).
- For concurrency or race tests, prove the test catches the bug: patch the guard out from the test side (e.g. `monkeypatch` the conditional `UPDATE ... WHERE` into an unconditional one), run it, confirm it fails, then remove the patch. Never edit app code to do this. Say in the Report how it was broken.
- If a test fails, find the root cause before changing code or the test.
- Name tests `test_<scenario>_<expected>`. Every test gets a one-line docstring saying what it proves; for concurrency tests, name the race it protects.
- Important tests (the key scenarios I give, and all concurrency tests) also get numbered step comments, same style as in Code: `# 1. ...`, `# 2. ...`.
- Comment any non-obvious setup, such as threads, slow bodies or patched values.

## Explanations
- Plans and Reports always use the full formats below, exactly, whatever the size of the task.
- Everything else (answers, questions, status updates): keep it short. No long essays unless I ask.

## Response format
Questions (before a task):
- A numbered list, at most 5. For each: the question, then 2-3 options with a one-line trade-off, and mark your recommendation with (recommended). Nothing else.

Plan (before writing code), in this order:
1. Title: `## Plan: <task> (<AC rows>)`
2. **Current** (only when the change alters existing behaviour): one or two lines on how the code works now, then a call-flow diagram.
3. **After this change:** a call-flow diagram in a code block, showing:
   - the real function names as `file.function()`, from the route down to the repository
   - every branch (success, retry, error) with the exception raised and the HTTP status
   - `NEW` next to each new function or exception
4. **Changes:** 3-5 bullets, each: what changes, in which file. Name unchanged files only if I might expect a change.
5. **Tests I will run:** the command and the AC rows, then a table: test name, setup, expected result.
6. End with "Do you approve this plan?"

Explain the main flow before any detail. Use plain English, diagrams and tables, not dense paragraphs.

Report (after a task), in this order:
- Title: `## Done: <task> (<AC rows>)`
- **Result:** pass or fail, the pass/fail counts, the command run, and how many tests are new.
1. **What changed in behaviour:** a table: case, before, now. For a new feature, leave out "before".
2. **How it works now:** a call-flow diagram, in the same style as the Plan diagram.
3. **Changes:** a table: file, function (mark `NEW`), what it does, why.
4. **Tests added:** a table: test name, setup, expected, what it proves. For race tests, also say that it failed against the broken version, and how it was broken.
5. **Check these when you review:** a table of the 2 riskiest places (clickable file:line), what each does, what could go wrong.
6. **Status:** a list: Assumptions, Skipped / unsure, Not tested, Commit, Next. Write "none" where empty. Then wait.

Use short table cells and plain English. Explain details in the tables, not in extra paragraphs.

## Code
- Keep it simple. No abstractions, config or features I did not ask for.
- Follow SPEC.md. If the code and the spec disagree, tell me instead of picking one.
- Comment the why, not the what. No comments that restate the code.
- Docstrings: one line per function, test functions included. Add a longer note only where something is non-obvious (locks, status transitions, atomic file writes, status codes).
- Core functions (the main business flows) have numbered step comments, one before each step: `# 1. ...`, `# 2. ...`, `# 3. ...`. These are allowed even when they say what the code does. Keep each to one line and put any "why" in the same step.

  ```python
  # 1. If this request_id was already saved, return that link.
  saved_link = find_saved_link(connection, request_id)
  if saved_link is not None:
      return saved_link

  # 2. Save a new link.
  ```

## Readability
- Write plain, straightforward code a junior engineer can read top to bottom. Prefer explicit steps over clever one-liners, nested comprehensions, custom decorators or metaprogramming.
- Use clear, descriptive names. Avoid single-letter names except for loop indexes and short-lived values like `h` for a hash.
- Keep nesting shallow. Use early returns and guard clauses instead of deep if/else.
- Use the standard library and the simplest tool that works. Do not add a library or pattern unless I ask.
- Keep functions small, one job each. If a function is over about 25 lines or does more than one job (validate, lock, write, commit), split it into named helpers. Route handlers should read as a short sequence of helper calls.
- Keep each diff small. If a task would add more than about 100 lines of non-test code, say so and propose a split before writing it.
- Behavior-preserving refactors must keep all tests green. Run them before and after.


## Concurrency
- Use the DB for correctness, not a Python lock: conditional `UPDATE ... WHERE`, then check `rowcount`; `UNIQUE` plus catching IntegrityError for "only once".
- Multi-statement read-then-write: one transaction (`BEGIN IMMEDIATE` on SQLite).
- Never check-then-act in two separate statements.
- Every write endpoint that clients may retry must be idempotent (request_id with UNIQUE).
- Time comes from an injected clock. No `time.sleep` in tests.
- Race tests use threads with a `threading.Barrier`.