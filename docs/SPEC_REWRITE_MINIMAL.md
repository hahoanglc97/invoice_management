# Spec: Minimal invoice manager rewrite

Status: approved by the owner on 2026-12-10 for implementation by another agent. The old design documents (`INSTRUCTION.MD`, `TASKS.md`, `README.vi.md` and the old `docs/*.md`) are already removed and remain in git history before this change. The old code is still in the repo as prior art.

## Problem Statement

The store owner buys from many suppliers and receives fewer than ten paper invoices a day. Some are printed and some are handwritten in Vietnamese. The owner wants to photograph each invoice, keep the data, and see each month what they bought, from whom and at what price.

The existing application starts and runs, but it does not do this job. After an upload, it reads the text with local OCR and prefills nothing, not even a date or invoice number that the OCR read correctly. It then creates six blocking review questions. The owner must re-enter the whole invoice by hand. Hosted extraction only works with an OpenAI key, sends text only by default, and is wrapped in consent, budget and privacy gates. The system has four services, 29 tables, chat over SSE, a lease-based job queue, audit history and unit conversions. Under that weight the core value (photo in, purchase data out) is missing. Setting it up also failed on a fresh machine because of a missing `.env` and a port collision.

## Solution

Replace the application with one simple flow:

1. Sign in with a single password.
2. Upload one photo of one invoice, from a computer, tablet or phone camera.
3. The app sends the photo to the DeepSeek vision API. The result prefills a draft invoice: supplier, invoice number, date, printed total, and lines with product, quantity, unit price and amount.
4. The owner checks the draft beside the photo and corrects anything wrong. They map each line to a product and the invoice to a supplier, creating either one in the same screen if needed. Then they press **Ghi nhận** (commit).
5. Committed lines appear in a spreadsheet-like table that can be filtered by date range, supplier, product or quick search. The table has a total row and an `.xlsx` export of exactly the filtered rows. This is how the owner reads monthly statistics.

The app is one Docker container: a web application with SQLite and a data folder. It runs the same way on the owner's Mac for development and on the owner's Linux server for production. On the server it is reached through the owner's existing Cloudflare Tunnel.

## Glossary

Use these terms consistently in code, UI and docs. The Vietnamese labels are the UI words.

- **Invoice** (Hóa đơn): one supplier purchase document; in this version, exactly one photo. Avoid "bill", "receipt", "document".
- **Draft** (Nháp): an invoice not yet committed. Its values may change, and it never counts in the table or totals.
- **Commit** (Ghi nhận): the owner confirming a draft and moving it into the purchase book. Avoid "publish", "approve", "finalize".
- **Committed invoice** (Hóa đơn đã ghi nhận): the only kind of invoice whose lines appear in the lines table, totals and export.
- **Reopen** (Mở lại): return a committed invoice to draft so it can be corrected and committed again. Avoid "void", "cancel".
- **Delete** (Xóa): remove an invoice and its photo entirely, leaving no history.
- **Supplier** (Nhà cung cấp): the business that issued the invoice.
- **Product** (Sản phẩm): something the store buys, in exactly one unit. The same goods in a different unit or pack size are a different product.
- **Invoice line** (Dòng hàng): one product on one invoice, with quantity, unit price and amount.
- **Original** (Ảnh gốc): the exact uploaded bytes, kept unchanged.
- **Extraction** (Trích xuất): DeepSeek's reading of the original. It proposes values and only ever fills a draft.
- **Printed name** (Tên in trên hóa đơn): a line's product name exactly as the supplier printed it.
- **Product suggestion**: the remembered mapping from a supplier and printed name pair to a product.

## User Stories

### Access

1. As the owner, I want to sign in with a single password, so that only I can see and change my invoices when the app is on the internet.
2. As the owner, I want my sign-in remembered for 30 days on each device, so that I am not asked for the password every time I open the app on my phone.
3. As the owner, I want a sign-out button, so that I can end the session on a shared device.
4. As the owner, I want repeated wrong passwords to lock that client out for 15 minutes, so that someone guessing the password cannot try indefinitely.
5. As the owner, I want every page, photo and export to require sign-in, so that no invoice data is reachable by URL alone.
6. As the owner, I want to set or change the password by running one command that prints a hash for `.env`, so that the plain password is never stored.

