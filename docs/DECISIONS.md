# Decisions and architecture review

## Proposed for Phase 0 approval

| Decision | Rationale |
| --- | --- |
| Four-service modular monolith and shared backend image | One user and fewer than ten invoices per day fit one API and one serial worker. PostgreSQL already provides a durable queue and indexed search. |
| Immutable private originals, relational financial records, JSONB provenance | Supports traceability and keeps typed financial arithmetic independent of OCR formats. |
| Transactional commit with version/lease fencing and stable idempotency | Concurrent reviews, job retries and provider failures must leave at most one official purchase. |
| Committed-only read model | Reuses financial filtering in grids, chat, dashboard and exports. |
| Local OCR first, text-only privacy by default | Limits processing payload and maintains manual workflows during provider outages. |
| Off-host builds, monitored resource limits and paired backup/restore | Keeps expensive builds off a small host and makes recovery measurable. |

## Contradictions and scope gaps

| Tension | Proposed resolution |
| --- | --- |
| Inline editing and invoice CRUD versus immutable history and audit | Allow draft CRUD and offer correction drafts from committed rows. Atomic replacement requires owner approval. |
| Nonnegative amounts versus discounts on the invoice header | Keep purchase line amounts nonnegative. Model header adjustments as signed and block uncertain allocation or reconciliation. |
| Vision-only extraction versus text-only privacy | Reject the incompatible configuration. Recheck privacy before each call and use manual review when prohibited. |
| AI review tools and auto-commit versus authorization and ambiguous input | Scope user intent to task IDs and version. AI proposes, domain services validate, and only validated ready versions can auto-commit. |
| Mandatory CSV/XLSX versus Community grid scope | Generate both exports in the backend. |
| API list omits dashboard, commit, correction, settings mutation and catalog writes | Specify additional endpoints supporting requested UX and guard their phase/policy. |
| Phase 1 migrations versus domain tables introduced later | Build foundation schema first and add domain migrations with each phase. |
| Four CPU cores versus 4.25 aggregate CPU ceilings | Start the worker at 1.75 CPU, for a total ceiling of four cores. Measure contention and memory headroom on the target host. |

Separate brokers, multiple worker pools, vectors, autonomous agents, local LLMs, Enterprise grid features, distributed tracing stacks and materialized reporting are unnecessary at this scale. Prefer maintenance-window backups over live multi-system snapshots and static frontend hosting over a production Node service.

## Owner decisions

| ID | Decision | Conservative behavior pending approval |
| --- | --- | --- |
| B1 | Treatment of header discounts, charges, VAT, rounding, fractional VND and allocation in price history | Preserve raw components. Block disputed costs and adjustment-bearing invoices where accounting treatment is unresolved. |
| B2 | Which supplier document identifiers are reliable, whether series or periods reset numbers, and acceptable duplicate exceptions | Review ambiguous keys and repeat candidates. Do not release questionable records into official reports. |
| B3 | Correction/void authority, reporting treatment after replacement, and whether approved product merges roll up prior records | Keep committed rows immutable, require confirmation for standalone void and defer replacement and merge execution. |
| B4 | Minimum product attributes, barcode verification and whether new products/mappings can be automatically verified | Ask for confirmation when identity, variant or conversion is uncertain. Keep automatic catalog creation gated. |
| B5 | Whether weighted metrics should include free goods across promotions and reporting scopes | Preserve quantities and zero cost. Proposed denominator includes free units only for equivalent products in the selected scope. |
| B6 | Whether to allow image disclosure, acceptable redaction/consent and backup/data retention targets | Text-only by default. Preserve originals. No automatic original deletion. |
| B7 | Returns, negative quantities, cancelled paper documents and credit notes | Treat as unsupported pending an explicit policy. Retain evidence and review manually. |

Phase 1 can proceed after architecture approval while these business policies remain gated before affected features.

## Phase 1 implementation

- Use SQLAlchemy Core for the two foundation tables and Alembic for the schema. A DB singleton constraint enforces one owner. Use Argon2id, store only session token digests, and derive CSRF tokens from the opaque session token. Lock down schema privileges for the application role. Provision the owner with a maintenance-only CLI.
- Use one global Nginx login limit for the single owner, with a separate concurrency cap. The policy covers the UI and browsers without relying on a client-supplied IP address. Serve production traffic through HTTPS ingress, with loopback HTTP available for local or tunneled access.
- Use atomic same-volume publication and digest verification for private originals. No asset HTTP route is registered at this stage. The worker checks real dependencies and reports readiness while the job schema is deferred.

## Phase 2 implementation

Phase 2 keeps packaging factors immutable by using new records for replacements. Drafts retain prior snapshots when edited and require explicit unit selections before a normalized quantity exists. The service derives draft net amounts only from explicit line gross and discount, except confirmed free goods. Header adjustments are preserved without allocating them to items. Asset attachment is manual and private. Official commits, product merges, returns and allocation policy remain gated.

## Phase 3 implementation

