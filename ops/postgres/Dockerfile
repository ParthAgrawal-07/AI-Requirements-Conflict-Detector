# PostgreSQL with pgvector and pgBackRest (ADR-41). Used by docker-compose.backup.yml for the database
# itself, which archives its WAL, and for the `backup` service next to it. Same base image as
# docker-compose.yml, so switching backups on or off keeps the data directory.
FROM pgvector/pgvector:pg16

RUN apt-get update \
    && apt-get install -y --no-install-recommends pgbackrest \
    && rm -rf /var/lib/apt/lists/* \
    && install -d -o postgres -g postgres /var/lib/pgbackrest /var/lib/rcd-backup /var/spool/pgbackrest

COPY pgbackrest.conf /etc/pgbackrest/pgbackrest.conf
COPY --chmod=755 rcd-backup.sh /usr/local/bin/rcd-backup
