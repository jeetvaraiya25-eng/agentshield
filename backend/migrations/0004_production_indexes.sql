-- Indexes for the list, ownership, and audit queries the API already runs.
-- Run this after 0003_tool_execution.sql. It does not drop tables, columns,
-- or existing indexes, and it does not rewrite rows.
--
-- CREATE INDEX takes a lock that blocks writes on that table until the index
-- build finishes. On the empty local test database that lock is brief. On a
-- large production table, run each statement by itself with CONCURRENTLY and
-- outside a transaction, for example:
--   CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_action_requests_agent_created
--     ON action_requests (agent_id, created_at, id);
-- CONCURRENTLY cannot run inside a transaction block.
--
-- Rollback is DROP INDEX IF EXISTS for each name below. Dropping an index
-- does not drop the table or its rows. The older migrations are left unchanged.

CREATE INDEX IF NOT EXISTS ix_action_requests_agent_created
    ON action_requests (agent_id, created_at, id);

CREATE INDEX IF NOT EXISTS ix_policies_agent_order
    ON policies (agent_id, priority, created_at, id);

CREATE INDEX IF NOT EXISTS ix_audit_logs_agent_created
    ON audit_logs (agent_id, created_at, id);

CREATE INDEX IF NOT EXISTS ix_audit_logs_action_request_id
    ON audit_logs (action_request_id);

CREATE INDEX IF NOT EXISTS ix_audit_logs_created
    ON audit_logs (created_at, id);

CREATE INDEX IF NOT EXISTS ix_agents_owner_created
    ON agents (owner_user_id, created_at, id);

CREATE INDEX IF NOT EXISTS ix_agent_credentials_agent_created
    ON agent_credentials (agent_id, created_at, id);

CREATE INDEX IF NOT EXISTS ix_approvals_status_created
    ON approvals (status, created_at, id);
