# PostgreSQL 16 design

Phase 1 migration `0001_foundation` creates `users`, `auth_sessions`, `pg_trgm` and `unaccent`. Phase 2 migration `0002_business_data` adds the catalog, versioned packaging and mappings, invoices, items, assets, page associations and append-only audit. The runtime role cannot publish or void invoices at this phase. The remaining tables and phase-specific financial guards below are specifications for later migrations.

Phase 3 migration `0003_extraction` adds `processing_jobs`, `upload_requests`, `ocr_runs`, `extraction_runs` and `ai_api_usage`. OCR runs keep the page ID and immutable asset reference instead of an FK to the mutable page association. Job payloads preserve original page geometry. A trigger allows the runtime role to set only processing transitions. Extraction persistence, audit and job finalization share one transaction.

Phase 4 migration `0004_review` adds `review_tasks`, `review_requests`, `item_evidence`, official timestamps and duplicate keys. The review ledger is scoped to invoice version. The committed and voided invoice-number index enforces the currently conservative supplier-wide scope. The publication service serializes final duplicate screening and writes status, evidence and idempotency in one transaction.

Phase 5 migration `0005_chat` adds owner sessions, sequenced messages, attachments, message-to-invoice and message-to-job links, and source snapshots. Message metadata holds version-bound clarification proposals. Invoice, review and job tables continue to own their states. Chat retains image references if a draft page is replaced or detached. Chat tool calls begin in Phase 6.

## Entity relationships

```mermaid
erDiagram
  USERS ||--o{ AUTH_SESSIONS : authenticates
  USERS ||--o{ CHAT_SESSIONS : owns
  PRODUCTS ||--o{ PRODUCT_UNITS : packages
  SUPPLIERS ||--o{ SUPPLIER_PRODUCTS : names
  PRODUCTS ||--o{ SUPPLIER_PRODUCTS : maps
  PRODUCT_UNITS o|--o{ SUPPLIER_PRODUCTS : specifies
  SUPPLIERS o|--o{ INVOICES : issues
  INVOICES o|--o{ INVOICES : precedes_correction
  INVOICES ||--o{ INVOICE_ITEMS : contains
  PRODUCTS o|--o{ INVOICE_ITEMS : identifies
  SUPPLIER_PRODUCTS o|--o{ INVOICE_ITEMS : maps
  INVOICES ||--o{ INVOICE_PAGES : includes
  FILE_ASSETS ||--o{ INVOICE_PAGES : supplies
  INVOICE_PAGES ||--o{ OCR_RUNS : processed_by
  INVOICES ||--o{ EXTRACTION_RUNS : interpreted_by
  INVOICE_ITEMS ||--o{ ITEM_EVIDENCE : supported_by
  INVOICE_PAGES ||--o{ ITEM_EVIDENCE : locates
  OCR_RUNS o|--o{ ITEM_EVIDENCE : references
  EXTRACTION_RUNS o|--o{ ITEM_EVIDENCE : proposes
  INVOICES ||--o{ REVIEW_TASKS : requires
  EXTRACTION_RUNS o|--o{ REVIEW_TASKS : raises
  CHAT_SESSIONS o|--o{ REVIEW_TASKS : surfaces
  CHAT_SESSIONS ||--o{ CHAT_MESSAGES : contains
  CHAT_MESSAGES ||--o{ MESSAGE_ATTACHMENTS : attaches
  FILE_ASSETS ||--o{ MESSAGE_ATTACHMENTS : references
  CHAT_MESSAGES ||--o{ MESSAGE_EVIDENCE : cites
  INVOICE_PAGES ||--o{ MESSAGE_EVIDENCE : locates
  INVOICE_ITEMS o|--o{ MESSAGE_EVIDENCE : qualifies
  CHAT_MESSAGES ||--o{ CHAT_TOOL_CALLS : executes
  INVOICES o|--o{ PROCESSING_JOBS : processes
  CHAT_MESSAGES o|--o{ PROCESSING_JOBS : responds_to
  INVOICES o|--o{ AI_API_USAGE : attributes
  CHAT_SESSIONS o|--o{ AI_API_USAGE : attributes
```

Audit events use a polymorphic entity reference and retain their snapshots independently of catalog relationships. The field dictionary below is part of the ERD specification.

## Field dictionary

Every row has a UUID PK `id` and `created_at timestamptz` unless explicitly noted. Bare fields are required, `?` means nullable, `ref` means UUID FK with restrictive deletion, and timestamps use timestamptz unless a date is specified. Text lengths and input bounds are enforced in schemas. Proposed precision is `numeric(24,6)` for normalized amount, quantity and conversion factor, `numeric(30,12)` for displayed effective price, and `numeric(20,8)` for USD costs. Validate precision and range before insertion because NUMERIC typmods can round. Reject non-finite numerics explicitly. Serialized audit and extraction decimals are strings. These bounds are technical defaults pending fixture verification.

