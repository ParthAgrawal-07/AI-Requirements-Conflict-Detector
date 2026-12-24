# Monitoring

How we learn that CohereSpace does not work before its users tell us (NFR-08, ADR-45). Everything here is off until
it is switched on.

## Switch it on

In `.env` on the host:

```bash
MONITORING_ENABLED=true
GRAFANA_PASSWORD=...        # openssl rand -base64 24
ALERT_EMAIL=you@example.org # needs SMTP_HOST; empty = alerts show in Grafana only
```

The next release starts Prometheus, Alertmanager, node-exporter and Grafana (at most 900 MB of memory together, 2 GB
of disk). None of them is reachable from outside. To open the dashboard:

```bash
ssh -L 3000:localhost:3000 <host>    # then http://localhost:3000, user admin
```

One machine cannot report its own death. Add an outside check of `https://<site>/health/ready` with any uptime service.

**Errors.** `SENTRY_DSN` sends unexpected errors to Sentry (or a compatible server you run): the type, the stack and
the request ID, without the message, variables, request or user (`app/core/error_reporting.py`).

**Logs.** Every line has the `request_id` that the error message shows. Background tasks keep the ID of the request that
caused them, so `docker compose logs backend worker | grep <id>` follows one click to its last task.

## What is measured

`GET /metrics` on the API, only inside the Docker network. Request times are counted in the API process. The rest is
read from PostgreSQL and Redis when Prometheus asks, at most every 20 seconds (`app/services/monitoring.py`), so workers
need no port of their own.

| Question | Metric |
|---|---|
| Is the API fast, does it fail? | `rcd_http_request_duration_seconds` by route template and status |
| Which part works? | `rcd_component_up` (missing = not set up or not used yet) |
| Are uploads processed? | `rcd_oldest_waiting_job_seconds`, `rcd_background_jobs`, `rcd_queue_depth`, `rcd_documents_uploaded_last_day` |
| How long does an analysis take? | `rcd_analysis_duration_seconds` (half, 95%), `rcd_analysis_runs` |
| Does the AI provider answer? What does it cost? | `rcd_ai_calls_last_15m`, `rcd_ai_call_p95_seconds`, `rcd_ai_tokens_last_day` for the 20 heaviest workspaces |
| Do people agree with the findings? | `rcd_findings_decided_last_week` by source and category |
| Do live connections hold? | `rcd_live_connections`, `rcd_live_connections_opened_total` |
| Does the host have room? | `rcd_database_connections`, `rcd_database_pool`, node-exporter's disk and memory |

**No content.** Labels are route templates and our own words for states. No requirement, document, prompt, name or
e-mail address; a test looks for them. The workspace ID is the only identifier. Token counts are estimates.

## Alerts and first steps

The rules are in `ops/monitoring/alerts.yml` and are tested by `alerts.test.yml`. The limits are first guesses: change
them once there is real traffic to compare with.

| Alert | Look at |
|---|---|
| ApiDown | `docker compose ps`, `logs backend`; after a release: `scripts/deploy/release.sh --rollback` |
| PartDown | the part named: `document_extraction` and `rule_based_analysis` = the worker, `ai_classification` = the provider or its key, `backups` = [`disaster-recovery.md`](disaster-recovery.md) |
| ApiErrors, ApiSlow | "Slowest routes" on the dashboard; `logs backend` for `app.db.slow` and tracebacks |
| JobsWaiting | the worker is down or busy: `logs worker`, "Tasks in Redis" |
| JobsGaveUp, UploadsFailing | the project's *Background jobs* tab says why, and can retry |
| AnalysisSlow, AiFailing | the provider's limits; the rules keep working without it |
| PeopleKeepReconnecting | Redis, the web server, or a release that just happened |
| DatabaseConnections | `pg_stat_activity`: idle transactions, more API processes than planned |
| DiskFull | uploads, Docker images (`docker image prune`), WAL that a broken backup keeps |
| MemoryFull | the worker (embedding model) and ClamAV use most |

## Not covered

Traces across services (the request ID does that for one host), a store for logs (Docker keeps them; set a log driver
for more), and errors in the browser.
