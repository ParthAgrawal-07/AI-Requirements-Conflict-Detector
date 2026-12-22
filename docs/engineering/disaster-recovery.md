# Backups and disaster recovery

Parth, Dhvani. NFR-09, [ADR-41](decision-log.md). **Status: built and tested, off until the storage below exists.**

## 1. What is promised

| | Target | How it is met | How it is checked |
|---|---|---|---|
| Data loss (RPO) | 15 minutes | The database ships its changes (WAL) as soon as 16 MB are full, and at least every 5 minutes | `pg_stat_archiver`: *Project settings → System status → Backups* |
| Time to recover (RTO) | 1 hour | One script, no step by hand on a host that still works | Every restore test prints how long the restore took |
| History | 30 days, any second of it | Weekly full, daily differential backup, all WAL in between | `rcd-backup info` |
| Proof | A restore every 30 days | The `backup` service restores into a scratch directory, reads every row, compares it with the live database and deletes it | Its container turns *unhealthy* when it fails |

The RTO on the real data and host is **not measured yet**: read it from the first restore test after switching backups on.

## 2. What is backed up

| Data | Where | Backup |
|---|---|---|
| Everything people made: projects, requirements, findings, decisions, audit log | PostgreSQL | pgBackRest: full + differential + WAL, encrypted (AES-256) before it leaves the host |
| Uploaded documents | Azure Blob container (`UPLOAD_STORAGE=azure`) | Versioning and soft delete, 30 days. With `UPLOAD_STORAGE=local` they exist **only on the host's disk** |
| Queue, budgets, status | Redis | None needed: unfinished work is in the `background_jobs` table and is sent again |
| Secrets (`.env`, `.env.backup`) | The host | **By hand**: a copy in the team's password manager. Without `BACKUP_PASSPHRASE` no backup can be read |

## 3. Switching it on

In Azure, once. Use a storage account in another region than the VM, or with geo-redundancy (`Standard_GRS`):

```
az storage account create -n <account> -g <group> -l <region> --sku Standard_GRS --min-tls-version TLS1_2 --allow-blob-public-access false
az storage container create --account-name <account> -n pgbackup
az storage container create --account-name <account> -n uploads
az storage account blob-service-properties update --account-name <account> -g <group> \
  --enable-versioning true --enable-delete-retention true --delete-retention-days 30 \
  --enable-container-delete-retention true --container-delete-retention-days 30
```

pgBackRest removes backups older than 30 days itself. Give old *versions* of blobs a lifecycle rule (delete after 30
days), or they are kept, and paid for, for ever.

On the host:

1. `.env`: `BACKUPS_ENABLED=true`, `BACKUP_REPO_TYPE=azure`, `BACKUP_REPO_PATH=/rcd`, `BACKUP_PASSPHRASE=…`
   (`openssl rand -base64 48`; copy it to the password manager **now**).
2. `.env.backup` (`chmod 600`): `PGBACKREST_REPO1_AZURE_ACCOUNT`, `PGBACKREST_REPO1_AZURE_CONTAINER=pgbackup`,
   `PGBACKREST_REPO1_AZURE_KEY`.
3. Uploads: `UPLOAD_STORAGE=azure`, `AZURE_STORAGE_CONNECTION_STRING`, `AZURE_STORAGE_CONTAINER=uploads`.
4. Deploy. The database restarts once (seconds) on an image that is the same plus pgBackRest. The first full backup and
   the first restore test start by themselves.
5. `docker compose … exec backend python -m app.cli copy-uploads` copies the files that are on the disk already. Until it
   has run, documents uploaded earlier cannot be retried.
6. Check: `docker compose … exec backup rcd-backup info` and `… rcd-backup health`.

The restore test needs free disk space for a second copy of the database.

## 4. Recovering

**Someone deleted or changed the wrong thing.** Everything after the chosen moment is lost for *everyone*, so prefer
the application's own history (withdrawn requirements, baselines, audit log) for a small mistake.

```
scripts/backup/restore.sh --to "2026-12-22 10:15:00+00"
```

It shows the backups, asks, stops the application, keeps the current data in the volume `pgdata_before_restore`,
restores, and starts the application. Uploaded files are not rolled back: restore a deleted one from the container's
versions.

**The database is corrupt or the disk is gone:** `scripts/backup/restore.sh` (add `--no-copy` when there is nothing left
to keep).

**The host is gone:**

1. New VM with Docker, clone the repository to `~/rcd`, check out the commit that ran last (`~/.rcd/releases` is lost;
   use the last green *Deploy* run).
2. Put `.env` and `.env.backup` back from the password manager.
3. `docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.backup.yml build db`, then
   `scripts/backup/restore.sh --no-copy`.
4. `scripts/deploy/release.sh <commit>`; point the DNS name and the `VM_*` secrets at the new host.

**Afterwards:** `rcd-backup now full`, remove `pgdata_before_restore` when it is no longer needed (it is a full copy of
everyone's data), and write down what happened.

**A release went wrong:** that is `release.sh --rollback` ([`devops-guide.md`](devops-guide.md#releases-and-rollback)), not
a restore.

## 5. Who does what

| When | Who | What |
|---|---|---|
| Daily | Monitoring | Is the `backup` container healthy? |
| Every 30 days | The `backup` service | Restore test; its result is in `docker compose logs backup` |
| Twice a year | Two people | The *host is gone* path on a scratch VM, with a clock |
| Every change to the tooling | CI | `backup-drill.yml`: delete rows, go back; lose the disk, get it back |
