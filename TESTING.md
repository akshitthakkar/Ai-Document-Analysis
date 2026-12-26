# Testing this project

## Current validation status

The test inventory below was inherited from the repository's earlier
revision. That revision documented 77 passing tests. Those historical counts
are **not** a verified result for this hardening branch.

This branch adds tests for Gemini API-key headers, conversation history,
rate-limit identity, atomic Redis rate limiting, structured JSON logging,
and an authenticated chat API-to-RAG flow. The current pass count must come
from the [GitHub Actions workflow](.github/workflows/ci.yml), not from the
historical table or from the presence of test files.

| Service | Location | Main test areas |
|---|---|---|
| `shared` | `shared/tests/` | JWT, password hashing, Redis Pub/Sub, atomic rate limiting, logging |
| `auth-service` | `auth-service/tests/` | register/login/refresh/me, business logic and API |
| `document-service` | `document-service/tests/` | upload/list/get, ownership isolation, chunker properties |
| `chat-service` | `chat-service/tests/` | RAG query, ownership, caching, Gemini headers, history and API integration |
| `ai-worker-service` | `ai-worker-service/tests/` | FAISS ownership, Celery tasks, embedding and search routes |
| `gateway-service` | `gateway-service/tests/` | proxy forwarding, header allowlist and rate limiting |


### Two real bugs found and fixed along the way

Writing property-based (`hypothesis`) tests for `document-service/app/utils/chunker.py`
- the function that splits extracted PDF text into chunks before
embedding - surfaced two genuine content-corruption bugs in the app
itself, not in the tests:

1. **Long unbroken runs of text got spurious spaces injected into them.**
   A stale loop variable was reused as the join separator on the
   character-level fallback path, so a chunk like a long URL or hash with
   no spaces/newlines anywhere would come out as `"h t t p s : / / ..."` -
   silently corrupting exactly the kind of token you don't want mangled
   before it's embedded and searched.
2. **The separator at a chunk boundary was silently dropped**, gluing
   adjacent words together (e.g. `"end of sentence"` + `"start of next"`
   became `"end of sentencestart of next"` with the space between them
   gone) whenever a chunk boundary fell exactly between two words.

Both are fixed in `app/utils/chunker.py` (delivered separately, see
below) via a rewrite that keeps separators as tokens in the split stream
instead of discarding them with `str.split()` and trying to patch them
back in afterward - the patch-up approach turned out to have its own
edge case where it could regenerate an identical over-length string
forever (`RecursionError`), so the fix also adds a hard-slice fallback
that guarantees termination no matter what the input looks like. All of
this was verified empirically (not just reasoned about) - see
`document-service/tests/unit/test_chunker_properties.py` and "How I
verified this" below.

All six suites are done. There's nothing left un-started, though the
"Extending this further" section below has a few ideas if you want more
depth in any one area (e.g. load/perf tests, contract tests between
services, testcontainers for a real Postgres/Redis integration tier).

## The pattern, in one paragraph

Every service is layered as **route -> service -> repository interface**.

Because the service layer only ever depends on the repository *interface*
(never on SQLAlchemy directly), we can substitute a small in-memory fake
for the repository in tests - no real Postgres needed. For the API layer,
FastAPI's `app.dependency_overrides` swaps the real dependency (`get_auth_service`,
`get_document_service`, ...) for one built on that same fake, so route tests
exercise real routing/validation/status-codes without a database, Redis, or
RabbitMQ running.

Two kinds of tests per service:
- **`tests/unit/`** - call the `*Service` class directly with a fake
  repository. Fastest, and where most business-rule coverage
  (duplicate email, wrong password, ownership checks, ...) should live.
- **`tests/api/`** - go through the real FastAPI routes with
  `httpx.AsyncClient` + `ASGITransport`, with dependencies overridden.
  Catches routing/schema/status-code mistakes a unit test can't.

## How to run

**Important: run each service's tests from *inside that service's
directory*, as a separate `pytest` invocation.** Every service has its own
top-level `app` package (`auth-service/app`, `document-service/app`, ...).
If you run `pytest` once from the repo root across all of them in a single
process, Python will only resolve `app` to whichever service's tests
import it first, and every other service's tests will silently import
the wrong code (or fail to import at all). Each service's `pytest.ini`
sets `pythonpath = .` for exactly this reason - keep the invocations separate.

