-- Additive migration for ownership and reviewer identity.
-- Do not run this until the users table already exists.
-- This script does not update or delete existing rows.
--
-- Agents created before this column existed keep owner_user_id NULL.
-- Those rows are hidden from every user until an operator sets
-- owner_user_id to a real users.id. Do not invent an owner.
--
-- Pending approvals keep reviewer_user_id NULL until a person decides them.

ALTER TABLE agents
    ADD COLUMN IF NOT EXISTS owner_user_id UUID NULL REFERENCES users (id);

CREATE INDEX IF NOT EXISTS ix_agents_owner_user_id ON agents (owner_user_id);

ALTER TABLE approvals
    ADD COLUMN IF NOT EXISTS reviewer_user_id UUID NULL REFERENCES users (id);

CREATE INDEX IF NOT EXISTS ix_approvals_reviewer_user_id ON approvals (reviewer_user_id);