### Upload

7. As the owner, I want an upload page with a file picker, so that I can upload invoice photos from my computer.
8. As the owner on a phone, I want a "Chụp hóa đơn" button that opens the camera directly, so that I can photograph an invoice in one step.
9. As the owner, I want JPEG, PNG and HEIC/HEIF photos accepted, so that iPhone photos work without conversion.
10. As the owner, I want a clear Vietnamese error for files that are not valid images or are too large, so that I know why an upload was rejected.
11. As the owner, I want a "Gửi ảnh cho AI" option that is on by default and can be turned off for one upload, so that I can keep a sensitive invoice off the internet.
12. As the owner, I want to land on the invoice's review screen right after uploading, so that I can watch extraction finish and start checking.
13. As the owner, I want the original photo kept byte-for-byte, so that I always have the real evidence.

### Extraction

14. As the owner, I want the photo sent to DeepSeek automatically after upload, so that I do not type invoices by hand.
15. As the owner, I want to see "Đang trích xuất…" while extraction runs and have the page update by itself when it ends, so that I don't need to keep refreshing.
16. As the owner, I want the supplier name, invoice number, date, printed total and every line (printed name, unit, quantity, unit price, amount) prefilled, so that I only need to correct mistakes.
17. As the owner, I want prices printed in thousands of đồng (for example "85" meaning 85.000 đ) converted to đồng, so that amounts are correct.
18. As the owner, I want fields the AI could not read left blank, never guessed, so that I am not misled by invented values.
19. As the owner, I want free goods read with a zero price and amount, so that received quantities stay correct.
20. As the owner, I want the supplier selected automatically when the name read exactly matches an existing supplier, so that repeat suppliers need no action.
21. As the owner, I want each line's product selected automatically when I previously mapped the same printed name from the same supplier, so that repeat purchases need no mapping.
22. As the owner, I want a clear message when extraction fails (no API key, network error, unreadable response), so that I know to retry or type the invoice in myself.
23. As the owner, I want a "Trích xuất lại" button, so that I can retry after a failure or a bad reading.
24. As the owner, I want a warning before re-extraction overwrites values I already edited, so that I don't lose my corrections by accident.
25. As the owner, I want an invoice uploaded with AI off to open as an empty draft, so that I can type it in myself.
26. As the owner, I want an extraction interrupted by an app restart marked as failed and retryable, so that no invoice stays "extracting" forever.

### Review and commit

27. As the owner on a desktop, I want the photo on the left and the form on the right, so that I can compare them side by side.
28. As the owner on a phone or portrait tablet, I want the photo above the form, collapsible and tappable to zoom, so that the screen stays usable.
29. As the owner, I want to zoom and pan the photo, so that I can read small or handwritten numbers.
30. As the owner, I want every value the AI filled, and that I have not changed, shown with a light-yellow background, so that I know what still needs checking.
31. As the owner, I want to edit the supplier, invoice number, date, printed total and a free-text note, so that the header matches the paper.
32. As the owner, I want to pick the supplier from a search-as-you-type field, so that I can find it quickly.
33. As the owner, I want a "Tạo nhà cung cấp mới" action prefilled with the name read, so that I can add a new supplier without leaving the screen.
34. As the owner, I want to add, remove and edit lines, so that the lines match the paper exactly.
35. As the owner, I want to pick each line's product from a search-as-you-type field, so that mapping is fast even with many products.
36. As the owner, I want a "Tạo sản phẩm mới" action on each line prefilled with the printed name and unit, so that I can add a product in place.
37. As the owner, I want each line's unit to come from its product, so that one product always has one unit.
38. As the owner, I want the amount filled from quantity × unit price when I leave it blank, so that I type less, while still being able to type the printed amount when it differs from the rounded result.
39. As the owner, I want to type money as "340000", "340.000" or "340,000", so that I can type the way I normally do.
40. As the owner, I want to type decimal quantities such as "2,5" or "2.5", so that weights and partial units are recorded exactly.
41. As the owner, I want a live sum of line amounts and a warning when it differs from the printed total, so that I notice reading mistakes before committing.
42. As the owner, I want a warning when another committed invoice has the same supplier and invoice number, with a link to it, so that I don't record an invoice twice by accident.
43. As the owner, I want those two warnings never to block a commit, so that I stay in control of unusual invoices.
44. As the owner, I want a "Lưu nháp" button, so that I can finish later.
45. As the owner, I want "Ghi nhận" to refuse, with Vietnamese messages next to each field, when the supplier, date, lines or any line's product is missing, or a value is invalid, so that the purchase book stays complete.
46. As the owner, I want my typed input kept on screen when saving fails validation, so that I don't retype anything.
47. As the owner, I want committing to remember each line's supplier and printed name pair with its product, so that the next invoice from that supplier maps itself.
48. As the owner, I want a product bought from several suppliers under different printed names to stay one product, so that its price history is unified.

