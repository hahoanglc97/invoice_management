"""Persist owner chat, invoice context, and private attachments."""

from alembic import op

revision = "0005_chat"
down_revision = "0004_review"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE chat_sessions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES users(id),
        title text NOT NULL CHECK (length(title) BETWEEN 1 AND 120),
        updated_at timestamptz NOT NULL DEFAULT now(),
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX chat_sessions_owner ON chat_sessions(user_id, updated_at DESC);
    CREATE TABLE chat_messages (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        chat_session_id uuid NOT NULL REFERENCES chat_sessions(id),
        sequence bigint NOT NULL CHECK(sequence > 0),
        role text NOT NULL CHECK(role IN ('user','assistant')),
        body text NOT NULL,
        status text NOT NULL CHECK(status IN ('pending','complete','failed')),
        metadata jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(),
        completed_at timestamptz,
        UNIQUE(chat_session_id, sequence)
    );
    CREATE TABLE message_attachments (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        chat_message_id uuid NOT NULL REFERENCES chat_messages(id),
        asset_id uuid NOT NULL REFERENCES file_assets(id),
        position integer NOT NULL CHECK(position BETWEEN 1 AND 10),
        original_filename text NOT NULL,
        UNIQUE(chat_message_id, position)
    );
    CREATE INDEX message_attachment_asset ON message_attachments(asset_id);
    CREATE TABLE message_invoices (
        chat_message_id uuid NOT NULL REFERENCES chat_messages(id),
        invoice_id uuid NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
        PRIMARY KEY(chat_message_id, invoice_id)
    );
    CREATE TABLE message_jobs (
        chat_message_id uuid NOT NULL REFERENCES chat_messages(id),
        job_id uuid NOT NULL REFERENCES processing_jobs(id),
        PRIMARY KEY(chat_message_id, job_id)
    );
    CREATE INDEX message_jobs_job ON message_jobs(job_id);
    CREATE TABLE message_evidence (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        chat_message_id uuid NOT NULL REFERENCES chat_messages(id),
        invoice_id uuid NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
        asset_id uuid NOT NULL REFERENCES file_assets(id),
        invoice_page_id uuid NOT NULL,
        invoice_item_id uuid REFERENCES invoice_items(id) ON DELETE SET NULL,
        page_number integer NOT NULL,
        bbox jsonb
    );
    CREATE INDEX message_evidence_message ON message_evidence(chat_message_id);
    CREATE INDEX message_evidence_asset ON message_evidence(asset_id);
    GRANT SELECT, INSERT, UPDATE ON chat_sessions, chat_messages TO invoice_app;
    GRANT SELECT, INSERT ON message_attachments, message_invoices, message_jobs, message_evidence TO invoice_app;
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM chat_messages) THEN
            RAISE EXCEPTION 'restore a pre-Phase 5 backup to preserve chat history';
        END IF;
    END $$;
    DROP TABLE message_evidence, message_jobs, message_invoices, message_attachments, chat_messages, chat_sessions;
    """)
