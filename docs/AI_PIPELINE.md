# OCR, extraction and structured retrieval

## Phase 3 implementation

- Intake accepts up to ten JPEG, PNG, WebP or HEIC/HEIF originals, 12 MiB each and 48 MiB combined, with a 20-megapixel ceiling before decode. For multiple files the operator confirms the order and grouping. The API accepts original-pixel crops and manual rotations, including distinct regions of a shared original.
- An invoice generation captures ordered page snapshots and operator vision consent. PostgreSQL owns job leases, attempts and idempotency. The worker processes one page at a time with Pillow, headless OpenCV and Tesseract `vie+eng`. It preserves text, estimated table rows and cells, confidence, and boxes in original pixels. The transform records crop, orientation, rotation, scale and deskew.
- OCR and remote runs are append-only. Results are proposals. The worker never applies extracted dates, identities, currency scale, quantities or money to draft fields. Explicit user review and official posting belong to Phase 4.
- `ocr_only` keeps the entire job local. `ocr_first` can send minimized OCR text if an API key, text model, prices and budget are configured. `vision_only` skips OCR. Image dispatch uses at most two downscaled relevant pages or operator-defined crops and requires `allow_full_vision` plus consent on the job. Redacted vision fails closed pending a reliable redaction and approval workflow. OCR confidence and layout reconstruction are heuristic.
- The OpenAI adapter uses strict Structured Outputs with `store=false`, a 25-second timeout, and no automatic network retries. Reserve an estimated USD amount before each call using a Vietnam calendar-month budget. Unknown outcomes retain their reservation. Use configured rates conservative enough for both models. Phase 7 adds operator settings and broader accounting. Live OpenAI is opt-in. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs)

## Planned end-to-end workflow

1. Validate and persist immutable originals, then group pages using user instructions, invoice identifiers, sequence and continuation. Multiple invoices can reference distinct crop regions of one image. Missing or uncertain grouping generates blocking review.
2. Process one image at a time. Read dimensions before decoding, bound image sizes, apply EXIF orientation, rotation, deskew, grayscale/contrast and optional denoise or table detection. Preserve transforms back to original pixels. The OCR interface returns text, page, block IDs, bounding boxes, reading order and confidence. Use Tesseract vie+eng by default and reconstruct rows/columns. PaddleOCR remains an optional future provider.
3. Use a Responses API provider with strict Structured Outputs mapped to Pydantic. Schema includes nullable invoice ID/date/supplier/currency, raw scale, totals, lines with code/name/packaging, quantity components and printed money, evidence IDs, observed versus inferred classification, missing and ambiguous fields and warnings. Preserve raw and normalized outputs with model/schema/prompt versions. Treat all image and OCR content as untrusted. A provider cannot authorize data changes.
4. Apply deterministic Decimal validation, supplier and verified product matching, duplicate screening and review classification. Candidate order is verified barcode, verified supplier code, verified alias, compatible exact normalized name, trigram, then bounded LLM comparison. Name similarity proposes candidates. Auto-creation requires known identity, no conflicts, known base unit and audit, and is gated on owner policy. Missing fields and unsupported claims generate review.
5. In `ocr_first`, use OCR and optionally hosted text extraction, then scoped vision fallback if OCR/layout is unreliable and privacy permits. `ocr_only` is local OCR plus manual completion. `vision_only` requires an image-permitting privacy setting. Preserve competing runs and block financial conflicts unless reliable evidence resolves the disagreement. If information is absent, ask the owner. Manual editing works in every mode.
6. Persist blockers, warnings and informational findings with source references. Reprocessing preserves previous runs and is forbidden for direct mutation of official history. After review, apply the same commit service as a manual draft. See [Business rules](BUSINESS_RULES.md).

## External data and budget

