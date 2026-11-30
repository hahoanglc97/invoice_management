# AI Invoice Manager

**English** · [Tiếng Việt](README.vi.md)

A purchase invoice manager for a Vietnamese store. The owner can upload invoice photos, review extracted quantities and prices against the originals, and report on committed purchases. The interface is in Vietnamese. This guide uses the labels shown in the app.

## First-time setup

1. Install Docker Engine and Docker Compose on Linux, or start OrbStack on macOS. Copy `.env.example` to `.env` and run `chmod 600 .env`. Generate separate passwords for `POSTGRES_PASSWORD` and `APP_DB_PASSWORD` by running `openssl rand -hex 32` twice. Set `PUBLIC_ORIGIN` to the exact address you will open in your browser.
2. From the project directory, build the images, migrate the database, and create the store owner. Enter and confirm the owner's login password when prompted.

   ```sh
   make build
   set -a
   . ./.env
   set +a
   make migrate
   make owner USER_NAME=chu-cua-hang
   unset POSTGRES_PASSWORD APP_DB_PASSWORD
   make start
   make health
   ```

3. Open [AI Invoice Manager](http://127.0.0.1:8080/), sign in, and choose **Trạng thái** to check service readiness. For later starts, run `make start`. Use `make logs` to view logs and `make stop` to stop services. Docker volumes retain your data.

By default, the web server listens on loopback. For remote access, use an SSH tunnel or an HTTPS reverse proxy in front of Nginx. Set `PUBLIC_ORIGIN` to the public HTTPS origin so the browser receives a secure cookie. Keep PostgreSQL and the API private, and exclude `.env` and store data from Git.

To deploy prebuilt images, set `BACKEND_IMAGE` and `WEB_IMAGE` to your registry images and run `docker compose pull`. You can then skip `make build`.

## Enter purchases

1. In **Sản phẩm**, enter the product name, variant, pack size and base unit. If a packaging factor changes, add a replacement so earlier purchases retain their original conversion.
2. In **Nhà cung cấp**, enter the supplier details and confirm which product each supplier name or item code identifies.
3. In **Hóa đơn**, create a draft and add its lines. Record printed values separately from confirmed values and attach the original image for each page. Use a decimal point for fractional values such as `2.5`. Leave unconfirmed values blank.
4. **Dòng mua hàng** shows committed purchases by default. Select **Nháp cần kiểm tra** to see draft lines.

## Read invoice images

In **Hóa đơn**, choose **Tải ảnh và trích xuất**. Select up to ten images, confirm their grouping and page order, and submit them. Open the invoice to see processing status, OCR text and extraction proposals. Compare the results with the original before entering confirmed values. **Xử lý ảnh hóa đơn** starts another run and preserves earlier results.

Vietnamese and English OCR run locally. Set `OCR_MODE=ocr_only` for local processing. OpenAI text extraction requires an API key, model, input and output token prices, and a budget in `.env`. Images stay local by default. Sending an image requires both `allow_full_vision` and consent for that processing run. Redacted-image mode currently keeps images local. Recreate the worker container after changing its environment.

## Review and commit invoices

Open **Cần kiểm tra** to find unresolved items. Use the original invoice to confirm the supplier, date, currency scale, lines and amounts. When extraction runs disagree, record the confirmed value and reason. Select **Ghi nhận nếu đây là mục bắt buộc cuối cùng** to commit after resolving the final blocker, or select **Làm mới mục kiểm tra** and then **Ghi nhận hóa đơn** when ready. Suspected duplicates and adjustments awaiting a policy decision stay in review.

To void a committed invoice, enter a reason and confirm. The app preserves its amounts and history and excludes it from official purchase reports.

## Chat about invoices

Open **Trò chuyện** and create or select a conversation. Select, drag in or photograph invoice pages, confirm the grouping, and send them. The conversation shows progress and source images. Choose **Xem mục đối chiếu**, select a question for one invoice, and answer in Vietnamese. For example, “Đơn vị là thùng, giá ghi theo nghìn đồng” specifies cartons and prices in thousands of đồng. Review the proposal and choose **Áp dụng câu trả lời**. Select the commit option when the eligible invoice should enter the purchase ledger.

To find a committed invoice from another conversation, enter “Tìm hóa đơn số” followed by its number. For purchase analysis, see [Reports and exports](#reports-and-exports).

## Tests

- **Backend:** From `backend`, create a Python 3.12 virtual environment, install `python -m pip install -r requirements-dev.lock`, and run `python -m pytest`.
- **PostgreSQL integration:** Migrate an isolated test database and create the test owner `chủ-cửa-hàng` with password `fixture-password-only`. Set `DB_HOST`, `DB_PORT`, `APP_DB_PASSWORD` and `POSTGRES_PASSWORD`, then run `RUN_POSTGRES_TESTS=1 python -m pytest` from `backend`. Use synthetic data.
- **Frontend:** With Node 22, run `npm ci`, `npm run build` and `npm test` from `frontend`.
- **Browser:** On a dedicated Compose test stack, set `TEST_ORIGIN`, `TEST_OWNER_USERNAME` and `TEST_OWNER_PASSWORD` for the test owner. From `frontend`, run `npx playwright install chromium` followed by `npm run test:e2e`. These tests exercise the login rate limit.

See the [delivery plan](TASKS.md) and [deployment guide](docs/DEPLOYMENT.md).

## Reports and exports

The dashboard shows committed spending, recent invoices, pending reviews and failed jobs. Filter by date range, supplier or product. When filtering by product, the total covers the matching purchase lines.

In **Báo cáo**, choose invoices or purchase lines and download CSV or XLSX. Each export supports up to 10,000 rows. XLSX stores monetary amounts and quantities as text to preserve precision. Choose **Xem dữ liệu nguồn** or open an invoice to inspect the source. Prices shown are historical purchase prices.

In **Trò chuyện**, **Tra cứu mua hàng theo bộ lọc** works offline. With per-question consent, the worker can send the filtered question to OpenAI to select a query tool. Only include the details needed to answer the question. Keep addresses, phone numbers and private details out of the question. Configure `OPENAI_QUERY_MODEL`, the API key and the budget in the worker environment.

## Operations and AI budget

Open **Cài đặt** to inspect available storage, queued and failed jobs, the last backup and monthly AI costs in Vietnam time. The owner can change OCR mode, image permissions, models, prices per million tokens and the USD budget. The API key stays in the worker environment. Set the budget to `0` to block new paid requests. Requests with unknown token usage retain their budget reservation. An admitted call may finish after settings change.

During an AI outage, local OCR, draft editing, filtered queries and exports remain available. If using vision-only mode, choose **Ưu tiên OCR** or **Chỉ OCR cục bộ** for local reading.

## Backup and recovery

Run maintenance commands from the project directory with Python 3.10 or later. Choose a quiet period and wait for active jobs to finish. Backup pauses the web server, API and worker, keeps PostgreSQL running, and restarts the services that were running beforehand. Run one maintenance operation at a time and avoid direct database writes during backup.

Replace the example private directory and Compose project name with your own.

```sh
mkdir -p /private/backup-directory
python3 scripts/backup.py backup /private/backup-directory/invoice-backup-2026-11-27 --project your_project
python3 scripts/backup.py verify /private/backup-directory/invoice-backup-2026-11-27
python3 scripts/backup.py prune /private/backup-directory --days 30
```

The prune command previews verified backups older than the retention period. After checking your off-host copy, add `--apply` to delete them. Keep each backup directory together in encrypted storage and store recovery keys separately. After transferring a backup, decrypt it into a private directory and run `verify` again. Backups contain private invoice data and the owner's password hash. Periodically rehearse login, report totals and original-image access on a restored stack.

For a restore drill, use a new Compose project, fresh volumes and an available port. Use `configuration.json` to configure the destination, supply new database credentials, and select application images compatible with the backup revision.

```sh
export WEB_PORT=18099 PUBLIC_ORIGIN=http://127.0.0.1:18099
python3 scripts/backup.py restore /private/backup-directory/invoice-backup-2026-11-27 --project invoice_restore_test --confirm-project invoice_restore_test
docker compose -p invoice_restore_test up -d --wait
sh scripts/healthcheck.sh "$PUBLIC_ORIGIN"
sh scripts/monitor.sh invoice_restore_test
```

Open the test URL, sign in with the owner account from the backup, inspect invoices and original images, and compare report totals. Stop the test project with `docker compose -p invoice_restore_test stop`.

For a load drill on the destination server, use a dedicated Compose project with synthetic data. Set `TEST_OWNER_USERNAME` and `TEST_OWNER_PASSWORD` in the environment, and point `PUBLIC_ORIGIN` at that project.

```sh
fixture=$(mktemp)
python3 scripts/check-production.py seed "$PUBLIC_ORIGIN" "$fixture"
sh scripts/monitor.sh your_test_project
python3 scripts/check-production.py load "$PUBLIC_ORIGIN" "$fixture"
sh scripts/monitor.sh your_test_project
```

Record available host memory, out-of-memory events, OCR duration and p95 latency. Both `seed` and `load` create synthetic records and images in the test project.
