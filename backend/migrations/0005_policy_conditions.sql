-- Additive policy semantics for argument-aware rules.
-- Run this after 0004_production_indexes.sql.
--
-- Existing rows receive semantics_version 1 and conditions []. Those values
-- keep the original priority rule. This script does not update effects,
-- priorities, tools, actions, or enabled flags, and it does not rewrite
-- action or approval rows.
--
-- Do not run this against production from the application process. Apply it
-- with the database owner role, then grant the runtime role no new table.
-- The columns are on the existing policies table, so the current table
-- privileges already cover them.

ALTER TABLE policies
    ADD COLUMN IF NOT EXISTS semantics_version integer NOT NULL DEFAULT 1;

ALTER TABLE policies
    ADD COLUMN IF NOT EXISTS conditions json NOT NULL DEFAULT '[]'::json;

ALTER TABLE policies
    ADD COLUMN IF NOT EXISTS revision integer NOT NULL DEFAULT 0;
