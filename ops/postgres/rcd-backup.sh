#!/usr/bin/env bash
# Backups of the PostgreSQL cluster with pgBackRest (Parth, Dhvani — NFR-09, ADR-41).
#
#   rcd-backup schedule        the `backup` service: a full backup every 7 days, a differential one
#                              every day, a restore test every 30 days
#   rcd-backup now [full|diff] back up now
#   rcd-backup restore-test    restore the newest backup and all WAL next to the live cluster, read
#                              every row, compare it with the live database, throw it away
#   rcd-backup health          exit 1 when the last backup is too old, the last WAL segment could not
#                              be archived, or the last restore test failed (container healthcheck)
#   rcd-backup info            what is in the repository
#
# Going back for real is scripts/backup/restore.sh, on the host: the services must be stopped.
set -euo pipefail

STANZA=rcd
DB="${POSTGRES_DB:-requirements_conflict_detector}"
export PGUSER="${POSTGRES_USER:-postgres}"
STATE="${RCD_BACKUP_STATE:-/var/lib/rcd-backup}"
BIN="${PG_BIN:-/usr/lib/postgresql/16/bin}"
FULL_EVERY=$((7 * 24 * 3600))
DIFF_EVERY=$((24 * 3600))
TEST_EVERY=$((30 * 24 * 3600))
SLACK=$((2 * 3600))         # a backup may be this late before `health` complains
ROUND="${RCD_BACKUP_ROUND:-600}"

say() { echo "backup: $(date -u +%FT%TZ) $*"; }
live() { psql -XAtq -v ON_ERROR_STOP=1 -d "$DB" "$@"; }
br() { pgbackrest --stanza="$STANZA" "$@"; }

# Seconds since the newest backup that a restore could use: any type, or `full` only.
age_of() {
    local json
    json="$(br --output=json info)" || return 1
    live -v info="$json" -v kind="$1" <<'SQL'
SELECT coalesce(min(extract(epoch FROM now())::bigint - (b->'timestamp'->>'stop')::bigint), 999999999)
FROM json_array_elements((:'info')::json) s, json_array_elements(s->'backup') b
WHERE NOT coalesce((b->>'error')::boolean, false) AND (:'kind' = 'any' OR b->>'type' = :'kind')
SQL
}

now() {
    local kind="${1:-diff}"
    say "$kind backup starts"
    br --type="$kind" backup
    say "$kind backup done"
}

since_test() {
    local at
    at="$(stat -c %Y "$STATE/restore-test" 2>/dev/null || echo 0)"
    echo $(($(date +%s) - at))
}

schedule() {
    say "waiting for the database"
    until pg_isready -q -d "$DB"; do sleep 2; done
    until br stanza-create; do say "the repository is not usable yet"; sleep 30; done
    while true; do
        # One failure must not end the service: it is logged, `health` turns red, the next round tries again.
        if [ "$(age_of full || echo 0)" -ge "$FULL_EVERY" ]; then
            now full || say "FAILED: full backup"
        elif [ "$(age_of any || echo 0)" -ge "$DIFF_EVERY" ]; then
            now diff || say "FAILED: differential backup"
        elif [ "$(since_test)" -ge "$TEST_EVERY" ]; then
            restore_test || say "FAILED: restore test"
        fi
        sleep "$ROUND" & wait $!
    done
}

health() {
    local age problem=0
    age="$(age_of any)" || { echo "the repository cannot be read"; return 1; }
    if [ "$age" = 999999999 ]; then echo "there is no backup yet"; problem=1
    elif [ "$age" -ge $((DIFF_EVERY + SLACK)) ]; then echo "the last backup is $((age / 3600)) h old"; problem=1; fi
    if [ "$(live -c "SELECT coalesce(last_failed_time > coalesce(last_archived_time, '-infinity'), false) FROM pg_stat_archiver")" = t ]; then
        echo "the last WAL segment could not be archived"; problem=1
    fi
    if grep -q '^FAILED' "$STATE/restore-test" 2>/dev/null; then echo "the last restore test failed"; problem=1; fi
    return "$problem"
}