```bash
# one-time setup: install shared + all service deps into a venv,
# same as the Dockerfile does
python -m venv .venv && source .venv/bin/activate
pip install -e .              # installs the `shared` package
pip install pytest pytest-asyncio httpx

# each service also needs its own runtime deps installed, e.g.:
pip install fastapi "sqlalchemy>=2.0" asyncpg "pydantic[email]" \
    "python-jose[cryptography]" "passlib[bcrypt]==1.7.4" "bcrypt==4.0.1" \
    python-multipart redis tenacity structlog pymupdf faiss-cpu numpy celery hypothesis

# ai-worker-service's tests stub out sentence_transformers (see
# tests/conftest.py) so you do NOT need to install it or download any
# model - that's deliberate, it's a huge/slow dependency and the actual
# embedding math isn't what those tests check.

# these env vars just need to be *present and well-formed* - none of
# these tests make a real DB/Redis/RabbitMQ connection
export POSTGRES_HOST=localhost POSTGRES_PORT=5432 POSTGRES_DB=test \
       POSTGRES_USER=test POSTGRES_PASSWORD=test \
       JWT_SECRET_KEY=test-secret JWT_ALGORITHM=HS256 ACCESS_TOKEN_EXPIRE_MINUTES=30 \
       REDIS_HOST=localhost REDIS_PORT=6379 \
       RABBITMQ_HOST=localhost RABBITMQ_PORT=5673 RABBITMQ_USER=guest RABBITMQ_PASSWORD=guest

# ai-worker-service also reads these directly - throwaway values are fine,
# tests override the actual paths used per-test anyway, this just needs
# to be present so Settings() doesn't fail to load:
export EMBEDDING_MODEL=fake-model VECTOR_STORE_DIR=/tmp/vs UPLOAD_DIR=/tmp/up

cd shared             && pytest tests -q ; cd ..
cd auth-service        && pytest -q ; cd ..
cd document-service    && pytest -q ; cd ..
cd chat-service         && pytest -q ; cd ..
cd ai-worker-service     && pytest -q ; cd ..
cd gateway-service        && pytest -q ; cd ..
```

Or add a `Makefile`/CI job that just loops over the service directories
and runs `pytest` in each - see "CI" below.

## Extending this further

Everything planned is done and verified, but if you want to go deeper:

- **Integration tier with real infra**: spin up real Postgres/Redis/RabbitMQ
  via `docker compose` (or `testcontainers-python`) for a smaller set of
  true end-to-end tests - e.g. actually run `alembic upgrade head` against a
  throwaway Postgres and hit the real repositories, or run a real Celery
  worker against a real RabbitMQ for one true `process_document` test. The
  fakes/mocks used everywhere else trade that realism for speed, which is
  the right tradeoff for most tests but not all of them.
- **Contract tests between services**: e.g. assert chat-service's
  `SearchRequest` payload shape matches what ai-worker-service's
  `SearchRequest` schema actually accepts, so a field rename on one side
  fails a test instead of failing silently at 3am.
- **Load/perf tests**: `FaissStore.search()` does a full-index scan and
  filters in Python (see the comment in `faiss_store.py`) - fine at small
  scale, but worth a benchmark test once you have real document volume, to
  know when to switch to a filtered/approximate index instead.
- **Property-based tests** (`hypothesis`) for `pdf_extractor.py`'s
  page-boundary handling and multi-page joins - the same technique that
  found the two chunker.py bugs above (see `test_chunker_properties.py`)
  would be worth pointing at this next; it just needs real/synthetic PDF
  fixtures rather than plain strings, which is more setup.

## CI

The repository now has a GitHub Actions matrix in
`.github/workflows/ci.yml`. It uses Python 3.12 and runs each service's
suite from that service's own directory, avoiding the conflicting top-level
`app` module names.

The workflow installs `.[dev]`; the heavy sentence-transformers model
dependency is deliberately isolated in the `[ai]` extra. The AI-worker tests
stub the embedding model, so downloading model weights is not required just
to run the unit/API test suite.

Check the Actions tab for the latest run and its per-service job results.
A workflow file being present is not evidence that the tests passed.

## Historical verification notes

The prior revision included a detailed account of test runs and bug fixes.
That account is retained in the repository's history, but it is not repeated
as a claim that the current hardening branch has already passed. Re-run the
workflow after each material change and use the reported job results as the
source of truth.

