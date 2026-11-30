"""Persist clarification, duplicate guards, evidence, and official transitions."""

from alembic import op

revision = "0004_review"
down_revision = "0003_extraction"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    ALTER TABLE invoices ADD COLUMN committed_at timestamptz, ADD COLUMN voided_at timestamptz,
        ADD COLUMN void_reason text, ADD COLUMN identity_key text, ADD COLUMN fingerprint text;
    CREATE UNIQUE INDEX confirmed_invoice_identity ON invoices(supplier_id, identity_key)
        WHERE status IN ('committed','voided') AND identity_key IS NOT NULL;
    CREATE INDEX invoice_purchase_fingerprint ON invoices(fingerprint)
        WHERE status IN ('committed','voided') AND fingerprint IS NOT NULL;
    CREATE TABLE review_tasks (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        invoice_id uuid NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
        invoice_version bigint NOT NULL, issue_key text NOT NULL, issue_code text NOT NULL,
        field_path text NOT NULL, question text NOT NULL,
        severity text NOT NULL CHECK (severity IN ('blocker','warning')),
        candidates jsonb NOT NULL DEFAULT '[]', context jsonb NOT NULL DEFAULT '{}',
        status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','resolved','dismissed','superseded')),
        resolution jsonb, created_at timestamptz NOT NULL DEFAULT now(), resolved_at timestamptz,
        UNIQUE(invoice_id, invoice_version, issue_key)
    );
    CREATE INDEX pending_reviews ON review_tasks(invoice_id, invoice_version, id) WHERE status = 'pending';
    CREATE TABLE review_requests (
        operation text NOT NULL, idempotency_key text NOT NULL, request_digest text NOT NULL,
        response jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY(operation, idempotency_key)
    );
    CREATE TABLE item_evidence (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        invoice_id uuid NOT NULL REFERENCES invoices(id),
        invoice_item_id uuid NOT NULL REFERENCES invoice_items(id) ON DELETE CASCADE,
        extraction_run_id uuid REFERENCES extraction_runs(id),
        asset_id uuid NOT NULL REFERENCES file_assets(id),
        invoice_page_id uuid NOT NULL, field_name text NOT NULL, source_id text,
        bbox jsonb, created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX item_evidence_invoice ON item_evidence(invoice_id);
    CREATE TRIGGER guard_item_evidence BEFORE INSERT OR UPDATE OR DELETE ON item_evidence
        FOR EACH ROW EXECUTE FUNCTION guard_invoice_children();
    GRANT SELECT, INSERT, UPDATE ON review_tasks TO invoice_app;
    GRANT SELECT, INSERT ON review_requests TO invoice_app;
    GRANT SELECT, INSERT, DELETE ON item_evidence TO invoice_app;
    GRANT UPDATE(committed_at, voided_at, void_reason, identity_key, fingerprint) ON invoices TO invoice_app;

    INSERT INTO review_tasks(invoice_id, invoice_version, issue_key, issue_code, field_path, question, severity)
    SELECT id, version, 'initial_review:invoice', 'initial_review', 'invoice',
           'Mở hóa đơn và làm mới các mục cần kiểm tra.', 'blocker'
    FROM invoices WHERE status='needs_review';

    CREATE OR REPLACE FUNCTION guard_invoice_draft() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF TG_OP = 'UPDATE' AND OLD.status = 'committed' AND NEW.status = 'voided'
           AND NEW.voided_at IS NOT NULL AND length(trim(NEW.void_reason)) > 0
           AND NEW.version = OLD.version + 1
           AND (to_jsonb(NEW) - ARRAY['status','voided_at','void_reason','updated_at','version'])
               = (to_jsonb(OLD) - ARRAY['status','voided_at','void_reason','updated_at','version']) THEN
            RETURN NEW;
        END IF;
        IF OLD.status IN ('committed','voided') THEN
            RAISE EXCEPTION 'official invoice is immutable' USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END $$;

    CREATE OR REPLACE FUNCTION guard_processing_status() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF current_user <> 'invoice_app' OR NEW.status = OLD.status THEN RETURN NEW; END IF;
        IF NOT (
            (OLD.status IN ('needs_review','ready','failed') AND NEW.status = 'uploaded') OR
            (OLD.status = 'uploaded' AND NEW.status IN ('processing','failed')) OR
            (OLD.status = 'processing' AND NEW.status IN ('uploaded','needs_review','failed')) OR
            (OLD.status = 'needs_review' AND NEW.status = 'ready') OR
            (OLD.status = 'ready' AND NEW.status IN ('needs_review','committed')) OR
            (OLD.status = 'committed' AND NEW.status = 'voided')
        ) THEN
            RAISE EXCEPTION 'unsupported invoice status change' USING ERRCODE = '23514';
        END IF;
        IF NEW.status = 'committed' AND (
            NEW.committed_at IS NULL OR NEW.fingerprint IS NULL OR NEW.supplier_id IS NULL
            OR NEW.invoice_date IS NULL OR NEW.monetary_scale IS NULL
            OR NEW.total_amount IS NULL OR NEW.subtotal_amount IS NULL
            OR NEW.adjustment_amount IS DISTINCT FROM 0
            OR NEW.total_amount IS DISTINCT FROM NEW.subtotal_amount
            OR NEW.subtotal_amount IS DISTINCT FROM
                (SELECT sum(net_amount) FROM invoice_items WHERE invoice_id = NEW.id)
            OR EXISTS (SELECT 1 FROM invoice_items WHERE invoice_id = NEW.id AND
                (product_id IS NULL OR base_quantity IS NULL OR net_amount IS NULL))
            OR EXISTS (SELECT 1 FROM review_tasks WHERE invoice_id = NEW.id
                AND invoice_version = OLD.version AND status = 'pending' AND severity = 'blocker')
        ) THEN
            RAISE EXCEPTION 'invoice not validated' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END $$;
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM invoices WHERE committed_at IS NOT NULL OR status = 'ready')
           OR EXISTS (SELECT 1 FROM review_tasks WHERE resolution IS NOT NULL)
           OR EXISTS (SELECT 1 FROM item_evidence) THEN
            RAISE EXCEPTION 'restore a pre-Phase 4 backup to avoid losing review or publication history';
        END IF;
    END $$;
    DROP TABLE item_evidence, review_requests, review_tasks;
    DROP INDEX invoice_purchase_fingerprint, confirmed_invoice_identity;
    ALTER TABLE invoices DROP COLUMN committed_at, DROP COLUMN voided_at, DROP COLUMN void_reason,
        DROP COLUMN identity_key, DROP COLUMN fingerprint;
    CREATE OR REPLACE FUNCTION guard_invoice_draft() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF OLD.status IN ('committed','voided') THEN
            RAISE EXCEPTION 'official invoice is immutable' USING ERRCODE = '23514';
        END IF;
        IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
        RETURN NEW;
    END $$;
    CREATE OR REPLACE FUNCTION guard_processing_status() RETURNS trigger LANGUAGE plpgsql AS $$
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
    """)
