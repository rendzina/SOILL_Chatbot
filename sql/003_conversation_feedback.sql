-- Optional helpful / not helpful rating on each answer (1 = helpful, -1 = not helpful).
-- Run via: uv run soill-db-init. The API also applies this on startup.

ALTER TABLE soill_conversations ADD COLUMN IF NOT EXISTS feedback SMALLINT;
ALTER TABLE soill_conversations ADD COLUMN IF NOT EXISTS feedback_at TIMESTAMPTZ;
