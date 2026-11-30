"""Add durable intake, OCR, and extraction provenance."""

from alembic import op

revision = "0003_extraction"
down_revision = "0002_business_data"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE processing_jobs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        invoice_id uuid NOT NULL REFERENCES invoices(id),
        invoice_version bigint NOT NULL CHECK (invoice_version > 0),
        idempotency_key text NOT NULL UNIQUE,
        payload jsonb NOT NULL,
        status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','failed','superseded')),
        attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
        max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 5),
        available_at timestamptz NOT NULL DEFAULT now(), lease_expires_at timestamptz,
        lease_token uuid, last_error text, created_at timestamptz NOT NULL DEFAULT now(),
        completed_at timestamptz, UNIQUE(invoice_id, invoice_version), UNIQUE(id, invoice_id),
        CHECK ((status = 'running') = (lease_token IS NOT NULL AND lease_expires_at IS NOT NULL))
    );
    CREATE INDEX jobs_available ON processing_jobs(available_at, id) WHERE status='queued';
    CREATE INDEX jobs_expired ON processing_jobs(lease_expires_at) WHERE status='running';
    CREATE TABLE upload_requests (
        idempotency_key text PRIMARY KEY, request_digest text NOT NULL, response jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE TABLE ocr_runs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), job_id uuid NOT NULL REFERENCES processing_jobs(id),
        invoice_page_id uuid NOT NULL, asset_id uuid NOT NULL REFERENCES file_assets(id),
        page_number integer NOT NULL, engine text NOT NULL, engine_version text NOT NULL,
        configuration jsonb NOT NULL, raw_text text NOT NULL, structured_output jsonb NOT NULL,
        processing_time_ms integer NOT NULL CHECK (processing_time_ms >= 0),
        status text NOT NULL DEFAULT 'completed', created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE(job_id, invoice_page_id)
    );
    CREATE TABLE extraction_runs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), job_id uuid NOT NULL,
        invoice_id uuid NOT NULL REFERENCES invoices(id), invoice_version bigint NOT NULL,
        model text, extraction_method text NOT NULL CHECK (extraction_method IN ('local_ocr','ocr_text_llm','vision_llm')),
        schema_version text NOT NULL, prompt_version text NOT NULL, input_metadata jsonb NOT NULL,
        raw_response jsonb, normalized_response jsonb NOT NULL, findings jsonb NOT NULL,
        status text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        FOREIGN KEY (job_id, invoice_id) REFERENCES processing_jobs(id, invoice_id),
        UNIQUE(job_id, extraction_method)
    );
    CREATE INDEX extraction_invoice_recent ON extraction_runs(invoice_id, created_at DESC);
    CREATE TABLE ai_api_usage (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(), job_id uuid NOT NULL REFERENCES processing_jobs(id),
        model text NOT NULL, operation text NOT NULL, request_id text, input_tokens integer, output_tokens integer,
        pricing_snapshot jsonb NOT NULL, reserved_cost numeric NOT NULL CHECK (reserved_cost > 0),
        estimated_cost numeric CHECK (estimated_cost >= 0), status text NOT NULL DEFAULT 'reserved'
          CHECK (status IN ('reserved','succeeded','unknown')), created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ai_usage_month ON ai_api_usage(created_at);
    CREATE FUNCTION guard_processing_status() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF current_user = 'invoice_app' AND NEW.status <> OLD.status AND NOT (
            (OLD.status IN ('needs_review','failed') AND NEW.status = 'uploaded') OR
            (OLD.status = 'uploaded' AND NEW.status IN ('processing','failed')) OR
            (OLD.status = 'processing' AND NEW.status IN ('uploaded','needs_review','failed'))
        ) THEN
            RAISE EXCEPTION 'unsupported processing status change' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER guard_processing_status BEFORE UPDATE OF status ON invoices
        FOR EACH ROW EXECUTE FUNCTION guard_processing_status();
    GRANT UPDATE(status) ON invoices TO invoice_app;
    GRANT SELECT, INSERT, UPDATE ON processing_jobs, ai_api_usage TO invoice_app;
    GRANT SELECT, INSERT ON upload_requests, ocr_runs, extraction_runs TO invoice_app;
    """)


def downgrade():
    op.execute("""
    REVOKE UPDATE(status) ON invoices FROM invoice_app;
    DROP TRIGGER guard_processing_status ON invoices;
    DROP FUNCTION guard_processing_status();
    DROP TABLE ai_api_usage, extraction_runs, ocr_runs, upload_requests, processing_jobs;
    """)
