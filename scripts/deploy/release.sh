#!/usr/bin/env bash
# Release one revision on a single-host deployment, and go back by itself if it does not come up.
# (Parth, Dhvani: docs/engineering/devops-guide.md, "Releases and rollback".)
#
#   release.sh <git sha>                     build that revision on this host
#   IMAGE_PREFIX=ghcr.io/owner/repo release.sh <git sha>
#                                            run the images CI built and tested for that revision
#   release.sh --rollback                    return to the release before the current one
#
# Runs in the deployment's clone (RCD_DIR, default ~/rcd). The deploy workflow pipes this file over
# SSH, so the host always runs the version that belongs to the revision being released.
#
# A rollback never migrates: the previous code does not know a newer revision, and Alembic would
# stop. The database stays as it is, which is why migrations must stay compatible with the release
# before them (migration-runbook.md, "Expand, then contract").
set -euo pipefail

RCD_DIR="${RCD_DIR:-$HOME/rcd}"
STATE_DIR="${RCD_STATE_DIR:-$HOME/.rcd}"
IMAGE_PREFIX="${IMAGE_PREFIX:-}"
READY_ATTEMPTS="${READY_ATTEMPTS:-30}"
READY_INTERVAL="${READY_INTERVAL:-10}"
WANTED_GB="${WANTED_GB:-15}"
HISTORY="$STATE_DIR/releases"   # one "<sha> <image prefix or ->" per line, newest last

say() { echo "release: $*"; }

# ADR-41. A revision from before backups has no such file, whatever .env says.
backups() { [ -f docker-compose.backup.yml ] && grep -qs '^BACKUPS_ENABLED=true' .env; }

# ADR-45, the same way.
monitoring() { [ -f docker-compose.monitoring.yml ] && grep -qs '^MONITORING_ENABLED=true' .env; }

compose() {
    local files=(-f docker-compose.yml -f docker-compose.prod.yml)
    if [ -n "$IMAGE_PREFIX" ]; then files+=(-f docker-compose.registry.yml); fi
    if backups; then files+=(-f docker-compose.backup.yml); fi
    if monitoring; then files+=(-f docker-compose.monitoring.yml); fi
    docker compose "${files[@]}" "$@"
}

# Let the worker finish what it is doing while the site still answers. `up` stops every container that
# changes before it starts the first new one, so a worker that finished its work there would keep the
# API away for as long. New jobs wait in the queue. How long it may take: `stop_grace_period`.
drain() {
    say "waiting for running jobs"
    compose stop beat worker || say "could not stop the worker first; it stops with the rest" >&2
}

# Bring up <sha> with migrations on (1) or off (0). Volumes are never touched.
# Called in conditions, where `set -e` does not apply, so every step hands its failure on itself.
start() {
    local sha="$1" migrate="$2"
    git reset --quiet --hard "$sha" || return 1
    export RUN_MIGRATIONS_ON_DEPLOY="$migrate" RELEASE_SHA="$sha"
    if [ -n "$IMAGE_PREFIX" ]; then
        export BACKEND_IMAGE="$IMAGE_PREFIX/backend:$sha" FRONTEND_IMAGE="$IMAGE_PREFIX/frontend:$sha"
        compose pull --quiet --ignore-buildable || return 1
        if backups; then compose build --quiet db || return 1; fi   # built here in every case
        drain
        compose up -d --no-build --remove-orphans
    else
        drain
        compose up -d --build --remove-orphans
    fi
}

free_gb() { df -Pk "$RCD_DIR" | awk 'NR == 2 { print int($4 / 1048576) }'; }

# Images this deployment no longer runs, and images without a name. A container's image and every
# volume stay, and so do the images of anything else on the host.
remove_unused_images() {
    local label repository
    repository="$(git config --get remote.origin.url || true)"
    docker image prune -f >/dev/null || true
    # The first label is on what Compose built here, the second on what CI pushed.
    for label in "com.docker.compose.project=$(basename "$RCD_DIR")" \
        "org.opencontainers.image.source=${repository%.git}"; do
        docker image prune -af --filter "label=$label" >/dev/null || true
    done
}

