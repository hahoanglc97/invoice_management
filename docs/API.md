# REST and streaming API specification

All routes below are prefixed with `/api`. Generate OpenAPI from strict Pydantic request/response schemas during implementation. JSON uses snake_case, UUID strings, ISO dates and UTC RFC 3339 instants. Amounts and quantities use decimal strings. Unknown scalars are null. Currency is VND. Required write bodies reject unknown keys.

Phase 1 exposes auth, health and readiness routes and publishes their schema at `/api/openapi.json`. Login throttling is enforced by Nginx at five requests per minute with a burst of four and at most two simultaneous requests. Readiness returns `{"status":"ready"}` when the migrated database, owner and private storage are available.

Phase 2 implements catalog and manual draft mutations, paginated lists, and private evidence. Use the numeric version as a quoted ETag on invoice, item, page, unit and mapping mutations. Item, unit and mapping writes return their parent ETag. Lists use a UUID continuation token in `cursor` and a stable UUID order. Grid sorting and column visibility apply to the loaded page. The cross-invoice items endpoint defaults to the official committed scope.

For a manual draft, `PUT /invoices/{id}/pages/{number}/content` accepts one raw JPEG, PNG, WebP or HEIC/HEIF body with the matching Content-Type. Page numbers are 1–100. `DELETE /invoices/{id}/pages/{number}` detaches that page and preserves the original. `GET /assets/{id}/content` requires an authenticated session and a current invoice page association. `DELETE /invoices/{id}` removes a draft that has no processing or completed review history and records the deletion.

Phase 3 registers bulk upload, jobs, OCR results and invoice extraction history. All reads require authentication and all writes use CSRF. Processing output stays separate from purchase data.

| Route | Phase 3 contract |
| --- | --- |
| POST /assets/upload | Multipart repeated `files` plus JSON `groups?` with file indexes and optional source crops. Optional `chat_session_id` query and multipart `text` attach them to a new chat message. Returns 202 with asset IDs, drafts, jobs and the optional chat response. Groups explicitly order pages. Ambiguous grouping returns 409 before creating a draft. |
| POST /invoices/{id}/retry | `If-Match` and `Idempotency-Key` with JSON `{"vision_consent":false}`. Reprocesses a draft or failed invoice generation and returns the new job. |
| GET /jobs | Filter by invoice ID and paginate. Returns only sanitized job state and timing. |
| GET /jobs/{id}/ocr | Returns ordered local OCR runs and original-frame evidence. |
| GET /invoices/{id}/extraction | Returns paginated immutable extraction results, findings and source references. |

Group ambiguity returns 409 before queuing. Drafts with processing history are retained for provenance. Their current pages can still be replaced or detached after processing. Older runs retain page and asset snapshots.

Phase 4 adds authenticated candidate search and review. `GET /resolution/suppliers?name=...` returns exact normalized names and aliases. `GET /resolution/products` accepts `supplier_id`, `name`, `code` and `barcode`, ordered by verified packaging barcode, verified supplier code, supplier alias, exact name and trigram similarity. Candidate rows include variant and unit information.

`GET /reviews` filters by invoice, status and severity. `POST /invoices/{id}/review` recomputes tasks and may mark the current version ready. `POST /reviews/{id}/resolve` accepts the targeted `value`, an owner `reason` for source confirmation or warning dismissal, and optional `commit_when_ready`. A product, supplier or missing-line task can accept `create_product`, `create_supplier` or `create_item` of the corresponding existing input type. Source confirmation optionally includes `evidence` entries with `item_id`, `run_id`, `source_id` and `field_name`. The latter accepts `product`, `quantity`, `unit_price` or `amount`. `GET /invoices/{id}/evidence` returns the linked evidence after publication.

Publication returns the committed invoice or a 409 with current blockers. Void requires explicit confirmation and a reason. The server records replays transactionally with resolution, publication or void. Drafts with completed review history are retained.

Phase 5 adds the chat routes below. Session listings use `offset` and message history uses a `before` sequence cursor. To attach newly uploaded images, use `POST /assets/upload?chat_session_id={id}` with optional multipart `text`. That request creates the conversation entry, attachments, invoices, and queue jobs in one database transaction. The response additionally includes `chat` with message IDs and the stream URL.

Chat messages with `review_task_ids` require an explicit invoice ID and version. A recognized answer produces a stored proposal. Confirm it with `POST /chat/sessions/{id}/messages/{message_id}/confirm`, an idempotency key and JSON `{"commit_when_ready":false}`. Selected answers apply atomically through the same review service. To look up a committed invoice from any session, send `Tìm hóa đơn số <số hóa đơn>`. Cards show the invoice total and up to five lines. Ambiguous matches require explicit selection.

## Protocol

