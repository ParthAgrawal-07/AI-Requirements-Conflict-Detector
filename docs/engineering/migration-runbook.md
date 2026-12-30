# Migration runbook — rehearse on a copy of real data first

Some migrations rewrite data, not just structure. **`0004_tenancy_roles`** moves users from "one workspace and one role
each" to projects, memberships and roles: it backfills rows and drops two columns. Rehearse it on a copy of the real
database before it reaches Render. The same steps apply to any later data-changing migration.

> The container entrypoint runs `alembic upgrade head` **every time the API starts**. A branch or preview deploy that
> points at the *shared* database therefore migrates it for everyone — and an older deploy then fails with
> `Can't locate revision identified by '0004'`. Give previews their own database, or do not deploy the branch until the
> migration has been rehearsed and merged.

## 1. Copy the production data (read-only on production)

```bash
# Render dashboard → your Postgres → "External Database URL"
pg_dump --no-owner --no-acl --format=custom "<EXTERNAL_DATABASE_URL>" -f prod.dump
```

(No local `pg_dump`? Run it in a container: `docker run --rm -v "$PWD:/out" postgres:16 pg_dump … -f /out/prod.dump`.)

## 2. Restore it into a scratch database

```bash
createdb rcd_rehearsal
pg_restore --no-owner --no-acl -d rcd_rehearsal prod.dump
```

The scratch database needs the `vector` extension (pgvector) like production; use the `pgvector/pgvector` image if your
local Postgres lacks it.

## 3. Record "before", migrate, record "after"

```bash
psql rcd_rehearsal -c "select 'workspaces',count(*) from workspaces union all select 'users',count(*) from users
                       union all select 'documents',count(*) from documents union all select 'requirements',count(*) from requirements"
cd backend
DATABASE_URL=postgresql://localhost/rcd_rehearsal alembic upgrade head      # time it; read any error
psql rcd_rehearsal -c "<the same query>"                                    # counts must be identical
```

## 4. Run the verification script

```bash
psql rcd_rehearsal -f backend/scripts/verify_tenancy_backfill.sql
```

Every row must show `problems = 0`. It checks that every workspace has a project, every document and requirement
points at a project of its own workspace, every workspace with members has exactly one Owner, nobody lost their
membership, the nine default roles exist, and no `critical` severity is left. (`tests/db/test_tenancy_migrations.py`
runs the same script on a generated 18,000-requirement dataset and on deliberately broken data, so it is known to
detect problems.)

## 5. Also check the downgrade path

```bash
DATABASE_URL=postgresql://localhost/rcd_rehearsal alembic downgrade 0003
DATABASE_URL=postgresql://localhost/rcd_rehearsal alembic upgrade head
```

Downgrading is best-effort (an Owner becomes `admin`, custom roles become `analyst`, platform admins and service
accounts are parked in a "Recovered users" workspace) — it is for emergencies, not routine use.

## 6. Deploying

1. Take a Render database backup/snapshot first.
2. Deploy to **one** service (the API runs the migration; the worker runs with `RUN_MIGRATIONS=0`).
3. If the deploy fails, the **first traceback in the deploy log** decides what happened:

| Log says | Meaning | Fix |
|---|---|---|
| `Can't locate revision identified by '0004'` | a branch already migrated the shared DB; this code does not know the revision | deploy the branch that has `0004`, or restore the snapshot |
| `Multiple head revisions are present` | two migrations share a parent (for example another teammate's `0005` and `0011` both on `0004`) | give one of them the other as `down_revision` |
| `relation "projects" already exists` / `column … already exists` | a previous attempt or another branch partly applied it | restore the snapshot; do not edit applied migrations |
| a SQL error inside `0004` (`null value in column`, `violates … constraint`) | real data has a shape the backfill did not expect | rehearse on a copy (above) and fix the data or the migration |
| `ModuleNotFoundError` / `ImportError` at start | a dependency missing from `requirements.txt` | add it and rebuild |
| the API starts but `/health/ready` fails | database or Redis URL/credentials | check the service's environment variables |


### Analysis work and document claims (0013)

Apply the migration before starting workers built from this revision. Verify that
`analysis_work_items` exists and that Celery Beat is running `analysis.recover`.
The recovery task reconstructs outstanding work for older runs from the current candidate
and check state. Extraction attempts from before the migration have no lease and are eligible
for recovery. The migration retains historical pairs and marks obsolete AI findings and consequence reports stale.

### AI data policy and file retention (0018)

Adds columns only, with defaults, so the release before keeps working on the new schema. Existing projects keep external
AI on and start with the hiding of confidential details on.

### Background jobs (0017)

Adds `background_jobs` and a job for every document that is `queued` or `processing`. After the deploy those documents are
processed within a minute: that includes uploads stranded long ago, so expect a short burst of work. Celery beat must be
running (`jobs.deliver`). Older code ignores the table, so a rollback needs nothing.

### Indexes and row level security (0025, 0026)

`0025` builds 30 indexes; writes to a table wait while its index is built, a second or less on tables of this size.
`0026` makes the role `coherespace_member`, so the user in `DATABASE_URL` must be a superuser (the Docker image's is) or
have `CREATEROLE`. The release before connects as the owner of the tables, for whom the policies do not count, so a
rollback needs nothing. If the API answers `404` for things people should see, or logs `permission denied`, set
`DB_ROW_SECURITY=false` and restart the API: access checks in the code go on as before. Restoring a dump into another
server: run `CREATE ROLE coherespace_member NOLOGIN` first, and leave out `--no-acl`.

### Audit seals (0028)

A new table and one index on `audit_log`; writes to the trail wait while the index is built, a second or less. The release
before ignores both, so a rollback needs nothing. The worker makes the first seal within the hour. It covers everything
in the trail by then, so what was changed **before** it cannot be seen. Check by hand with
`docker compose exec backend python -m app.cli check-audit`.

### Deleting for good (0029)

Takes three foreign keys off `audit_log`; it takes a moment. The release before works without them, so a rollback needs
nothing. A downgrade puts them back for new entries only (`NOT VALID`). Backups made before a deletion still hold what
was deleted, until they expire.

## 7. Expand, then contract

A rollback keeps the database where it is and starts the **previous** code on it (`scripts/deploy/release.sh`, migrations
off). So every migration has to leave the release before it working:

* **Fine in one release:** a new table, a new nullable column, a new column with a server default, a new index.
* **Two releases:** dropping or renaming a column, adding `NOT NULL` without a default, narrowing a type. First ship code
  that no longer needs the old shape, then drop it in the next release.
* If a change cannot be split, say so in the PR: a rollback of that release then means restoring a backup.
