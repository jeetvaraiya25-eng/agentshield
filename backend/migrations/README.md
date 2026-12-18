# Database migrations

Run these scripts against PostgreSQL, in this order:

1. `0001_initial_schema.sql`
2. `0002_auth_hardening.sql`
3. `0003_tool_execution.sql`
4. `0004_production_indexes.sql`
5. `0005_policy_conditions.sql`

`0001` creates the tables. `0002` adds `agents.owner_user_id` and `approvals.reviewer_user_id`. `0003` adds execution fields on `action_requests` and reserves `approvals.request_hash` and `approvals.expires_at` for a later approval-bound execution step. Run `0001` first. `0002` fails on a new database if `users`, `agents`, or `approvals` do not exist yet. `0003` fails if `action_requests` or `approvals` do not exist yet.

FastAPI does not apply migrations. Starting the API does not create or alter tables.

`0001` is for an empty database. Run it once. A second run fails because the tables already exist. If the tables are already present and only the ownership columns are missing, skip `0001` and run `0002`. `0002` adds those columns when they are absent and does not update or delete rows.

After `0002`, agents created before ownership keep `owner_user_id` null. Those agents are hidden from every user. Do not invent an owner. Before relying on one, set `owner_user_id` to a real `users.id`, or set `status` to `inactive`. An active unowned agent that already has an API key can still submit actions that no user can see or decide. Pending approvals keep `reviewer_user_id` null until a person decides them.

`0004` adds indexes for agent lists, policy order, audit history, credential lists, and approval lists. It does not drop or rewrite anything. A production database with a large table should create those indexes with `CONCURRENTLY` outside a transaction because a plain `CREATE INDEX` blocks writes until it finishes. Rollback is `DROP INDEX IF EXISTS` for the names in that file.

`0003` sets `execution_status` to `not_started` on existing action rows and leaves their `request_hash` null. Those rows stay readable. The execution gateway does not execute a row whose `request_hash` is null. Actions created by the API after the migration store a hash. The application fills `approvals.request_hash` and `approvals.expires_at` only when a human approves an action. No later migration is required for execution, approval binding, or stale-claim recovery. A pending approval leaves both columns empty. An expired approval is not rewritten. Stale `executing` rows are reconciled by the application to `unknown`; that does not require a schema change.

`0005` adds `policies.semantics_version`, `policies.conditions`, and `policies.revision`. Existing rows become version 1 with `[]` and revision 0. That preserves the priority rule and does not broaden a policy. Version 2 stores a conjunction of typed conditions. `revision` increments when a policy is saved so a stale update returns HTTP 409 instead of replacing a newer definition.

Safe deployment order: stop every process running a build from before this change, apply `0005` with the database owner role, then start only the new build. The application does not migrate on startup. A build from before this change selects the old columns and ignores `conditions`. A version 2 `ALLOW` would then authorize every matching tool and action. Do not start that build against a database where `0005` has been applied. `0005_policy_conditions_downgrade.sql` refuses to drop the columns while any row is version 2 or has a non-empty condition list, so dropping the columns is not a way to make the old build safe. Remove or edit those rows back to version 1 with an empty condition list before a downgrade, and do not run the old build in the meantime. Do not apply `0005` to production from the API process.