# A release needs room for its own image next to the running one. The build cache goes only when
# space is short, because the next build is slower without it.
make_room() {
    remove_unused_images
    if [ "$(free_gb)" -lt "$WANTED_GB" ]; then docker builder prune -af >/dev/null || true; fi
    say "$(free_gb) GB free on this host"
}

# Build <sha> before anything that runs is touched, so a build that fails changes nothing. `start`
# then finds the images built. Images from CI are pulled in `start`, also before it replaces anything.
build() {
    if [ -n "$IMAGE_PREFIX" ]; then return 0; fi
    git reset --quiet --hard "$1" || return 1
    RELEASE_SHA="$1" compose build
}

# Every API container (API_REPLICAS, ADR-62) answers for itself.
all_answer() {
    local wanted="" container containers
    if grep -qs API_REPLICAS docker-compose.prod.yml; then   # not in a revision from before it
        wanted="$(sed -n 's/^API_REPLICAS=\([0-9][0-9]*\).*/\1/p' .env 2>/dev/null | tail -n 1)"
    fi
    containers="$(compose ps -q backend)" || return 1
    if [ "$(wc -w <<<"$containers")" -lt "${wanted:-1}" ]; then return 1; fi
    for container in $containers; do
        docker exec "$container" python -c \
            "import urllib.request as u; u.urlopen('http://localhost:8000/health/ready?require=worker,embeddings', timeout=5)" \
            </dev/null >/dev/null 2>&1 || return 1
    done
}

ready() {
    local attempt
    for ((attempt = 1; attempt <= READY_ATTEMPTS; attempt++)); do
        if all_answer; then return 0; fi
        if [ "$attempt" -lt "$READY_ATTEMPTS" ]; then sleep "$READY_INTERVAL"; fi
    done
    return 1
}

record() { echo "$1 ${IMAGE_PREFIX:--}" >> "$HISTORY"; }

use_prefix_of() {   # history line -> how that release was started
    IMAGE_PREFIX="${1#* }"
    if [ "$IMAGE_PREFIX" = "-" ]; then IMAGE_PREFIX=""; fi
}

rollback() {
    local target
    if [ ! -f "$HISTORY" ] || [ "$(wc -l < "$HISTORY")" -lt 2 ]; then
        say "there is no earlier release to return to" >&2
        return 1
    fi
    target="$(tail -n 2 "$HISTORY" | head -n 1)"
    use_prefix_of "$target"
    say "returning to ${target%% *}"
    make_room
    start "${target%% *}" 0
    ready || { say "the earlier release is not ready either; see: docker compose logs" >&2; return 1; }
    sed -i '$ d' "$HISTORY"
    say "running ${target%% *}"
}

release() {
    local sha="$1" previous
    git fetch --quiet origin
    if [ "$(git rev-parse HEAD)" != "$sha" ] && git merge-base --is-ancestor "$sha" HEAD; then
        say "a newer revision is already here"
        return 0
    fi
    # The first run after this script arrives has no history: what is checked out is what runs.
    if [ ! -s "$HISTORY" ]; then echo "$(git rev-parse HEAD) -" >> "$HISTORY"; fi
    previous="$(tail -n 1 "$HISTORY")"

    make_room
    if ! build "$sha"; then
        say "could not build $sha ($(free_gb) GB free); what was running still runs" >&2
        git reset --quiet --hard "${previous%% *}"
        return 1
    fi

    if start "$sha" 1 && ready; then
        if [ "${previous%% *}" != "$sha" ]; then record "$sha"; fi
        remove_unused_images
        say "running $sha"
        return 0
    fi

    say "$sha did not become ready; last log lines follow" >&2
    compose logs --tail 60 migrate backend worker >&2 || true
    if [ "${previous%% *}" = "$sha" ]; then return 1; fi
    use_prefix_of "$previous"
    say "returning to ${previous%% *}" >&2
    if start "${previous%% *}" 0 && ready; then
        say "running ${previous%% *} again; $sha was not released" >&2
    else
        say "the previous release is not ready either; this host needs a person" >&2
    fi
    return 1
}

main() {
    mkdir -p "$STATE_DIR"
    cd "$RCD_DIR"
    case "${1:-}" in
        --rollback) rollback ;;
        "" | -*) echo "usage: release.sh <git sha> | --rollback" >&2; return 2 ;;
        *) release "$1" ;;
    esac
}

main "$@"