| Table | Fields and row constraints |
| --- | --- |
| users | username text unique, password_hash text, singleton boolean unique checked true, updated_at |
| auth_sessions | user_id ref, token_digest text unique, expires_at, revoked_at? |
| products | canonical_name text, normalized_name text, brand? text, variant? text, category? text, barcode? text, net_content? numeric, content_unit? text, base_unit text, attributes jsonb, is_active boolean, updated_at. Require paired content/unit and positive content if present. |
| product_units | product_id ref, unit_name text, conversion_factor numeric > 0, barcode? text, verification_status text, verified_at?, is_active boolean. Unit with base label must use factor 1. Retire old packaging instead of changing factor. |
| suppliers | name text, normalized_name text, tax_code? text, phone? text, address? text, aliases jsonb, notes? text, is_active boolean, updated_at |
| supplier_products | supplier_id ref, product_id ref, product_unit_id? ref, supplier_product_code? text, normalized_code? text, supplier_product_name text, normalized_name text, verification_status text, verified_at?, first_seen_at, last_seen_at, retired_at?. Version verified mapping changes by retiring and inserting. |
| invoices | supplier_id? ref, invoice_number? text, identity_key? text, invoice_date? date, subtotal_amount? numeric, adjustment_amount? signed numeric, total_amount? numeric, currency text default VND, status text, fingerprint? text, version bigint > 0, notes? text, monetary_scale? numeric > 0, printed_totals jsonb, adjustment_details jsonb, supersedes_invoice_id? self ref, supersedes_invoice_version? bigint, committed_at?, voided_at?, updated_at. Subtotal and total nonnegative when known. |
| invoice_items | invoice_id ref, product_id? ref, supplier_product_id? ref, line_number integer > 0, raw_product_name? text, raw_product_code? text, raw_packaging? text, raw_quantities jsonb, printed_unit_price? numeric, printed_line_amount? numeric, conversion_snapshot jsonb, base_quantity? numeric > 0, gross_amount? numeric, discount_amount? numeric, net_amount? numeric, effective_unit_price? numeric generated from net_amount / NULLIF(base_quantity, 0), is_free_item boolean, updated_at. Known purchase amounts nonnegative, discount ≤ gross and net = gross − discount when all known. Free implies zero net at commit. |
| file_assets | storage_key text unique, original_filename text, sha256 char(64) unique lowercase hex, mime_type text, size_bytes bigint > 0, width integer > 0, height integer > 0. On dedup, per-upload displayed filename lives on attachment when applicable. |
| invoice_pages | invoice_id ref, asset_id ref, page_number integer > 0, rotation smallint checked 0/90/180/270, crop_bbox? jsonb, transform_metadata jsonb. Source region uses original-image pixels. Changed geometry invalidates affected draft proposals and evidence. |
| ocr_runs | invoice_page_id ref, engine text, engine_version text, configuration jsonb, raw_text? text, structured_output jsonb, processing_time_ms? integer ≥ 0, status text, error_message? text |
| extraction_runs | invoice_id ref, invoice_version bigint, model? text, extraction_method text, schema_version text, prompt_version? text, input_metadata jsonb, raw_response? jsonb, normalized_response? jsonb, input_tokens? integer, output_tokens? integer, estimated_cost? numeric, status text. Methods local_ocr/ocr_text_llm/vision_llm/manual. Append terminal runs with immutable payloads. |
| item_evidence | invoice_id ref, invoice_item_id ref, invoice_page_id ref, ocr_run_id? ref, extraction_run_id? ref, field_name text, bbox? jsonb, extracted_text? text. Validate coordinates against original dimensions and match OCR run to page. |
| review_tasks | invoice_id ref, extraction_run_id? ref, chat_session_id? ref, field_path text, issue_code text, severity text, question text, candidates jsonb, resolution? jsonb, status text, invoice_version bigint, resolved_at?. Severity blocker/warning/info. Status pending/resolved/dismissed/superseded. |
| chat_sessions | user_id ref, title text, updated_at |
| chat_messages | chat_session_id ref, sequence bigint > 0, role text, body text, status text, stream_preview? text, stream_revision bigint default 0, completed_at?. Unique session/sequence, roles user/assistant, status pending/complete/failed. |
| message_attachments | chat_message_id ref, asset_id ref, position integer, original_filename text. Unique message/position. |
| message_evidence | chat_message_id ref, invoice_id ref, invoice_page_id ref, invoice_item_id? ref, bbox? jsonb. Historical citation may outlive official status. |
| chat_tool_calls | chat_message_id ref, call_key text, tool_name text, arguments jsonb, result? jsonb, status text. Unique message/call_key. |
| processing_jobs | job_type text, invoice_id? ref, chat_message_id? ref, payload jsonb, idempotency_key text unique, status text, attempts integer default 0, max_attempts integer > 0, available_at, locked_at?, locked_by? text, lease_expires_at?, lease_token? uuid, last_error? text, completed_at?. Target matches job type, attempts 0..max_attempts. Lease fields present exactly when running. |
| audit_events | entity_type text, entity_id uuid, action text, actor text, before_data? jsonb, after_data? jsonb, correlation_id uuid. Append-only. |
| ai_api_usage | model text, operation text, request_id? text, attempt_key uuid unique, invoice_id? ref, chat_session_id? ref, input_tokens? integer, output_tokens? integer, estimated_cost? numeric, reserved_cost numeric, pricing_snapshot jsonb, latency_ms? integer, status text. Nonnegative counts/costs. Status reserved/succeeded/failed/unknown. |
| idempotency_requests | operation text, idempotency_key text, request_digest text, resource_id? uuid, result jsonb. Unique operation/key in the singleton owner scope. Persist replay result with business transaction and reject digest mismatch. |
| app_settings | singleton boolean unique checked true, configuration jsonb, version bigint > 0, updated_at. Validated non-secret operator settings with environment defaults. Also acts as AI budget admission lock. |

