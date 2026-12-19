# Database migrations

Run these scripts against PostgreSQL, in this order:

1. `0001_initial_schema.sql`
2. `0002_auth_hardening.sql`
3. `0003_tool_execution.sql`
4. `0004_production_indexes.sql`
5. `0005_policy_conditions.sql`
6. `0006_policy_limit.sql`

`0001` creates the tables. `0002` adds `agents.owner_user_id` and `approvals.reviewer_user_id`. `0003` adds execution fields on `action_requests` and reserves `approvals.request_hash` and `approvals.expires_at` for a later approval-bound execution step. Run `0001` first. `0002` fails on a new database if `users`, `agents`, or `approvals` do not exist yet. `0003` fails if `action_requests` or `approvals` do not exist yet.

FastAPI does not apply migrations. Starting the API does not create or alter tables.

`0001` is for an empty database. Run it once. A second run fails because the tables already exist. If the tables are already present and only the ownership columns are missing, skip `0001` and run `0002`. `0002` adds those columns when they are absent and does not update or delete rows.

After `0002`, agents created before ownership keep `owner_user_id` null. Those agents are hidden from every user. Do not invent an owner. Before relying on one, set `owner_user_id` to a real `users.id`, or set `status` to `inactive`. An active unowned agent that already has an API key can still submit actions that no user can see or decide. Pending approvals keep `reviewer_user_id` null until a person decides them.

`0004` adds indexes for agent lists, policy order, audit history, credential lists, and approval lists. It does not drop or rewrite anything. A production database with a large table should create those indexes with `CONCURRENTLY` outside a transaction because a plain `CREATE INDEX` blocks writes until it finishes. Rollback is `DROP INDEX IF EXISTS` for the names in that file.

`0003` sets `execution_status` to `not_started` on existing action rows and leaves their `request_hash` null. Those rows stay readable. The execution gateway does not execute a row whose `request_hash` is null. Actions created by the API after the migration store a hash. The application fills `approvals.request_hash` and `approvals.expires_at` only when a human approves an action. No later migration is required for execution, approval binding, or stale-claim recovery. A pending approval leaves both columns empty. An expired approval is not rewritten. Stale `executing` rows are reconciled by the application to `unknown`; that does not require a schema change.

`0005` adds `policies.semantics_version`, `policies.conditions`, and `policies.revision`. Existing rows become version 1 with `[]` and revision 0. That preserves the priority rule and does not broaden a policy. Version 2 stores a conjunction of typed conditions. A policy created by this API starts at revision 1. `revision` increments when a policy is saved. Every update and delete must send `expected_revision`. Omitting it is HTTP 422. A stale value is HTTP 409 and the row stays unchanged.

`0005_policy_conditions.sql` has no `BEGIN`/`COMMIT`. Apply it with `psql -v ON_ERROR_STOP=1 -1`. Verify the file SHA-256 `82da1a97a02b99f76d5d4b2bbf8f8a329b9022185455fa7c7d183e5dc39dc9a2` first. Confirm the migration role is the table owner, recorded in production as `postgres`.

Safe deployment order: stop every process running a build from before this change, confirm old runtime sessions have closed, take the final frozen-state backup, replace the runtime credential, apply `0005` with the database owner role, then start only the new build. The application does not migrate on startup. A build from before this change selects the old columns and ignores `conditions`. A version 2 `ALLOW` would then authorize every matching tool and action. Do not start that build against a database where `0005` has been applied. `0005_policy_conditions_downgrade.sql` refuses to drop the columns while any row is version 2 or has a non-empty condition list, so dropping the columns is not a way to make the old build safe. Remove or edit those rows back to version 1 with an empty condition list before a downgrade, and do not run the old build in the meantime. Do not apply `0005` to production from the API process. The production sequence is in `docs/phase10-deployment-runbook.md`.

`0006` adds a before-insert trigger that locks the agent row and rejects a 101st policy. The script is one transaction. Apply it with `psql -v ON_ERROR_STOP=1` and without a second `-1`. Verify the file SHA-256 `11a8c12e351b56a83f03827192f7f9bd7cf1e0f591e1bab1d534433be38962a9` first. A failed statement rolls the function and trigger back together. It does not delete or rewrite policies. If an agent already has more than 100 policies, those rows stay. The trigger rejects only a later insert. Apply it as the table owner after `0005` and before starting this build. The runtime role does not create the trigger. Its existing `SELECT`, `INSERT`, `UPDATE`, and `DELETE` grants are enough, and the function is not `SECURITY DEFINER`. The API also checks the count and returns HTTP 422 with `This agent already has 100 policies.` SQLite installs the same cap as a trigger on the database file when the table is created or when a connection opens. Dropping the trigger does not discard conditions. Do not drop it and then run a build that inserts policies without the same check.

The API does not migrate on startup. `/health` stays available when the schema is missing. `/ready`, approval decisions, action submission, and execution return HTTP 503 until `policies.semantics_version`, `policies.conditions`, `policies.revision`, and a compatible `policies_limit_insert` trigger are all present on that request. A previous success is not reused. A disabled trigger or a function that no longer enforces the cap is not compatible. That response does not store an allow and does not describe the schema. An older application started after the migration can still ignore conditions. Stop every such process and do not start it again. This build cannot prevent that older binary from starting.