### Invoice list and lifecycle

49. As the owner, I want a home page listing drafts that still need confirming first, then recent committed invoices, so that I see what is left to do.
50. As the owner, I want each list row to show the date, supplier, number, total and status, including the extraction status for drafts, so that I recognize invoices at a glance.
51. As the owner, I want to open a committed invoice read-only with its photo, so that I can check what was recorded.
52. As the owner, I want "Mở lại" on a committed invoice, so that I can correct it. Its lines leave the table until I commit again.
53. As the owner, I want "Xóa" with a confirmation on any invoice, so that I can remove mistakes and test uploads, including the photo.

### Lines table (monthly statistics)

54. As the owner, I want a table of every committed invoice line with the columns date, supplier, invoice number, product, quantity, unit, unit price and amount, so that I see my purchases like a spreadsheet.
55. As the owner, I want the table to open filtered to the current month, so that the default view is "this month".
56. As the owner, I want to filter by a date range with quick choices such as "Tháng này", "Tháng trước" and a month picker, so that I can view any month or period.
57. As the owner, I want to filter by one supplier, so that I see everything bought from them.
58. As the owner, I want to filter by one product, so that I see its purchase history and price changes.
59. As the owner, I want a quick search box over product name, printed name, supplier name and invoice number, so that I can find a line without choosing filters.
60. As the owner, I want a total row showing the sum of amounts and the number of invoices, plus the total quantity when one product is selected, so that I get monthly statistics directly.
61. As the owner, I want to sort by clicking a column header, so that I can find the largest amounts or the latest prices.
62. As the owner, I want the header to stay visible while scrolling, so that long tables stay readable.
63. As the owner, I want the filters kept in the URL, so that I can bookmark views such as "this month, supplier ABC".
64. As the owner, I want to export exactly the filtered rows to `.xlsx`, with money and quantities as real numbers, so that I can work with them in Excel.
65. As the owner on a phone, I want the table to scroll horizontally with the date and product columns kept in view, so that it stays usable on a small screen.
66. As the owner, I want each row to link to its invoice, so that I can check the source photo.

### Operations

67. As the owner, I want to start everything with `docker compose up --build` on both my Mac and my server, so that development and production behave the same.
68. As the owner, I want all data (database and photos) in one `./data` folder, so that a backup is copying one folder while the app is stopped.
69. As the owner, I want the container to listen only on a local port that my Cloudflare Tunnel connects to, so that the app is not exposed in any other way.
70. As the owner, I want the DeepSeek API key and model name set in `.env`, so that I can change them without changing code.
71. As the owner, I want the app to keep working for upload, manual entry, commit, table and export when DeepSeek is unreachable, so that an outage never blocks my work.
72. As the owner, I want a README in Vietnamese with setup, password, run, update and backup steps, so that I can operate the app myself.

## Implementation Decisions

### Repository and scope