# Rows of the tables whose loss would hurt, as "table count" lines.
counts() {
    psql -XAtq -F ' ' -v ON_ERROR_STOP=1 "$@" <<'SQL'
SELECT format('SELECT %L, count(*) FROM %I', t, t)
FROM unnest(ARRAY['users','projects','documents','requirements','findings','baselines','audit_logs']) t
WHERE to_regclass(t) IS NOT NULL \gexec
SQL
}

TEST_DIR=""
end_test() {
    if [ -n "$TEST_DIR" ] && [ -d "$TEST_DIR" ]; then
        "$BIN/pg_ctl" -D "$TEST_DIR/data" -m immediate -s stop 2>/dev/null || true
        rm -rf "${TEST_DIR:?}"
    fi
    TEST_DIR=""
}

restore_test() {
    local result=0
    mkdir -p "$STATE"
    end_test
    if _restore_test > "$STATE/restore-test.new" 2>&1; then :; else
        result=1
        sed -i '1s/^/FAILED\n/' "$STATE/restore-test.new"
        [ -s "$STATE/restore-test.new" ] || echo FAILED > "$STATE/restore-test.new"
    fi
    end_test
    rm -rf "$STATE/scratch"
    mv "$STATE/restore-test.new" "$STATE/restore-test"
    sed 's/^/backup: restore test: /' "$STATE/restore-test"
    return "$result"
}

_restore_test() {
    local started seconds before after
    started="$(date +%s)"
    TEST_DIR="$STATE/scratch"
    rm -rf "${TEST_DIR:?}" && (umask 077; mkdir -p "$TEST_DIR/data" "$TEST_DIR/socket") || return 1
    before="$(counts -d "$DB")" || return 1
    live -c "SELECT pg_switch_wal()" >/dev/null || return 1     # so that the newest rows are archived
    br check || return 1
    br --pg1-path="$TEST_DIR/data" --type=default restore || return 1
    # The copy must never archive into the repository of the live cluster, nor be reachable.
    "$BIN/pg_ctl" -D "$TEST_DIR/data" -w -t 3600 -l "$TEST_DIR/log" -o "-c archive_mode=off \
        -c listen_addresses='' -c unix_socket_directories='$TEST_DIR/socket' -c port=5499 \
        -c config_file=$TEST_DIR/data/postgresql.conf -c hba_file=$TEST_DIR/data/pg_hba.conf" start >/dev/null \
        || { tail -5 "$TEST_DIR/log"; return 1; }
    until [ "$(psql -XAtq -h "$TEST_DIR/socket" -p 5499 -d "$DB" -c 'SELECT pg_is_in_recovery()')" = f ]; do sleep 1; done
    seconds=$(($(date +%s) - started))
    "$BIN/pg_dump" -h "$TEST_DIR/socket" -p 5499 -d "$DB" > /dev/null || return 1      # reads every row
    after="$(counts -h "$TEST_DIR/socket" -p 5499 -d "$DB")" || return 1
    echo "restored in ${seconds} s, data up to $(psql -XAtq -h "$TEST_DIR/socket" -p 5499 -d "$DB" \
        -c "SELECT coalesce(pg_last_xact_replay_timestamp()::text, 'the backup itself')")"
    echo "$after"
    # `before` was counted first, so the copy holds at least those rows unless some were deleted since.
    join <(sort <<< "$before") <(sort <<< "$after") | awk '$3 < $2 * 0.99 { print "too few rows: " $0; bad = 1 } END { exit bad }'
}

trap end_test EXIT
trap 'exit 143' TERM INT

case "${1:-}" in
    schedule) schedule ;;
    now) now "${2:-diff}" ;;
    restore-test) restore_test ;;
    health) health ;;
    info) br info ;;
    *) sed -n '2,16p' "$0" >&2; exit 2 ;;
esac
