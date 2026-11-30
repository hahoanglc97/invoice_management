# Linux deployment and capacity review

## Starting budget

| Service | RAM limit MiB | CPU ceiling | Workload control |
| --- | ---: | ---: | --- |
| web | 128 | 0.25 | Static frontend, bounded upload and SSE connections |
| api | 512 | 1.00 | One Uvicorn worker, streamed files, bounded concurrent requests and one export |
| worker | 1280 | 1.75 | One process. One OCR page at a time once OCR is enabled |
| db | 640 | 1.00 | Small connection pools and bounded queries |
| Total | 2560 | 4.00 | Leaves memory for the host and caps aggregate container CPU at four cores |

2560 MiB leaves 1536 MiB on a 4 GiB host, or roughly 1255 MiB on a decimal 4 GB host, before OS, Docker, page cache and scheduled operations. This is a sizing estimate. The worker starts at 1.75 CPU to keep the total within four cores. Prefer prebuilt images and isolate backup from active OCR. Local SSD capacity and recovery targets need owner confirmation. Verify effective cgroup limits on the destination. [Docker Compose service reference](https://docs.docker.com/reference/compose-file/services/)

Start PostgreSQL at shared_buffers=128MB, effective_cache_size=512MB, work_mem=4MB, maintenance_work_mem=64MB, max_connections=20. Effective cache size is a planner estimate. Work memory can be consumed per operation and by multiple workers. Begin with API pool size 3 plus overflow 1, worker pool 2 with no overflow, and reserve capacity for migration and backup. Check autovacuum and query parallelism in stress tests. [PostgreSQL resource settings](https://www.postgresql.org/docs/16/runtime-config-resource.html)

Set OMP_THREAD_LIMIT=2, OMP_NUM_THREADS=2, OPENBLAS_NUM_THREADS=1 and MKL_NUM_THREADS=1. Bound OpenCV threads and OCR subprocess lifetime. Starting limits for fixture testing are 10 images per request, 12 MiB per image, 20 megapixels before decode, a 3200-pixel longest edge for OCR and 50 queued jobs. Decode only one image at a time even during upload validation. A 20-megapixel RGBA buffer alone is about 76 MiB before copies. Align Nginx, application and multipart limits. Use disk-backed spooling, derivative cleanup, bounded export batches and bounded Docker logs. Keep Playwright, Node builds and test runners off production. Illustratively, ten daily invoices with two 3 MiB pages each generate about 21 GiB/year of originals before deduplication, derivatives and backups.

## Runtime and recovery

Phase 1 uses slim multi-stage builds, locked application dependencies and Nginx static hosting. The web port binds to loopback by default. For remote browser access, use HTTPS ingress in front of the loopback listener and configure the exact HTTPS `PUBLIC_ORIGIN`. Only web has a published port. The DB and private file volumes are separate, and API and worker run as UID 10001. Images use the same backend build for API and worker. Phase 3 adds headless OpenCV and the Vietnamese and English Tesseract packs.

See the [Vietnamese runbook](../README.vi.md) for first boot, migration, interactive owner setup and health checks. `invoice_owner` is the dedicated database instance's bootstrap and maintenance role. Its credential is passed to one-off maintenance commands. The running API and worker use restricted `invoice_app`. First-boot DB environment values initialize a new volume. Changing .env does not rotate roles on existing volumes.

API readiness requires the expected Alembic revision, a provisioned owner and writable private directories. Liveness checks the HTTP process independently. The worker polls for work every two seconds when idle, renews a 40-second lease every ten seconds during processing, and updates its health heartbeat. Queue capacity is 50 active jobs. Optional provider failures leave proposals available for manual work.

Backup under a maintenance window. Stop or quiesce writers and drain active jobs. Use pg_dump and copy immutable referenced originals from the corresponding state. Include checksummed manifest, version metadata and non-secret required configuration. Validate exits, dump readability and content hashes before publishing a backup. Encrypt off-server copies, configure retention, and monitor disk space. Restore requires confirmation before overwrite, verifies the manifest and restores DB and assets together. Test on separate volumes and compare referenced hashes, row counts, key totals, auth recovery and evidence viewing before accepting release.

Phase 6 runs hosted query planning on the serial worker. It accepts up to 10 active hosted query requests independently of the OCR queue, observes the existing 25-second provider timeout, and uses the shared AI budget. Enable it with the worker's `OPENAI_QUERY_MODEL`, API key and price settings. Keep the model unset to operate locally. Report exports hold one admission slot, read up to 10,000 rows in 500-row batches, and spill larger responses to temporary storage.

## Target-host acceptance

Measure cgroup resident/peak memory, OOM events, CPU throttling, disk growth, OCR latency, queue age and interactive latency with ordinary and maximum images, sequential multi-page processing, SSE, an export and a separate backup test. Restart the worker mid-job. Initial proposed gates are zero OOM/restarts attributable to load, at least 512 MiB host MemAvailable during the bounded load test, and p95 under 500 ms for warm paginated non-AI reads during OCR. Record actual workload and peaks. Tune limits and repeat before declaring production readiness.

## Phase 7 operation

Use `scripts/backup.py` for paired logical backups, verification, restore, and preview-first retention. The backup stops active Compose writers, checks the PostgreSQL dump catalog, streams database-listed originals, verifies each original against its database hash and size, hashes every bundle file and publishes the verified directory. Retention operates on verified `invoice-backup-*` directories. Keep checksums together with the encrypted off-host bundle. Local checksum manifests detect damage. The off-host encryption or storage system provides authenticity and key management.

Restore requires an explicitly confirmed new Compose project and empty volumes. It validates the archive before starting that project and compares the recovered row counts, committed total, and asset inventory. It invalidates restored sessions. Keep deployment secrets separately and restore compatible application images before changing revision. See the Vietnamese runbook for rehearsal and off-server storage.

Use `scripts/monitor.sh PROJECT` to inspect Docker usage, cgroup CPU/memory counters, storage free space, and Linux host memory when available. Use `scripts/check-production.py` with a disposable owner and project for the synthetic restore and load drill. It commits a known VND fixture, checks source bytes and CSV, and exercises a 20-megapixel and ordinary page while sampling authenticated reads. Compare cgroup counters before and after and record host `MemAvailable` separately on the destination.
