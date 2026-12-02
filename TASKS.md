# Delivery plan

**Current state** — Phase 0 architecture is approved. Phases 1–6 passed their acceptance checks in isolated OrbStack Linux Compose projects. Phase 7 passed the automated suites and isolated recovery rehearsal. Destination-host acceptance remains open.

| Phase | Deliverables | Acceptance gate |
| --- | --- | --- |
| 0 — Planning | AGENTS, requirements, architecture, PostgreSQL ERD, business rules, API, AI pipeline, deployment, decisions and phased plan | Cross-check spec, links, cases A–H, trade-offs and resource assumptions. Obtain explicit owner approval before Phase 1. |
| 1 — Foundation | Repo layout, lockfiles, Compose, Nginx, DB and foundation migration, auth, storage, health, basic navigation | Compose starts on Linux, clean DB migrates, session/CSRF/login throttling tested, readiness checks DB/storage and UI navigates. No public DB or image directory. |
| 2 — Business data | Draft invoice/item CRUD, catalog, versioned units, audit, grid layouts and evidence viewer | Draft edits validate in shared service, stale writes fail, product distinctions and historical factors persist, secure viewer and grids work. |
| 3 — OCR and extraction | Upload, dedup, grouping, lease queue, preprocessing, Tesseract, structured text extraction, fallback and reprocessing | Validate malformed and oversized uploads, shared crops and multipage order, mock provider, enforce privacy on all paths, restart and recover without duplication. |
| 4 — Resolution | Supplier/product matching, review center, duplicate guards, commit and approved correction policy | Cases A–H pass, review survives refresh/restart, concurrent retries preserve singular official purchase, unsupported business decisions remain gated. |
| 5 — Chat | Sessions, attachments, SSE, processing and review cards, scoped clarification and citations | Upload and resolve through chat, reconnect to persisted status, retrieve across sessions, open original image and retain manual workflow offline. |
| 6 — Structured retrieval | Typed tools, purchase history, comparison, summary, evidence and analytics | Verify weighted math, same-day ties, filters and committed-only scope against fixture totals; reject unbounded requests and unsupported writes. Complete dashboard and both export formats. |
| 7 — Production readiness | Backup/restore, security hardening, settings/budget, monitoring, end-to-end tests and Vietnamese operator guidance | Restore separately with verified checksums, pass default mocked suites and target-server resource tests, keep browsing/editing/export available during AI outage. |

## Phase 1 verification

- Passed on OrbStack Linux: clean PostgreSQL 16 migration, owner provisioning, all four Compose services healthy, and successful API liveness and readiness through Nginx. Only the web service published a host port.
- Passed: 9 Pytest tests including 3 live PostgreSQL integration tests, 2 Vitest tests, the TypeScript and Vite production build, and 1 Playwright test covering login, navigation, reload, logout, throttling and the private file boundary.
- Idle memory snapshot: web 8.23 MiB, API 51.39 MiB, worker 34.42 MiB, database 23.56 MiB. Production load testing on the 4-core, 4-GB host remains a Phase 7 gate. See the [Vietnamese runbook](README.vi.md).

## Phase 2 verification

- Passed a clean PostgreSQL 16 install and upgrade from the Phase 1 revision. All four Compose services became healthy.
- Passed 12 backend tests, including live draft CRUD, catalog revision and identity checks, mixed-unit conversion, stale write rejection, free goods, image deduplication and private access, and immutable official records.
- Passed the production frontend build, 2 Vitest tests, and 2 Playwright tests through Nginx, covering the foundation regression and a draft edit with its private original.
- Observed roughly 124 MiB combined idle memory across the four containers. Target-server load testing remains open. Grid sort applies to the current server-paginated page. Bulk intake, OCR, approvals, and official publication retain their planned phases.

## Phase 3 verification

- Passed a clean PostgreSQL 16 migration and an upgrade from the Phase 2 revision. All four Compose services became healthy. Tesseract reported Vietnamese and English language packs.
- Passed 16 backend tests with live PostgreSQL and Tesseract and mocked OpenAI. Tests cover malformed and oversized images, explicit grouping, multi-page order, shared crops, idempotency, lease fencing, reprocessing and vision privacy. A restarted worker separately recovered an abandoned lease on attempt two and persisted one OCR row.
- Passed the production frontend build, 2 Vitest tests and 3 Playwright tests through Nginx. The Phase 3 browser flow uploaded a synthetic invoice and displayed local OCR and its original.
- Observed roughly 219 MiB combined container memory immediately after the browser suite. This snapshot comes from OrbStack. Live OpenAI accuracy and target-host load testing remain open. Redacted vision stays local. Crops and rotations can be specified through the API, and the browser supports file ordering and grouping.

## Phase 4 verification

- Passed a clean PostgreSQL 16 install and an upgrade from the Phase 3 revision. All four Compose services became healthy.
- Passed 20 backend tests covering the mandatory cases with synthetic data, including competing OCR/vision results, versioned review, confirmed free goods, supplier matching, concurrent duplicate prevention, idempotent publication and audited void.
- Passed the production build, 2 Vitest tests and 4 Playwright tests through Nginx. The browser suite includes answering the final clarification and publishing the invoice into the official purchase view.
- A database and worker restart preserved six pending review tasks and recovered an expired lease without duplicating OCR. Observed about 244 MiB combined container memory after the browser suite. Target-host load testing remains open.
- Header adjustments, fractional VND settlement, duplicate overrides, replacement corrections, merges, automatic catalog creation and returns remain gated by owner decisions.

