# Architecture

Phase 1 implements owner authentication, private storage, health and browser navigation. The worker probes database and storage availability. The ingestion, provider and financial paths in this document describe later phases.

Phase 2 adds a shared transactional business service and a Vietnamese AG Grid Community explorer. Each write locks and validates the version of its catalog row or invoice parent. The manual evidence path admits one image at a time through the API and preserves the source bytes. It uses no queue, OCR, or external processing.

Phase 3 adds authenticated intake and one serial extraction worker backed by PostgreSQL. A short transaction claims a job, a heartbeat extends its lease, and a fenced transaction appends OCR and extraction results. Network calls and OCR run outside transactions. Extraction data never updates invoice or item values.

Phase 4 adds a review service shared by the worker and draft writes. It materializes targeted, version-scoped questions and proposes catalog matches. Publication takes an invoice lock and a short advisory lock for duplicate screening, revalidates the typed draft, then appends evidence and audit in the same transaction. Standalone void preserves the financial snapshot.

Phase 5 adds persistent local chat and server-sent events. An upload creates chat links and queues OCR in the same transaction. The worker finalizes the stored reply alongside its linked job. Text clarification uses a bounded local parser and explicit confirmation. The API streams snapshots and canonical text without holding DB connections across waits. Phase 6 adds model-driven retrieval and conversational tools.

```mermaid
flowchart LR
  B[Browser] --> W[Nginx and static React]
  W --> A[FastAPI]
  A --> P[(PostgreSQL)]
  J[Worker] --> P
  A --> S[(Private image volume)]
  J --> S
  J --> O[OpenAI]
  A --> O
```

React/TypeScript/Vite, Tailwind and accessible components use React Router, TanStack Query, AG Grid Community and Recharts. Serve compiled static assets from Nginx on the same origin as the API. FastAPI uses Python 3.12, Pydantic 2, SQLAlchemy 2, Psycopg 3 and Alembic. API and worker share an image and domain modules. PostgreSQL 16 owns state, including queue and chat. Pillow, headless OpenCV and Tesseract vie+eng run in the worker.

| Boundary | Responsibility |
| --- | --- |
| HTTP | Authentication, CSRF, request schemas, versions, streaming and error translation |
| Domain services | Invoice lifecycle, catalog, review, validated writes, audit and official read models |
| Repositories | Query construction, transactions, locks and persistence |
| Workflow | Durable job claim, stage orchestration, retry and manual fallback |
| Provider adapters | OCR and OpenAI calls, validation of adapter output |
| Asset store | Immutable originals, verified reads and disposable derivatives |

Use short transactions and lock the invoice parent before child writes. Keep network, OCR and SSE outside a checked-out DB transaction. API mutation and job enqueue share a transaction. Read models query committed rows through one shared predicate. Use bounded SQL queries and batch exports. The worker writes a bounded in-progress chat preview at a throttled cadence. The API reads preview snapshots using short transactions and emits SSE deltas from changes. Finalization saves the canonical message or failure status and clears the preview. Fair scheduling limits contention between chat and OCR jobs. Poll durable processing state with TanStack Query. See [API](API.md).

Stage original uploads with bounded streaming, hash and validate headers/limits, atomically publish via same-volume rename or exclusive content-addressed installation, then transact asset metadata, page associations and jobs. A DB failure may leave an unreferenced blob, which reconciliation reports. A missing referenced blob is an integrity incident. Originals remain immutable and outside the web root. Secure asset URLs resolve IDs through the backend and never reveal paths.

Use an owner credential bootstrap, password hashing, opaque revocable session cookies with hashed tokens in DB, expiry, SameSite, HttpOnly, Secure on HTTPS and CSRF on mutations. Rate-limit login at Nginx and enforce authentication for evidence and business endpoints. Logs contain IDs, timing and sanitized error codes. External requests pass the same privacy and budget gates from both processes.

At expected volume, plain SQL, a single bounded queue and simple polling suffice. Avoid additional brokers, vector storage, search servers, local LLMs, multiple OCR engines in production, WebSockets, event buses, and analytics materialization until measured need supports a change.

## Phase 6 retrieval path

PostgreSQL supplies committed-only purchase facts through a shared predicate used by chat tools, reports, dashboard totals and exports. Fixed query shapes bind all user-controlled values. The API renders structured results and authenticated sources. A hosted question may use one planning call on the existing serial worker, alternating with OCR when both queues have work. The worker runs the validated tool locally and persists the result for the existing chat SSE endpoint. Dashboard and export reads use repeatable-read snapshots. The dashboard draws a native SVG chart, so it adds no charting dependency. The deployment retains four services, one API process and one worker.

## Phase 7 operations

Owner settings and monthly AI accounting use PostgreSQL. The API and worker share environment defaults for non-secret configuration. The worker reloads overrides per job and checks the settings version during AI budget admission. Operational counters are available to the authenticated owner. Host-side backup and monitoring commands use the existing services and volumes. Logs at the web edge carry method, response status and duration without URL query data. The topology retains four services.
