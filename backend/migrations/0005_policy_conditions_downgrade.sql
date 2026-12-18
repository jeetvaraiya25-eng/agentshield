-- Refuse to drop argument conditions while any policy still uses them.
-- A row with semantics_version other than 1, or a non-empty conditions value,
-- would lose a restriction or become an unconditional legacy rule.
-- Empty legacy rows can be downgraded. Conditional rows must be deleted or
-- edited back to version 1 with an empty condition list by an administrator
-- before this script will proceed.

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM policies
        WHERE semantics_version IS DISTINCT FROM 1
           OR conditions::text NOT IN ('[]', 'null')
    ) THEN
        RAISE EXCEPTION 'Conditional policies exist. Refusing to drop policy conditions.';
    END IF;
END $$;

ALTER TABLE policies DROP COLUMN IF EXISTS revision;
ALTER TABLE policies DROP COLUMN IF EXISTS conditions;
ALTER TABLE policies DROP COLUMN IF EXISTS semantics_version;
