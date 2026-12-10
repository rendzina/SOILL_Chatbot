-- Flag answers where the knowledge base had no supporting context.
-- Run via: uv run soill-db-init. The API also applies this on startup.

ALTER TABLE soill_conversations ADD COLUMN IF NOT EXISTS no_answer BOOLEAN NOT NULL DEFAULT FALSE;