- Authenticated owner session cookie on business routes. Login establishes the session and returns the CSRF token, also retrievable via `GET /auth/me`. Require `X-CSRF-Token` on authenticated mutations and same-origin enforcement including login. Do not cache private responses.
- Mutable invoice operations require `If-Match: "N"` for the current invoice version, including item and review writes. Return updated invoice version and ETag. Settings use their own version and ETag. Catalog edits use an opaque ETag tied to the catalog snapshot.
- Require `Idempotency-Key` on upload, chat submission, retry, review resolution, commit, correction creation and void. Check replay before stale-version failure for an identical request. Scope keys to operation and owner, fingerprint target/body/precondition, and return the prior status/body for exact replay. Conflicting reuse returns 409.
- List envelope `{items, next_cursor}`. Default limit 50, max 100. Cursors are opaque and bound to filters and allowlisted sort, with id tiebreaker. Filters use inclusive `date_from/date_to`, exact UUIDs and enum statuses, and bounded search `q`. Invalid filters return 422.
- Error envelope `{error:{code,message,field_errors:[{path,code,message}],request_id}}`. Human messages are Vietnamese. Use 400 for malformed requests, 401 for unauthenticated, 403 for CSRF or privacy denial, 404 for inaccessible resource, 409 for invalid state, duplicates or key conflict, 412 for stale version, 413 for upload limits, 415 for unsupported type, 422 for semantic validation, 428 for missing precondition, 429 for throttling or capacity and 503 for unavailable dependencies. Return Retry-After for recoverable capacity throttling.

## Auth, upload, and chat

| Method and route | Request and success response |
| --- | --- |
| POST /auth/login | `{username,password}` → 200 owner identity, expiry and CSRF token, plus session cookie |
| POST /auth/logout | Empty → 204 and expire/revoke cookie |
| GET /auth/me | → 200 owner identity, expiry and CSRF token |
| POST /assets/upload | Multipart repeated `files` plus JSON `groups?` with file indexes and optional source crops. Optional `chat_session_id` query and multipart `text` attach them to a new chat message. Returns 202 with asset IDs, drafts, jobs and the optional chat response. Groups explicitly order pages. Ambiguous grouping returns 409 before creating a draft. |
| GET /assets/{id}/content | → 200 authenticated image stream, correct MIME, nosniff and private caching policy. Add `?preview=true` for a JPEG rendering of HEIC originals at the decoded source dimensions. |
| POST /chat/sessions | `{title?}` → 201 session |
| GET /chat/sessions | → 200 session list |
| GET /chat/sessions/{id}/messages | → 200 message list, sequence order, attachments and citations |
| POST /chat/sessions/{id}/messages | `{text,asset_ids?,invoice_id?,review_task_ids?,invoice_version?}` → 202 user and assistant message IDs plus stream URL. Existing asset references must belong to the selected invoice. Clarification targets require invoice and version. |
| GET /chat/sessions/{id}/stream | SSE with `message_id` query → 200 events for authorized assistant message |

Phase 5 SSE delivers `progress` snapshots while OCR is pending, `reset` before replayable `delta` text and `final` with the canonical stored message and citations. `failed` reports a stored job failure or transport error. Streams use comment heartbeats, disable proxy buffering and close after a bounded window so the browser can reconnect. Reconnect reads the same stored message and never enqueues work.

## Invoices, reviews, catalog, and operations

| Method and route | Request and success response |
| --- | --- |
| GET /invoices | Filter by date, supplier, status and q → 200 invoice summary page |
| POST /invoices | `{supplier_id?,invoice_number?,invoice_date?,notes?}` → 201 manual draft in needs_review |
| GET /invoices/{id} | → 200 header, version, ordered page metadata, review summary and linked corrections. Fetch paginated lines separately. |
| PATCH /invoices/{id} | Allowlisted draft header fields including interpreted amounts and source metadata → 200 revalidated invoice |
| POST /invoices/{id}/pages | `{pages:[{asset_id,page_number,rotation,crop_bbox?}]}` → 200 revalidated draft after replacing ordered grouping |
| POST /invoices/{id}/retry | Empty → 202 invoice version and job ID |
| POST /invoices/{id}/commit | Empty → 200 committed invoice after unified validation. Same domain command used by auto-commit. |
| POST /invoices/{id}/corrections | `{reason}` → 201 linked replacement draft with original version captured. Gated on approved correction policy. |
| POST /invoices/{id}/void | `{reason,confirm:true}` → 200 voided invoice |
| GET /invoice-items | Filter by invoice, date, supplier, product and status. Default committed → 200 item page with raw/normalized fields and citations |
| POST /invoices/{id}/items | Draft item input → 201 item and invoice version |
| PATCH /invoice-items/{id} | Draft item input subset → 200 revalidated item and invoice version. Committed edits require correction flow. |
| DELETE /invoice-items/{id} | Draft item removal → 200 invoice and version. Preserve any historical extraction independently. |
| GET /products; GET /products/{id} | Query q/active or detail → 200 catalog or detail with aliases, units and merge status |
| POST /products; PATCH /products/{id} | Canonical identity, attributes and active flag → 201/200 product. Packaging changes have a separate command. |
| POST /products/{id}/units | Unit label, conversion factor, optional barcode and prior unit to retire → 201 unit |
| POST /products/{id}/merge-preview; POST /products/{id}/merge | Target product ID → 200 impact preview with version-bound token; submit token, reason and confirmation → 200 audited merge when policy enabled |
| GET /products/{id}/history | Date/supplier/cursor → 200 committed history or latest ties with evidence |
| GET /suppliers; GET /suppliers/{id} | Query q/active or detail → 200 catalog or supplier detail with links to history/products |
| POST /suppliers; PATCH /suppliers/{id} | Supplier identity, optional tax code/phone/address/aliases/notes and active flag → 201/200 supplier |
| POST /suppliers/{id}/mappings | Product/unit, supplier name/code and optional mapping to retire → 201 mapping after conflict checks |
| GET /reviews | Filter status, severity, invoice → 200 review task page, pending by default |
| POST /reviews/{id}/resolve | `{action,value?,reason?}` with action resolve/dismiss → 200 task status, invoice version and remaining blockers, or 202 for queued auto-commit |
| GET /jobs | Filter status/type/invoice → 200 job page with sanitized errors and retry eligibility |
| GET /dashboard | Date/supplier/product filters → 200 purchase total, committed count, distinct suppliers/products, pending reviews, failed jobs and recent invoice references |
| GET /exports/purchases | `view=invoices|items&format=csv|xlsx` and official report filters → 200 streamed or bounded temporary export. Use consistent DB snapshot, neutralize spreadsheet formula input and preserve precision, using text cells for decimals exceeding Excel precision. |
| GET /settings; PATCH /settings | Read or patch allowlisted extraction mode, models, budget and privacy → 200 sanitized settings with storage, backup and processing summaries on GET. No API key. |
| GET /health; GET /ready | Minimal 200 liveness. Readiness 200 or 503 based on schema, DB and private storage. OpenAI outage does not disable manual operations. |

