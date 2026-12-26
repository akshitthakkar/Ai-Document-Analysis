# Architecture decisions and trade-offs

This document records decisions that are visible in the current implementation.
It is not evidence that a particular contributor made every original choice.
Confirm personal ownership before describing these as decisions you personally made.

## 1. Service boundaries and communication

**Current implementation:** Authentication, document management, chat/RAG, the gateway, and AI-worker responsibilities are separated into FastAPI services. The shared `ServiceClient` is used for synchronous inter-service HTTP calls; Celery task names are used for background work.

**Why this is useful:** Each service has a relatively clear responsibility and can be tested through its own API and service layer.

**Trade-offs:** Multiple services increase operational work: configuration, migrations, network failures, deployment coordination, and cross-service tests. For a small product, a modular monolith could be simpler. Keep this architecture only while independent service boundaries provide enough value.

## 2. PostgreSQL for durable application state

**Current implementation:** PostgreSQL stores users and document metadata. SQLAlchemy and Alembic provide persistence and schema migrations.

**Why this is useful:** Relational constraints and transactions are suitable for user identity, document ownership, and lifecycle metadata.

**Trade-offs:** Database availability and migrations become operational dependencies. Large files and vector indexes should not be stored as ordinary relational rows; the current design stores document files and the FAISS index separately.

## 3. RabbitMQ and Celery for background processing

**Current implementation:** RabbitMQ is the Celery broker for background document-processing jobs. Redis is not used as the message broker.

**Why this is useful:** Expensive extraction and embedding tasks can run outside the upload request path and be retried independently.

**Trade-offs:** A broker and worker fleet add failure modes and require task idempotency, retry policies, monitoring, and dead-letter handling. Task completion is asynchronous, so clients need a reliable status mechanism.

## 4. Redis for short-lived state and coordination

**Current implementation:** Redis is used for response caching, session/history state, rate-limit counters, token blacklist entries, and document-status Pub/Sub.

**Why this is useful:** These operations are latency-sensitive and naturally expire or are transient.

**Trade-offs:** Redis is not the source of truth for durable user or document records. Pub/Sub messages are not durable and can be missed by disconnected clients; persisted document status must remain authoritative. Rate-limit increment and expiry should be atomic to avoid orphaned counters.

## 5. Stateless JWT verification

**Current implementation:** The auth service issues signed access tokens. Other services validate the token locally using the shared signing configuration.

**Why this is useful:** Request authentication does not require an auth-service network call for every API request.

**Trade-offs:** Signing-key distribution and rotation must be handled carefully. Revocation needs an explicit mechanism (the code includes a Redis token blacklist). Authorization claims must be issued only by trusted server-side code.

## 6. FAISS as the vector index

**Current implementation:** The AI worker uses a local FAISS index for embedding retrieval and stores document ownership metadata separately.

**Why this is useful:** It provides a practical local vector-search implementation without requiring a separately managed vector database.

**Trade-offs and limits:** Local indexes introduce persistence, backup, concurrency, filtering, and horizontal-scaling concerns. The current implementation is not evidence of a multi-node vector search system. Benchmark filtered search and index rebuild behaviour before claiming production-scale performance.

## 7. Retrieval-augmented generation

**Current implementation:** Chat requests retrieve document chunks from the worker, build a context prompt, and call Gemini. The answer cache is scoped by user, question, retrieved context, and recent conversation turns. Conversation history is bounded to six turns.

**Why this is useful:** Retrieval provides document grounding, while bounded history lets follow-up questions resolve references without sending an unlimited transcript.

**Trade-offs and limits:** Retrieved text can be incomplete or irrelevant, and model output can still be unsupported. Conversation history is context, not evidence. The system needs a measured retrieval/grounding evaluation before any quality claim is made. Prompt length, latency, model quotas, and provider costs are additional constraints.

## 8. Shared outbound HTTP client

**Current implementation:** Services use a shared HTTPX-based `ServiceClient` with timeouts and retry handling for eligible transient failures.

**Why this is useful:** Connection policy is consistent and easier to test.

**Trade-offs:** Retrying non-idempotent operations can duplicate side effects unless the operation is protected by idempotency. Streaming requests do not use the same retry behaviour because a partially delivered stream cannot safely be replayed.

## 9. Local development and container networking

**Current implementation:** Docker Compose starts infrastructure, service processes, workers, and the static frontend. Host PostgreSQL uses port 5434 mapped to container port 5432. RabbitMQ AMQP is published on 5673 and its management UI on 15673.

**Why this is useful:** Host port choices avoid colliding with common local database installations and give a reproducible local environment.

**Trade-offs:** Host-run processes and container-run processes must use different hostnames/ports. Values in `.env.example` are for local development only and must not be reused as production credentials.

## 10. Security and rate limiting

**Current implementation:** The gateway applies a Redis fixed-window rate limit. The request's transport client address is used as the identity rather than the caller-controlled bearer header. Redis increments and expiry are executed atomically.

**Why this is useful:** A caller cannot create a fresh bucket simply by changing arbitrary Authorization header text, and bearer credentials are not embedded in Redis key names.

**Trade-offs:** Behind a reverse proxy, the application must be configured to trust only known proxy addresses before relying on forwarded client IP information. Otherwise all clients may appear to share the proxy address, or untrusted forwarded headers could be spoofed.

## Alternatives to revisit

- **Modular monolith:** simpler deployment and local development if independent service scaling is not required.
- **Managed vector database or PostgreSQL vector extension:** worth evaluating when index size, filtering, multi-instance access, or persistence requirements outgrow a local FAISS index.
- **Durable event/status store:** useful if clients must recover missed processing events after reconnecting.
- **Sliding-window or token-bucket rate limiter:** may provide smoother limits than the current fixed window, at the cost of more state/logic.
- **Provider abstraction:** useful if model portability, fallback, or multi-provider cost controls become requirements.
