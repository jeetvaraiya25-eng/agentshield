-- Refuse a 101st policy for one agent.
-- Existing rows are not deleted or rewritten. The trigger locks the agent
-- row so two concurrent inserts cannot both pass a count of 99.
-- The application returns the same limit as HTTP 422 before insert.
-- BEGIN/COMMIT keeps a failed statement from leaving the function without the trigger.
-- Apply this as the table owner. The runtime role only needs its existing
-- SELECT, INSERT, UPDATE, and DELETE grants. The function is not SECURITY DEFINER.

BEGIN;

CREATE OR REPLACE FUNCTION agentshield_reject_policy_overflow()
RETURNS trigger
LANGUAGE plpgsql
AS $$
BEGIN
    PERFORM 1 FROM agents WHERE id = NEW.agent_id FOR UPDATE;
    IF (SELECT COUNT(*) FROM policies WHERE agent_id = NEW.agent_id) >= 100 THEN
        RAISE EXCEPTION 'policy_limit' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS policies_limit_insert ON policies;

CREATE TRIGGER policies_limit_insert
    BEFORE INSERT ON policies
    FOR EACH ROW
    EXECUTE FUNCTION agentshield_reject_policy_overflow();

COMMIT;