- Require explicit grouping for a multi-image batch instead of inferring document boundaries. Keep crop and rotation in the generation snapshot so reprocessing and edits preserve historical provenance.
- Keep local OCR, text extraction and vision output separate. Treat source disagreements and ambiguous monetary notation as findings. The application leaves business fields unchanged pending Phase 4.
- Gate image transmission on both operator configuration and consent on the specific job. The redacted-vision mode stays local until a reliable redaction and authorization path exists. Budget and provider configuration are worker environment settings.

## Phase 4 implementation

- Suggest product matches in verified barcode, supplier code, supplier alias, exact name and trigram order. The owner confirms the variant and may explicitly create a catalog entry. OCR suggestions can prefill a draft form and do not write financial fields.
- Require owner confirmation for disagreements and optional automatic publication after the final answer. Commit rechecks catalog relationships, typed money, quantities, open blockers and duplicates under lock. The first release does not allocate header adjustments and retains duplicates for review.
- Support standalone void with reason and an immutable official snapshot. B1, B2, B3, B4 and B7 still gate adjustment policies, duplicate overrides, replacement corrections and merges, automatic catalog creation, and returns where applicable.

## Phase 5 implementation

- Keep chat local. Parse explicitly scoped Vietnamese answers for an absolute date, money scale, a uniquely verified packaging unit, exact supplier match or source confirmation. Preview every recognized answer before writing and fall back to the review form when scope or meaning is unclear.
- Reuse the typed review and publication service for chat. Confirming several selected tasks is one transaction and can publish only with explicit authorization and zero blockers. Chat captures original evidence links while invoice tables continue to own purchase state.
- Use the existing OCR queue for attachments. Stream status changes and replayable stored replies over SSE with eight concurrent stream slots and bounded reconnect intervals. Phase 5 needs only the existing web, API, worker and DB services.

## Financial integrity risks and checks

| Risk | Control and verification |
| --- | --- |
| Thousands scale, separator ambiguity or rounded unit price changes amount | Preserve raw values and use Decimal; Cases A and B. |
| Packaging overwrite or name-only product merge distorts units and price history | Snapshot factors, preserve identity links and require compatible units; Cases C–E. |
| Multiple photos, replay or competing commits duplicate a transaction | Separate file dedup from invoice identity, lock and persist idempotent result; Cases F–G and concurrent commit test. |
| Worker lease expires during paid request and stale output overwrites a user edit | Fence finalization with lease and version; verify forced expiry. Track potentially repeated paid attempts. |
| OCR/vision conflict or fabricated geometry yields false evidence | Persist competing runs, require evidence and allow null bbox; Case H. |
| Report joins inflate invoice totals or omit void filtering | Shared committed scope, distinct invoice aggregation and independent regression totals. |
| Header cost and line totals disagree | Reconcile typed totals, block unresolved cost, never balance by mutation or hidden allocation. |
| Backup pairs DB with wrong image set | Quiesce writes, check manifest and restore mismatched test fixture. |

## Phase 6

- Use one allowlisted tool selection per hosted question. Share the OCR worker and its budget accounting. Keep reports and guided chat available without provider access.
- Compute weighted historical prices from committed net amounts and received base quantities, including positive free quantities. Compare one canonical product at a time. Use invoice dates for latest observations and retain same-day ties.
- Sum committed invoice totals for whole-purchase reporting. Sum committed line amounts when a product is selected. Provide filtered links for aggregate results and private source references where individual observations have evidence. Persist the original answer in chat as a point-in-time record.
- Cap exports at 10,000 rows with one export at a time. Stream pages from a stable snapshot and keep exact decimal text in XLSX. The dashboard chart uses the latest 90 transaction dates.

## Phase 7

- Use maintenance-window logical backups. Verify database metadata and every stored original, and rehearse recovery on new Compose volumes. Keep retention configurable and require explicit application of deletions. Existing deployment volumes are outside the restore command's scope.
- Keep provider secrets in the worker environment. Persist versioned owner overrides for non-secret settings and audit changes. Serialize changes with paid-call admission. An already-admitted call can finish using its recorded pricing snapshot.
- Use the owner settings screen and Compose/cgroup tools for operational visibility. Keep the existing CPU and memory limits. Treat an OrbStack rehearsal and sustained measurements on the destination Linux host as separate checks.

## Frontend refresh

- Use a light theme, system fonts, and a collapsible navigation menu for narrow screens. The dashboard groups recorded purchases separately from the store-wide review queue and links to chat for invoice intake.
- Split the spreadsheet explorer, chat, and operations into route-loaded modules. The dashboard and report filters share lightweight components with the explorer. The static deployment uses the existing dependency lock.

## HEIC invoice photos

- Keep uploaded HEIC/HEIF bytes and hashes as evidence. Store the canonical `image/heic` MIME type after verifying the decoded format. Apply the existing single-frame, byte and pixel limits.
- Use the pinned Pillow HEIF plugin in the API and serial worker. Serve an authenticated JPEG rendering on request at the decoded source dimensions, so saved evidence boxes still align. Use the original endpoint for the source file.
