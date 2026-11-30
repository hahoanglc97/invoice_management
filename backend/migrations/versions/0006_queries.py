"""Persist read-tool calls and hosted query requests."""
from alembic import op

revision = "0006_queries"
down_revision = "0005_chat"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE chat_query_jobs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        message_id uuid NOT NULL UNIQUE REFERENCES chat_messages(id),
        prompt text NOT NULL CHECK(length(prompt) BETWEEN 1 AND 1000),
        status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','done')),
        lease_token uuid, lease_expires_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX chat_query_active ON chat_query_jobs(created_at) WHERE status<>'done';
    CREATE TABLE chat_tool_calls (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        chat_message_id uuid NOT NULL REFERENCES chat_messages(id),
        call_key text NOT NULL, tool_name text NOT NULL, arguments jsonb NOT NULL, result jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(chat_message_id,call_key)
    );
    ALTER TABLE ai_api_usage ALTER COLUMN job_id DROP NOT NULL;
    ALTER TABLE ai_api_usage ADD COLUMN chat_job_id uuid REFERENCES chat_query_jobs(id);
    ALTER TABLE ai_api_usage ADD CHECK ((job_id IS NULL) <> (chat_job_id IS NULL));
    GRANT SELECT,INSERT,UPDATE ON chat_query_jobs TO invoice_app;
    GRANT SELECT,INSERT ON chat_tool_calls TO invoice_app;
    """)


def downgrade():
    op.execute("""
    DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM chat_tool_calls) OR EXISTS (SELECT 1 FROM chat_query_jobs) THEN
            RAISE EXCEPTION 'restore a pre-Phase 6 backup to preserve query history';
        END IF;
    END $$;
    ALTER TABLE ai_api_usage DROP COLUMN chat_job_id;
    ALTER TABLE ai_api_usage ALTER COLUMN job_id SET NOT NULL;
    DROP TABLE chat_tool_calls,chat_query_jobs;
    """)
