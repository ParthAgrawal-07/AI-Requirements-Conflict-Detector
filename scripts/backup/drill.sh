#!/usr/bin/env bash
# The whole story on an empty Compose project, with a repository on a local volume (CI:
# .github/workflows/backup-drill.yml): back up, lose rows by mistake, go back to the minute before,
# lose the disk, get everything back, and let the monthly restore test check the result.
set -euo pipefail
cd "$(dirname "$0")/../.."

export COMPOSE_PROJECT_NAME=rcd-backup-drill RCD_DIR="$PWD"
export RCD_COMPOSE_FILES="docker-compose.yml docker-compose.backup.yml"
export BACKUP_REPO_TYPE=posix BACKUP_PASSPHRASE=drill-only-passphrase POSTGRES_PORT="${POSTGRES_PORT:-55432}"
read -r -a FILES <<< "$RCD_COMPOSE_FILES"
compose() { docker compose "${FILES[@]/#/-f}" "$@"; }
sql() { compose exec -T db psql -XAtq -v ON_ERROR_STOP=1 -U postgres -d requirements_conflict_detector "$@" </dev/null; }
expect() { [ "$2" = "$3" ] || { echo "drill: FAILED: $1: expected $3, got $2" >&2; exit 1; }; echo "drill: ok: $1"; }
wait_for_backup() {
    for _ in $(seq 60); do compose exec -T backup rcd-backup health </dev/null >/dev/null 2>&1 && return; sleep 3; done
    compose logs backup >&2; echo "drill: FAILED: no first backup" >&2; exit 1
}
clean() { compose down --volumes --remove-orphans >/dev/null 2>&1 || true; docker volume rm -f pgdata_before_restore >/dev/null 2>&1 || true; }

[ -f .env ] || { cp .env.example .env; trap 'rm -f .env; clean' EXIT; }
clean
compose build --quiet db
compose up -d --no-build db backup
sql -c "SELECT 1" >/dev/null 2>&1 || sleep 5
wait_for_backup
expect "the first backup is made without anyone asking" "$(compose exec -T backup rcd-backup info </dev/null | grep -c 'full backup')" 1

sql -c "CREATE TABLE requirements AS SELECT g AS id FROM generate_series(1, 1000) g"
sleep 2; before_mistake="$(sql -c "SELECT now()")"; sleep 2
sql -c "DELETE FROM requirements WHERE id > 10"
sql -c "SELECT pg_switch_wal()" >/dev/null
sleep 5
bash scripts/backup/restore.sh --yes --to "$before_mistake"
expect "the deleted rows are back" "$(sql -c 'SELECT count(*) FROM requirements')" 1000

sql -c "INSERT INTO requirements SELECT generate_series(1001, 1500)"
sql -c "SELECT pg_switch_wal()" >/dev/null
sleep 5
compose stop db backup
docker volume rm -f pgdata_before_restore >/dev/null
compose rm -f db backup >/dev/null
docker volume rm "${COMPOSE_PROJECT_NAME}_pgdata" >/dev/null
bash scripts/backup/restore.sh --yes --no-copy
expect "a lost disk loses nothing that was archived" "$(sql -c 'SELECT count(*) FROM requirements')" 1500

compose up -d --no-build backup
compose exec -T backup rcd-backup restore-test </dev/null
expect "the repository is encrypted" "$(compose exec -T backup sh -c 'head -c 8 "$(find /var/lib/pgbackrest/backup -name backup.manifest | head -1)"' </dev/null)" "Salted__"
echo "drill: passed"