## Keys, constraints and transaction boundaries

- Unique invoice/page_number and invoice/line_number. Give child targets composite unique keys including their parent IDs where composite FKs need them. For evidence and review, use composite FKs to enforce same invoice across item, page and extraction, and same page for OCR. Ensure optional multi-column references cannot omit mandatory scope IDs.
- Supplier mapping unit must belong to its product. Enforce item mapping/product consistency with composite FK and require matching invoice supplier under commit lock. Verified mappings and units use candidate/verified/rejected status with verified_at required when verified.
- Prevent two current verified mappings for the same supplier and normalized non-null code with a partial unique index. Conflicting observations go to review. Use normalized aliases for candidate queries. Treat barcodes as verified identifiers only with provenance and compatible characteristics.
- Use a partial unique index on supplier_id/identity_key for committed invoices with a confirmed non-null key. Also index fingerprint for review. Until key scope is approved, ambiguous reuse requires review and cannot be bypassed. Use a transaction advisory lock for duplicate screening of same supplier/date buckets when reliable keys are absent. Recheck under lock before commit. The key index remains the final guard when a reliable identity exists.
- Enforce status transitions and committed/voided immutability at the DB boundary with targeted triggers and limited runtime privileges. A status change guard validates required commit fields, at least one line, no pending blockers, and verified quantities, mappings and totals as specified in [Business rules](BUSINESS_RULES.md). The application owns normalization and domain validation. Child write guards lock the parent and reject edits to committed or voided items, pages and financial evidence. Correction voids predecessor before committing successor within one transaction. Require matching predecessor version and allow only a currently committed predecessor. Disallow self/cyclic replacements through the creation service and enforce one committed successor per predecessor. All writes acquire invoice locks in stable ID order.
- Index invoices on status/date/id and supplier/date/id, items on product/invoice and invoice/line, reviews on invoice and pending status, jobs on available_at/id for queued and lease_expires_at for running, and audit on entity_type/entity_id/created_at. Add indexes on frequently joined FK columns. Store normalized search values at write time using unaccent and case normalization, and add pg_trgm GIN for product normalized_name. B-tree normalized supplier code supports exact lookup. Add other indexes after measured plans.
- Claim one available job with FOR UPDATE SKIP LOCKED, set running and a fresh lease token, increment attempts, commit immediately. Heartbeat extends only the current lease. Recover expired running jobs to queued with backoff or failed when exhausted. Finalization checks token, unexpired lease and target version inside one transaction, then writes stage outputs and job outcome together. Explicit retry uses a fresh job generation and key. External requests can repeat after a crash and may incur cost. Business writes deduplicate independently. [PostgreSQL locking syntax](https://www.postgresql.org/docs/16/sql-select.html)
- Store geometry with original image coordinates and explicit transform versions. JSONB is for source data, snapshots and flexible metadata. Numeric values used in official reports come from typed columns. Use separate migration and runtime roles. Migrate schema incrementally with its phase. Integration-test constraints against real PostgreSQL before reliance.

## Phase 6 migration

Revision `0006_queries` follows `0005_chat`. `chat_messages (1) → (0..1) chat_query_jobs` holds a durable, leased hosted planning request. `chat_messages (1) → (0..1) chat_tool_calls` records the accepted tool name, validated request and structured result per chat reply. Existing message-to-invoice and message-to-evidence links retain source references. Each `ai_api_usage` row references exactly one OCR processing job or one hosted query job. Restoring an earlier revision after recording query history requires a pre-upgrade backup.

## Phase 7 migration

Revision `0007_operations` adds the singleton `app_settings`, with optimistic versioning and non-secret JSON configuration overrides. Changes append a settings audit event in the same transaction. Settings updates and both AI reservation paths share a transaction-scoped advisory lock. A job using a previous configuration version cannot reserve another hosted call after a settings change. The existing AI usage ledger remains authoritative for monthly accounting.

Revision `0008_heic` allows the canonical `image/heic` MIME type in `file_assets`. The upgrade preserves existing rows. A downgrade requires the database to contain only the previously supported MIME types.