- Already done: `AGENTS.md` describes the new plan, `GLOSSARY.md` holds the glossary above, ADR 0001 records "hosted vision extraction first, local extraction later", and the old design docs are removed.
- Still to do: work on a new branch. Remove the old `backend/`, `frontend/`, `infrastructure/`, `scripts/`, `compose.yaml`, `Makefile`, `.dockerignore` and `.env.example`, and replace them with the new app. Rewrite `README.md` in Vietnamese with setup, password, run, update and backup steps. Then remove the "current state" line about old code from `AGENTS.md`. Keep this spec file.
- Do not reintroduce chat, SSE, job queues or workers, audit history, AI budgets or cost tracking, unit conversions, multi-page invoices, multi-invoice batches, image cropping, automatic commit, user accounts, or Postgres.

### Runtime shape

- One container runs a Python 3.12 FastAPI application. It renders HTML on the server with Jinja templates, plain CSS and small amounts of vanilla JavaScript. There is no SPA build, no Node in the image and no CDN dependency, so all static assets are served by the app. One uvicorn process.
- SQLite in WAL mode with foreign keys enforced. The database file and photo folders live under one data directory mounted from `./data`.
- Compose has one runtime service, plus a `test` service under a compose profile. The runtime service binds `127.0.0.1:${APP_PORT:-8000}` by default, with the bind address configurable so a containerized cloudflared can reach it. The same compose file is used on the Mac (arm64) and on the server, where the image is built on the server. There is no registry and no multi-arch build.
- Dependencies are pinned in a lock file. At the time of this spec, these versions installed cleanly on Python 3.12: fastapi 0.166.0, starlette 1.10.0, uvicorn 0.56.0, jinja2 3.1.6, python-multipart 0.0.34, pillow 13.0.0, pillow-heif 1.9.0, openai 3.66.0, openpyxl 3.1.5, pydantic 2.14.4, pytest 9.2.0, httpx 0.29.0. Verify APIs against the installed versions, for example the Starlette 1.x `TemplateResponse(request, name, context)` signature.
- Configuration comes from environment variables in `.env`: `APP_PASSWORD_HASH`, `SECRET_KEY` (at least 32 characters), `COOKIE_SECURE` (`auto`, `true` or `false`; `auto` means secure when the forwarded protocol is https), `SESSION_DAYS` (default 30), `DEEPSEEK_API_KEY`, `DEEPSEEK_BASE_URL` (default `https://api.deepseek.com`), `DEEPSEEK_MODEL` (default `deepseek-flash`), `MAX_UPLOAD_MB` (default 20), `APP_PORT` and `APP_BIND`. The app refuses to start without a password hash and secret.

### Modules

Build a few deep modules behind small interfaces:

- **Auth**: password hashing and verification, session issue and validation, login rate limiting.
  - Hash passwords with stdlib scrypt, stored as `scrypt:N:r:p:salt_hex:hash_hex`. The format contains no `$`, because Docker Compose would interpolate it in `.env`.
  - The session is a stateless, HMAC-signed cookie holding an expiry and a nonce. It is `HttpOnly`, `SameSite=Lax`, and `Secure` per `COOKIE_SECURE`. Changing `SECRET_KEY` signs everyone out.
  - Allow 5 failures per client address, then lock for 15 minutes. Behind Cloudflare, the client address is the `CF-Connecting-IP` header. Trust that header only when the app is bound to loopback. With any other bind address, use the socket peer address, because the header can then be spoofed.
  - `SameSite=Lax` plus POST-only mutations is the CSRF defense.
  - A maintenance command prompts twice for the password and prints the `.env` line.
- **Values**: parsing and formatting of đồng and quantities.
  - Money is an integer number of đồng between 0 and 10¹³. Input accepts digits with `.`, `,` or space as grouping, an optional "đ"/"VND" suffix, and integral numbers.
  - Quantity is an exact `Decimal` stored as canonical text: non-negative, at most 4 decimal places, at most 10⁹. Input accepts `,` or `.` as the decimal separator and rejects both together.
  - Display uses Vietnamese grouping ("340.000") and a decimal comma ("2,5").
  - Name matching uses a key with collapsed whitespace and case folding, without accent stripping.
  - Never use floats for money.