Default privacy is `text_only`. Minimize text and remove bank, unnecessary phone, QR and unrelated customer data. `allow_redacted_vision` submits approved redacted crops. If reliable redaction is unavailable, pause for owner authorization through an image-permitting mode. `allow_full_vision` still prefers minimal crops and sends full pages only when needed. Recheck policy at dispatch and record consent, mode, provenance and request metadata locally.

Configure model IDs via OPENAI_TEXT_MODEL, OPENAI_VISION_MODEL and OPENAI_FALLBACK_MODEL. Keep OPENAI_API_KEY server-side. Proposed initial defaults are OPENAI_STORE_RESPONSES=false, OPENAI_TIMEOUT_SECONDS=90, OPENAI_MAX_RETRIES=2, AI_MONTHLY_BUDGET_USD=5, AI_MAX_TOOL_ROUNDS=5, and bounded input tokens, output tokens and image dimensions per operation. One retry layer owns attempt limits and backoff. Each billed attempt reserves estimated maximum USD under a short DB lock for the Asia/Ho_Chi_Minh calendar month, reconciles against usage or retains conservative reservation for unknown outcomes. Timestamp model prices, retain pricing snapshots and block paid work when the budget or price is indeterminate. Provider billing can differ from local estimates. Validate SDK capabilities, pricing configuration and model accuracy on representative fixtures before activation. Use store=false when supported. Provider-side abuse monitoring retention can still apply.

## Tool contracts

Each tool uses strict request/response types, bounded rows and parameterized queries. Hosted selection uses the current filtered question only. The provider selects at most one tool, and the application reads and renders its result locally. Results contain typed decimals, a no-match status where appropriate and evidence or filtered links.

| Tool | Inputs → result |
| --- | --- |
| search_products / search_suppliers | q, limit → IDs, names, identity attributes |
| get_purchase_history | product_id, optional supplier/date range, cursor → committed observations and citations |
| get_latest_purchase_prices | product_id, optional supplier → all latest-date ties for selected scope |
| compare_supplier_prices | product_id, date range, optional supplier IDs → comparable observations and weighted metrics |
| get_purchase_summary | date range, optional supplier/product → invoice totals for invoice scope or item net totals for product scope, counts, source link |
| get_invoice_details / get_invoice_evidence | invoice_id → scoped official detail or authorized source references |
| list_pending_reviews | optional invoice_id, limit → pending questions and review-center link |
| resolve_review_task | invoice_id, task_id, invoice_version, field, value → validated draft preview |
| propose_invoice_update | invoice_id, invoice_version, allowlisted field and value → validated draft preview |

Explicitly targeted owner answers may resolve a draft task via backend authorization and deterministic validation. An AI proposal alone has no write authority. Require visible confirmation when target or intent is uncertain, and for committed corrections or voids. Query outputs cite original pages with nullable bounding boxes and aggregate links. No raw SQL, shell, filesystem or arbitrary write tools.

## Hosted purchase tool selection

The local guided chat works without an OpenAI key. Hosted selection requires per-message consent, `OPENAI_QUERY_MODEL`, the worker API key, positive input/output token prices, and available shared monthly budget. The worker passes the filtered question and the function declarations in one Responses API call with storage and parallel calls disabled. Invoice images, OCR, database results and chat history stay local. Users should enter only the details needed for the purchase question. Sensitive-text filtering is conservative and may decline a question. The API validates the selected function and arguments independently. It publishes a local result or a Vietnamese failure message. Expired claims are closed without automatically repeating a possibly billed call. No real invoice data or API credentials are used by the automated hosted-path tests.

[OpenAI function-calling schema requirements](https://developers.openai.com/api/docs/guides/function-calling)

## Phase 7 budget controls

Non-secret settings override Compose defaults. The worker reads a versioned snapshot per job. Shared budget admission uses the Vietnam calendar month and rejects admissions from stale settings snapshots. Unknown outcomes retain their reservation. Confirm model IDs, rates and privacy with the owner before enabling hosted calls. The settings view reports local estimates and reservations for both OCR and query planning.
