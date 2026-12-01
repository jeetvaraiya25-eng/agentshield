-- Additive execution fields for the tool execution gateway.
-- Run this after 0002_auth_hardening.sql.
-- FastAPI does not apply this file.
-- This script does not change decision, action status, or approval status.
-- It does not delete or rewrite existing payloads.
--
-- Existing action_requests keep request_hash NULL. Those rows can still be
-- read, and the execution gateway refuses to execute them.
-- The application sets request_hash on every action created after this migration.
--
-- approvals.request_hash and approvals.expires_at are reserved for a later
-- approval-bound execution step. This script leaves both columns empty.

ALTER TABLE action_requests
    ADD COLUMN IF NOT EXISTS request_hash VARCHAR(64) NULL;

ALTER TABLE action_requests
    ADD COLUMN IF NOT EXISTS execution_status VARCHAR(32) DEFAULT 'not_started';

UPDATE action_requests
    SET execution_status = 'not_started'
    WHERE execution_status IS NULL;

ALTER TABLE action_requests
    ALTER COLUMN execution_status SET NOT NULL;

ALTER TABLE action_requests
    ADD COLUMN IF NOT EXISTS execution_claimed_at TIMESTAMP WITH TIME ZONE NULL;

ALTER TABLE action_requests
    ADD COLUMN IF NOT EXISTS executed_at TIMESTAMP WITH TIME ZONE NULL;

ALTER TABLE action_requests
    ADD COLUMN IF NOT EXISTS execution_result JSON NULL;

ALTER TABLE approvals
    ADD COLUMN IF NOT EXISTS request_hash VARCHAR(64) NULL;

ALTER TABLE approvals
    ADD COLUMN IF NOT EXISTS expires_at TIMESTAMP WITH TIME ZONE NULL;