- **Images**: validate and store the original, and produce renderings.
  - Accept by decoded format, not by the extension or client MIME type: JPEG, PNG, single-image HEIC/HEIF, with a pixel-bomb limit of about 60 MP.
  - Store the original bytes unchanged plus a display JPEG: EXIF-oriented, longest edge at most 3000 px. The display JPEG is needed because browsers other than Safari cannot render HEIC.
  - Produce an AI JPEG with a longest edge of at most 2000 px.
  - Deleting an invoice removes its image folder.
- **Extractor** (the replaceable port): `extract(jpeg_bytes) -> (normalized_result, raw_text)`. The real implementation calls DeepSeek's OpenAI-compatible Chat Completions API: the system prompt, the user content as text plus an `image_url` data URL, `response_format = json_object`, temperature 0, and a timeout of about 120 seconds with at most one retry. Do not use the OpenAI Responses API, which DeepSeek does not provide. The output is validated with Pydantic, and invalid individual fields become null rather than failing the whole result. Malformed JSON, provider errors and a missing key raise one extraction error type that carries a Vietnamese message.
- **Invoices** (domain service): create from upload, run and apply extraction, save draft, commit, reopen, delete, compute warnings, suggest products. All routes go through it.
- **Lines report**: one query for committed lines with filters and a total, shared by the HTML table and the `.xlsx` export.

### Data model

Use SQLite `STRICT` tables:

