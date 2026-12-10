-- Optional reason and free-text comment for thumbs-down feedback.
-- Run via: uv run soill-db-init. The API also applies this on startup.

ALTER TABLE soill_conversations ADD COLUMN IF NOT EXISTS feedback_reason TEXT;
ALTER TABLE soill_conversations ADD COLUMN IF NOT EXISTS feedback_comment TEXT;
