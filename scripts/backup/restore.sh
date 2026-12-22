#!/usr/bin/env bash
# Put the database back to the newest state, or to a moment, from the backups (Parth, Dhvani — NFR-09,
# ADR-41). Step by step, with the case of a lost host: docs/engineering/disaster-recovery.md.
#
#   restore.sh                                   everything that was archived (after losing the disk)
#   restore.sh --to "2026-12-22 10:15:00+00"     just before a mistake; always give the time zone
#
# Runs in the deployment's clone. It stops the application, keeps a copy of the current data in the
# volume `pgdata_before_restore` (--no-copy skips that when there is no room), restores and starts
# everything again. It asks before it changes anything; --yes answers for unattended drills.
set -euo pipefail

cd "${RCD_DIR:-$HOME/rcd}"
read -r -a FILES <<< "${RCD_COMPOSE_FILES:-docker-compose.yml docker-compose.prod.yml docker-compose.backup.yml}"
compose() { docker compose "${FILES[@]/#/-f}" "$@"; }
say() { echo "restore: $*"; }

target="" copy=1 sure=0
while [ $# -gt 0 ]; do
    case "$1" in
        --to) target="${2:?--to needs a time}"; shift 2 ;;
        --no-copy) copy=0; shift ;;
        --yes) sure=1; shift ;;
        *) sed -n '2,12p' "$0" >&2; exit 2 ;;
    esac
done
if [ -n "$target" ] && ! [[ "$target" =~ (Z|[+-][0-9]{2}(:?[0-9]{2})?)$ ]]; then
    say "give the time zone too, for example \"$target+00\"" >&2
    exit 2
fi

compose run --rm --no-deps -T backup info
say "the application stops, and the database goes back to ${target:-the last archived change}"
if [ "$sure" != 1 ]; then
    read -r -p "Type 'restore' to go on: " answer
    [ "$answer" = restore ] || { say "nothing was changed"; exit 1; }
fi

started="$(date +%s)"
mapfile -t services < <(compose ps --services --status running | sed "/^$/d")
if [ "${#services[@]}" -gt 0 ]; then compose stop "${services[@]}"; fi

if [ "$copy" = 1 ]; then
    say "copying the current data to the volume pgdata_before_restore"
    compose run --rm --no-deps -T --user root -v pgdata_before_restore:/before --entrypoint bash backup \
        -c 'find /before -mindepth 1 -delete && cp -a /var/lib/postgresql/data/. /before/'
fi

options=(--stanza=rcd --delta)
if [ -n "$target" ]; then options+=(--type=time "--target=$target" --target-action=promote); fi
compose run --rm --no-deps -T --entrypoint pgbackrest backup "${options[@]}" restore

compose up -d --no-build --no-recreate db
say "replaying the archived changes"
for ((i = 0; i < 1800; i++)); do
    state="$(compose exec -T db sh -c 'psql -XAtq -U "${POSTGRES_USER:-postgres}" -d "${POSTGRES_DB:-postgres}" -c "SELECT pg_is_in_recovery()"' </dev/null 2>/dev/null || true)"
    [ "$state" = f ] && break
    sleep 2
done
if [ "$state" != f ]; then
    say "the database is not up yet; see: docker compose logs db" >&2
    exit 1
fi
if [ "${#services[@]}" -gt 0 ]; then
    compose start "${services[@]}"
else
    say "nothing else was running: start the application with scripts/deploy/release.sh"
fi
say "done in $(($(date +%s) - started)) s. Check the application, then take a new full backup:"
say "  docker compose ${FILES[*]/#/-f } exec backup rcd-backup now full"