- `suppliers`: id, name, `name_key` (unique), created_at.
- `products`: id, name, unit, `name_key` (unique, derived from name and unit together, so "Mì Hảo Hảo" in "thùng" and in "gói" are two products), created_at.
- `product_aliases`: supplier_id, printed_key, product_id, with primary key (supplier_id, printed_key). It is written on commit, and a later commit overwrites the pair.
- `invoices`: id, status (`draft` or `committed`), supplier_id (nullable), number (text, default empty), invoice_date (ISO date, nullable), printed_total (integer đồng, nullable), note, image file name, image MIME type, original upload name, `send_to_ai`, `extraction_status` (`pending`, `running`, `done`, `failed` or `skipped`), `extraction_error` (Vietnamese text), `extraction_json` (the normalized result, used to highlight AI values), created_at, updated_at, committed_at. A check constraint requires that a committed invoice has a supplier and a date.
- `invoice_lines`: id, invoice_id (cascade delete), position, printed_name, printed_unit, product_id (nullable), quantity (decimal text), unit_price (integer), amount (integer), `ai_json` (that line's AI values).
- Index the tables for committed lines by date, by product and by supplier. Create the schema at startup, track `PRAGMA user_version` for future migrations, and use no migration framework.

### Extraction contract

The model must return:

```json
{
  "supplier_name": "string|null",
  "invoice_number": "string|null",
  "invoice_date": "YYYY-MM-DD|null",
  "total": "integer đồng|null",
  "lines": [{"name": "string", "unit": "string|null", "quantity": "decimal string|null",
             "unit_price": "integer đồng|null", "amount": "integer đồng|null"}]
}
```

- The prompt is in Vietnamese. It states that money must be integer đồng (multiply thousand-scale prices by 1000), that free goods have price and amount 0, that unreadable fields are null, and that the model must never guess the date or invent lines.
- Normalization strips a ` ``` ` fence if one is present, keeps at most 100 lines, and drops lines that have neither a name nor an amount.
- Extraction runs as a FastAPI background task after the upload response, in the same process. Its states are `pending`, `running`, then `done` or `failed`. With AI off the state is `skipped`.
- Results are applied only if the invoice is still a draft and still in `running`.
- Applying replaces the header fields and all lines. Supplier matching uses an exact `name_key`. Product matching uses `product_aliases` for the matched supplier. With no supplier match there is no product suggestion.
- At startup, any `pending` or `running` invoice is marked `failed` with "Bị gián đoạn… Hãy bấm Trích xuất lại".
- Re-extraction is allowed only on drafts and requires confirmation in the UI when the draft has been edited.
- Store only the normalized result. Raw text may be logged at debug level and is never shown.

### Commit rules

- **Save draft** accepts partial data. Any value that fails to parse rejects the save with per-field messages and re-renders the submitted input.
- **Commit** saves first and then requires all of the following: a supplier, a date, at least one line, a product on every line, and a quantity on every line. Lines with a blank amount get amount = quantity × unit_price, rounded half-up to whole đồng. Every line must end with an amount.
- On commit, upsert `product_aliases` for each line that has a printed name.
- Warnings are computed on render and never block:
  - The sum of line amounts differs from the printed total, when a total is present.
  - Another committed invoice has the same supplier and the same non-empty number. The warning links to it.
- **Reopen** sets the status back to draft. **Delete** removes the rows and the image folder.

### Routes (HTML-first, POST for every change)

- `GET`/`POST /login`, `POST /logout`.
- `GET /`: the invoice list (drafts first, then the latest committed).
- `GET /upload`, `POST /upload` (multipart: one file plus `send_to_ai`). It redirects to the invoice.
- `GET /invoices/{id}`: the review form for a draft, read-only for a committed invoice. `POST /invoices/{id}` with action `save` or `commit`. `POST /invoices/{id}/reopen`, `/delete`, `/extract`.
- `GET /invoices/{id}/status`: small JSON with the extraction status for polling every 2–3 seconds.
- `GET /invoices/{id}/image`: the display JPEG. `GET /invoices/{id}/original`: the original bytes as a download.
- `POST /api/suppliers` and `POST /api/products` return JSON `{id, label}` for quick create, and an existing match returns that row instead of a duplicate. `GET /api/products?q=` and `GET /api/suppliers?q=` serve the search-as-you-type fields.
- `GET /lines` with query parameters `from`, `to`, `supplier`, `product`, `q`. `GET /lines.xlsx` takes the same parameters.
- `GET /health` for the container healthcheck, and it is the only unauthenticated route besides login and static files.
- Every other route requires a valid session. Without one, HTML requests redirect to `/login` and JSON requests get a 401.

### UI

- Vietnamese text everywhere. The layout is responsive with one CSS breakpoint around 900 px.
- **Review form, desktop**: two columns, the photo on the left (sticky, zoom and pan) and the form on the right.
- **Review form, narrow screens**: one column. The photo comes first, is collapsible, and opens full screen on tap. Each line is a card with labeled fields.
- Each line row or card holds hidden fields for printed name, printed unit and AI values, so AI highlighting survives save and validation errors. A field is highlighted when its current value equals the AI value.
- The supplier and product pickers are search inputs backed by the search endpoints, with a hidden id. A "Tạo mới" button appears when the text matches nothing.
- JavaScript handles add and remove of lines, the live sum, the amount auto-fill preview, the pickers, status polling and photo zoom. Pages still render without JavaScript, and the form still submits.
- **Lines table**: a plain HTML table with a sticky header, client-side sort on header click and a total row computed on the server. On narrow screens it scrolls horizontally with the first columns kept visible.
- **Filter bar**: date from/to with "Tháng này", "Tháng trước" and month buttons, a supplier select, a product select and a quick search. The default range is the current month in Asia/Ho_Chi_Minh.
- **`.xlsx` export**: one sheet with the same columns and filters, money as integers with the `#,##0` format, quantities as numbers, and a total row. The file name includes the date range.

## Testing Decisions

- Test external behavior through the HTTP interface only, using FastAPI `TestClient` against the real application. Use a temporary data directory, a real SQLite database and synthetic images generated in the test (JPEG, PNG and HEIC through pillow-heif). Assert on responses and rendered content: status codes, redirects, visible values, warnings, table rows, totals, `.xlsx` cell values and image bytes. Do not assert on SQL rows or private functions.
- There is one substitution seam, the **Extractor**. Tests inject a fake that returns a fixed result, malformed output or an error, and tests never call DeepSeek. The real DeepSeek adapter gets its own small tests with a stubbed OpenAI client. They check the request shape (`image_url` data URL, `json_object`, the configured model) and normalization: a fenced JSON block, thousand-scale and string money, a decimal-comma quantity, an invalid date becoming null, and bad lines dropped.
- The **Values** parsing rules are pure functions and get direct table-driven tests, because their behavior is the contract.
- Cover these cases at minimum:
  - **Auth**: redirect without a session; wrong password; lockout after 5 failures; session expiry; logout.
  - **Upload**: valid JPEG, PNG and HEIC; a non-image; an oversized file; AI off leaves the invoice `skipped` with an empty draft.
  - **Extraction**: the result prefills the header and lines; exact supplier match; alias-based product suggestion only for the same supplier; failure shows a message and allows retry; restart recovery marks the invoice failed; re-extraction never touches a committed invoice.
  - **Commit**: missing supplier, date, lines or product is refused with field messages; amount auto-fill with half-up rounding; free goods with amount 0; Case A (quantity 120, printed unit price 2.833, printed amount 340.000, printed total 340.000: the commit keeps 340.000 and shows no total warning, although 120 × 2.833 = 339.960, so a printed amount always wins over the calculated one); a total mismatch warns but commits; a duplicate number from the same supplier warns and links; aliases are written and suggested on the next upload; reopen removes lines from the table; delete removes the image.
  - **Lines table**: committed-only scope (drafts excluded); filters by date range, supplier, product and quick search; correct totals; `.xlsx` contents equal the filtered rows.
- The old suite's `backend/tests/test_business.py` and `backend/tests/test_foundation.py` show the style of HTTP-level tests to follow. Delete those files with the old code.
- Run tests inside Docker from a `test` stage of the same Dockerfile with dev dependencies, for example `docker compose run --rm --build test`. The host Mac has Python 3.10, which is too old.
- A manual end-to-end check with a real DeepSeek key and a real phone photo is required before calling the work done. Record the result in the README or a short note.

## Out of Scope

- Multi-page invoices, several invoices in one photo, and cropping. One upload is one image is one invoice. Multi-page support may follow later.
- Local or offline extraction (Tesseract plus rules). It is deferred until the hosted path works well.
- Chat or a conversational interface, AI-powered queries, and SSE.
- Automatic commit.
- Unit or packaging conversion, product variants as attributes, and product merges.
- Fuzzy or AI product matching. Suggestions are exact (supplier, printed name) matches only.
- Audit history, the void concept, and versioned or stale-write protection beyond normal form posts.
- AI spending budgets and token or cost tracking.
- Header discounts, VAT, charges, returns, credit notes and negative quantities.
- Editable grid cells. To correct data, reopen the invoice.
- Charts, pivot tables, CSV export, and per-column filters.
- Separate product and supplier management pages for rename, merge and delete. Creation happens in the review form only.
- Backup or restore features in the app. A backup is copying `./data` while the app is stopped, documented in the README.
- User accounts, roles, and multi-store or multi-tenant use. Sales, stock, accounting, payables and profit.
- Reverse proxy or TLS setup. The owner's Cloudflare Tunnel handles it.

## Further Notes

- **DeepSeek model ID is unverified.** Third-party sources (Dec 2026) say image input is served by `deepseek-flash` (V4.1-Flash) and that V4-Pro has no vision. They list JPEG, PNG, GIF and WebP input up to 32 MiB per image. The official docs could not be reached. The first task is one manual call with the owner's key to confirm the model ID and that `image_url` data URLs are accepted. Keep the model configurable. The combination of `response_format = json_object` with image input is also unverified. If DeepSeek rejects it, drop the parameter and rely on prompt-only JSON. The fence-stripping normalizer already handles that case.
- **Privacy trade-off accepted by the owner.** Sending originals to DeepSeek is on by default. This reverses the old design's text-only default. This is recorded in ADR 0001, including that local extraction is a planned fallback.
- **Prior art in the old code worth reading before deletion:**
  - HEIC decoding and display rendering with pillow-heif.
  - EXIF handling and pixel limits in the old image intake and OCR preprocessing.
  - The Case A–H examples in the old `TASKS.md`, available from git history at commit `db26c50`. Cases A, E and F still apply in a simplified form: rounded unit price, free goods, and duplicate warning.
- **Reasons the old stack failed to start on the owner's Mac:** no `.env`, OrbStack not running, and port 8080 already taken by another container. Make the default port 8000, configurable, and document `.env` creation first in the README.
- **Timezone:** dates are invoice dates as printed, with no time. "Current month" defaults use Asia/Ho_Chi_Minh.