Invoice summary includes `id,supplier_id,invoice_number,invoice_date,total_amount,status,version,item_count,pending_review_count,created_at`. Detail adds raw header and reconciliation fields, page asset IDs, geometry, correction refs and review links. Evidence records carry `invoice_id,invoice_page_id,asset_id,invoice_item_id?,bbox?,content_url`; bbox is in original pixels. Draft item input covers raw label/code/packaging, typed quantities by unit, printed price/line amount, confirmed mapping, line adjustments and evidence references. Computed amounts, lifecycle state, identity keys and evidence associations are validated server-side. Catalog deactivation uses PATCH, preserving historical links. Business operations and exports share filters and authorization with the read tools.

## Phase 6 structured queries and reports

- `POST /chat/sessions/{id}/messages` accepts either `query: {name, arguments}` for a local query, or `hosted_query: true` with a question of at most 1,000 characters and explicit per-message consent. These options cannot be combined with invoice review scope or attachments. The route uses the existing CSRF, idempotency and SSE protocol. Result metadata contains `title, columns, rows, link, next_cursor, truncated`; message evidence and invoice references are returned alongside it. Tables return exact decimal strings.
- The function allowlist includes `search_products`, `search_suppliers`, `get_purchase_history`, `get_latest_purchase_prices`, `compare_supplier_prices`, `get_purchase_summary`, `get_invoice_details`, `get_invoice_evidence`, `list_pending_reviews`, `resolve_review_task`, and `propose_invoice_update`. The last two validate a preview for a specific draft version. The established review endpoints handle any user-confirmed write.
- `GET /reports/purchases` accepts inclusive ISO `date_from` and `date_to`, `supplier_id`, `product_id`, `view=invoices|items`, `limit` (1–100) and `cursor`. An optional comma-separated `supplier_ids` list (up to 20) is mutually exclusive with `supplier_id`. `latest=true` requires the item view and an explicit product. Rows tied on the latest purchase date remain eligible on subsequent pages.
- `GET /products/{id}/history` accepts the date, supplier, limit, cursor and latest filters. It returns the structured purchase-history table and available private source citations. `GET /dashboard` accepts the date, supplier and product filters, and returns daily totals for up to 90 transaction dates, the 10 most recent matching committed invoices, and store-wide review and failed-job counts.
- `GET /exports/purchases` takes the report filters and `format=csv|xlsx`. It streams up to 10,000 rows from one PostgreSQL snapshot and allows one concurrent export per API process. CSV uses UTF-8 with a BOM. XLSX keeps money and quantities as text for precision. Both formats neutralize formula-like source values.

## Phase 7 operations

`GET /settings` requires the owner session and returns versioned configuration, current Vietnam-calendar-month settled and reserved estimated USD, request count, queue counts and oldest ages, storage capacity and last verified local backup time. `PATCH /settings` requires origin, CSRF and the current quoted settings ETag. It accepts an allowlisted subset of `mode`, `privacy`, `text_model`, `vision_model`, `query_model`, `input_price`, `output_price`, and `monthly_budget`. Amounts use decimal strings. The budget may be zero. Price fields may be null. The route rejects stale versions and invalid mode/privacy pairs. Provider keys remain in worker environment.