## Phase 5 verification

- Passed a clean PostgreSQL 16 migration and upgrade from the Phase 4 revision. All four Compose services became healthy.
- Passed 23 backend tests, 2 Vitest tests, the production build and 5 Playwright workflows. Covered private chat upload through OCR, real Nginx SSE, reload, scoped Vietnamese confirmation, repeat request safety, and committed invoice lookup from a new chat.
- Restarting PostgreSQL, API and worker preserved chat message IDs, statuses and bodies. The four containers used about 235 MiB combined after the browser suite. Target-host load testing remains open.
- Phase 5 added supported Vietnamese clarification patterns and exact invoice-number lookup. Phase 6 extended chat with structured purchase queries.

## Phase 6 verification

- Passed a clean PostgreSQL 16 install and an upgrade from the Phase 5 revision. All four Compose services became healthy. Nginx liveness and readiness checks passed.
- Passed 26 backend tests with real PostgreSQL and mocked OpenAI. Covered committed-only totals, weighted prices with free goods, same-day ties across pages, supplier and date filters, private source images, unsupported tool and parameter rejection, proposal-only edits, exact spreadsheet values and Phase 5 retry compatibility.
- Passed 2 Vitest tests, the TypeScript and Vite production build, and 5 Playwright workflows. The chat workflow includes a guided latest-price lookup, the filtered source report and an XLSX download through Nginx.
- The four containers used about 270 MiB combined immediately after the browser suite (API 145, PostgreSQL 38, Nginx 11, and worker 76 MiB). This is an OrbStack snapshot. Target-host load testing, backup/restore verification and live provider accuracy remain open.
- Guided queries work locally. Hosted selection requires per-question opt-in, a configured model and budget, and one serial worker slot. Exports are limited to 10,000 rows at a time.

## Phase 7 verification

- Passed clean PostgreSQL 16 migration, upgrade from `0006_queries` to `0007_operations`, and four-service health through Nginx. Passed 27 backend tests with real PostgreSQL and mocked OpenAI, 2 Vitest tests, the TypeScript and Vite production build, and 5 Chromium workflows.
- Passed the checksum and restore rehearsal in separate OrbStack Compose projects. Login, the committed 18,000 VND fixture, exact source-image bytes, and CSV exports worked after restore. The verifier rejected tampered image data and the restore command rejected existing volumes.
- OCR processed two pages, including a 20-megapixel image, with OpenAI disabled. Warm-read p95 was 6.9 ms over 90 reads. The four containers used about 232 MiB in the post-load snapshot. Worker cgroup peak was about 288 MiB. All four cgroups reported zero OOM events. A forced worker interruption recovered the job on attempt two and saved exactly two OCR rows.
- The production gate still requires sustained testing on the destination 4-core, 4-GB Linux server, including host available memory and workload-specific latency. Real provider accuracy, encrypted off-host storage configuration, and owner retention/recovery targets remain deployment decisions.

## Frontend refresh verification

- Updated the sign-in screen, navigation, dashboard, filters, chat surfaces and grid styling. The first dashboard load includes about 78 kB of gzipped JavaScript and CSS. The explorer and its grid assets are loaded on demand.
- TypeScript, Vite and the frontend unit suite passed. Browser viewport checks remain open because localhost binding and headless Chromium startup failed in this environment.

## HEIC upload verification

- Added HEIC/HEIF intake through chat, invoice bulk upload and manual attachment, with original-byte preservation, local OCR and an authenticated JPEG preview. Existing single-frame, byte and pixel limits apply. The file name is shown before upload for HEIC files.
- Passed the PostgreSQL revision upgrade, 29 Pytest tests, the production frontend build, 2 Vitest tests and 6 Chromium workflows including a synthetic HEIC upload with a generic MIME type, local OCR and a rendered preview.
- The isolated four-service stack used about 227 MiB total in a spot check during browser verification. Photos from an actual iPhone and destination-host load remain unmeasured.

## Mandatory cases

| Case | Acceptance example |
| --- | --- |
| A | Four 30-pack cartons yield 120 packs. Preserve printed 2,833 and line 340,000 VND, calculate weighted/effective price using 340,000/120 and accept the 40 VND rounding difference. |
| B | Sài Gòn and 333 with 50 T and 10 T, printed prices 267 and 278, lines 13,350 and 2,780, total 16,130. Resolve scale, T, variants, supplier and date before commit. |
| C | Verified mappings from two suppliers resolve to one product with separate purchases and evidence. |
| D | Similar names with different sizes/variants remain distinct. |
| E | Preserve positive received units and zero cost for free goods, aggregate only compatible product scope. |
| F | Different photos of the same invoice trigger identity review or uniqueness rejection. |
| G | Worker restart during a job recovers after lease expiry while preserving images and open reviews, with no duplicated writes. |
| H | OCR quantity 10 and vision quantity 18 are both preserved and unresolved conflict blocks commit. |

At each phase run applicable Pytest, Vitest and Playwright checks, fix failures, update this plan and decisions, and report implemented behavior, limitations and measurements. Use real PostgreSQL integration tests, synthetic evidence and mocked OpenAI by default. Live provider tests are opt-in. See [deployment acceptance](docs/DEPLOYMENT.md#target-host-acceptance) for the production gate.
