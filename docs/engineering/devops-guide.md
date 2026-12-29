# Deployment & DevOps

**Local Setup, Environment Config, and CI/CD**

| | |
|---|---|
| **Local** | Docker Compose |
| **Deploy** | One Azure VM: `docker-compose.prod.yml` with Caddy serving the SPA and proxying the API (see *Single-host production*). Railway/Render and Vercel were the original plan |
| **CI/CD** | GitHub Actions |
| **Status** | Implemented: Docker Compose for development, the production stack (#119), Backend CI, Frontend CI, E2E and deploy-on-push to the Azure VM. All four workflows were green on `main` on 24 Nov 2026 |

---

## 1. Local Development Setup

```bash
git clone <repo>
cd ai-requirements-conflict-detector
cp .env.example .env          # fill in DB creds, LLM API key
docker compose up --build

# Services started:
#   db        -> Postgres + pgvector on :5432
#   redis     -> Redis on :6379
#   migrate   -> runs `alembic upgrade head` once, then exits 0
#   backend   -> FastAPI on :8000 (waits for migrate to finish)
#   worker    -> Celery worker consuming the Redis queue (waits for migrate to finish)
#   frontend  -> Vite dev server on :5173
```

Requires **Docker Compose v2** (the `docker compose` plugin bundled with current Docker
Desktop / Docker Engine) — the legacy standalone `docker-compose` v1 binary doesn't support
the `condition: service_completed_successfully` dependency used by the `migrate` service.

No account exists after a fresh `docker compose up`. By default there is no open sign-up
(IT/DevOps stakeholder requirement: nobody can register without a join code). A public deployment
that serves many organisations can set **`OPEN_SIGNUP_ENABLED=true`** (ADR-37): the sign-in screen then
offers *Create account*, and each new organisation creates its own account and workspace (its Owner)
without you, after confirming its e-mail address through a link we send. That needs outgoing mail: set
`SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY` (`starttls` on 587, `ssl` on 465), `SMTP_USERNAME`, `SMTP_PASSWORD`,
`MAIL_FROM` and `APP_BASE_URL` (the https address of the web app, used in the link). Any SMTP relay works:
a Gmail account with an app password, or the free tier of Brevo, Resend, SendGrid or Mailgun. Staging and
production refuse to start with open sign-up on and no `SMTP_HOST`. In development without `SMTP_HOST` the
backend log prints each message, link included. Either way, create the first **platform administrator** (the only thing the CLI creates
in production) for operating the platform; with sign-up invite-only, it creates workspaces and issues
join codes:

```bash
make create-admin email=you@example.com name="Your Name"   # prompts for the password
# development only — a demo workspace with one member per default role, prints the password:
make seed-demo
```

By default only platform administrators can create workspaces; set `ALLOW_USER_WORKSPACE_CREATION=true`
to let any signed-in user do so. Sign-in is limited to `LOGIN_ATTEMPTS_PER_MINUTE` (default 10) attempts per e-mail
address and `LOGIN_IP_ATTEMPTS_PER_MINUTE` (default 30) per IP address. Join-code sign-up is limited to
`SIGNUP_ATTEMPTS_PER_MINUTE` (default 5) attempts per IP address and per e-mail address; behind a reverse proxy set **`TRUSTED_PROXY_HOPS`**
to the number of proxies in front of the API (Render: `1`), otherwise every client shares one address and sign-up
is limited to that many attempts per minute *globally*. The limit is kept in Redis; if Redis is unreachable it
degrades to a per-process counter (and logs a warning) rather than blocking sign-up. `make seed-demo` only runs when
`ENVIRONMENT` is `development` or `test` — never in staging or production, where its accounts would have a published
password. Before deploying a migration that changes data (such as `0004`), rehearse it on a copy of the real
database: see [`migration-runbook.md`](migration-runbook.md).

See the root `Makefile` (`make help`) for the rest of the day-to-day commands (logs, test,
lint, typecheck, migrations).

## 2. Environment Configuration

| Variable | Purpose |
|---|---|
| `ENVIRONMENT` | `development` / `test` / `staging` / `production` — staging/production enforce a strong `JWT_SECRET` and an explicit CORS list at startup |
| `DATABASE_URL` | Postgres connection string (pgvector-enabled instance) |
| `REDIS_URL` | Celery broker/result backend |
| `JWT_SECRET` | Signing key for auth tokens (FR-37) — never committed (NFR-12) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT lifetime, default 60 |
| `REFRESH_TOKEN_EXPIRE_DAYS` | How long a session may stay idle before signing in again (rotating refresh cookie, US-19), default 14 |
| `REFRESH_COOKIE_SAMESITE` | `lax` (default: SPA and API on one site, e.g. localhost) or `none` when they are on different sites (e.g. Vercel + Render); `none` requires `Secure` |
| `REFRESH_COOKIE_SECURE` | Unset = `Secure` everywhere except development/test |
| `LLM_PROVIDER` / `LLM_FALLBACK_PROVIDER` | `gemini` / `groq`, for the benchmark in `eval/` only ([`ai-providers.md`](ai-providers.md) §5). In the app each person adds their own Groq key (ADR-57) |
| `LLM_OUTPUT_RETRIES` | Re-asks after a reply fails schema validation before the pair is marked failed (US-05), default 3 |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Gemini key and model for the benchmark |
| `GROQ_API_KEY`, `GROQ_MODEL` | Groq key for the benchmark; `GROQ_MODEL` is also the model the app calls on people's own keys |
| `SIMILARITY_THRESHOLD_DEFAULT` | Default embedding pre-filter threshold (FR-10), overridable per workspace |
| `CANDIDATE_TOP_K` | Nearest neighbours per requirement kept as candidate pairs (US-05), default 10, range 1–50 |
| `CORS_ALLOWED_ORIGINS` | Comma-separated frontend origin(s) allowed to call the API |
| `API_REQUESTS_PER_MINUTE` | Requests of one signed-in person per minute over all routes (ADR-59), default 600, 0 = no limit |
| `WORKSPACE_REQUESTS_PER_MINUTE` | Requests of one workspace per minute, over all its members (ADR-72), default 6000, 0 = no limit |
| `API_STATEMENT_TIMEOUT_SECONDS` | How long one SQL statement of an API request may take (ADR-59), default 30, 0 = no limit |
| `DB_ROW_SECURITY` | PostgreSQL's own wall between workspaces (ADR-66), default true |
| `MAX_UPLOAD_SIZE_MB` | Upload size cap enforced at the API (FR-02), default 25 |

See [`.env.example`](../../.env.example) for the complete, commented list.

## 3. Docker Compose Topology (Planned)

See [`docker-compose.yml`](../../docker-compose.yml) for the actual, implemented topology
(six services: `db`, `redis`, `migrate`, `backend`, `worker`, `frontend`).

NFR-23 requires the system to run identically in local development and production via this same Docker Compose / containerized definition.

### One image, per-service differences

All backend services build `backend/Dockerfile`. Two things differ by service:

- **Dev tools.** The compose `backend` service builds with `INSTALL_DEV=1`, which adds `requirements-dev.lock`
  (pytest, ruff, mypy), so `make test`, `make lint`, `make typecheck` and `make fmt` work inside it. The default (`0`)
  keeps them out of production images. After pulling this change, run `docker compose build backend` once.
- **Fonts.** The image installs the fonts that PDF exports use (ADR-58), and its build fails when the main one is
  missing. Outside Docker an export uses the fonts of the machine; Latin, Greek and Cyrillic text always prints.
- **Healthchecks.** The image's check calls the API on `:8000`. `worker` overrides it with
  `celery inspect ping` against its own node; `beat` disables it, as it serves nothing to probe.

### Uploaded files and the shared volume

`POST /projects/{p}/documents` saves the file under `UPLOAD_DIR` (`/data/uploads`) and the **Celery worker reads it from
there**, so `backend` and `worker` must see the same directory — in Compose that is the shared `uploads`
volume. If they don't, documents end `failed` with a `[storage]` message saying so. On Railway/Render, where
container disks are private and ephemeral, deploying API and worker as separate services needs either one
shared volume or S3-compatible object storage; `app/services/storage.py` is the single place to swap
(Sprint 5 deployment task).

### Single-host production (Azure VM)

`docker-compose.prod.yml` layers over `docker-compose.yml` for one host. It builds the backend without dev tools, drops the
source bind mounts and `--reload`, stops publishing Postgres and Redis, and replaces the Vite dev server with the built
SPA served by **Caddy** (`frontend/Dockerfile` target `prod`, config in `Caddyfile`). Caddy gets the Let's Encrypt
certificate and proxies `/api/*`, `/ws` and `/health` to the API containers, so the SPA and the API share one origin and
the refresh cookie stays `SameSite=lax`. All services share one disk, so the `uploads` volume works unchanged.

1. Create an Ubuntu VM (`Standard_B2ms`, 8 GB, which leaves room for PyTorch, the embedding model and Postgres) with a
   public DNS label, and open ports 80 and 443. Install Docker (Compose >= 2.24.4).
2. Clone the repo and write `.env` with `ENVIRONMENT=production`, a fresh `JWT_SECRET` and `JOIN_CODE_PEPPER`, a strong
   `POSTGRES_PASSWORD` (also in `DATABASE_URL`), `SITE_ADDRESS=<host>`,
   `CORS_ALLOWED_ORIGINS=https://<host>`, `TRUSTED_PROXY_HOPS=1` (Caddy). AI needs no key here: people add their own (ADR-57).
3. `docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build`. The `migrate` service applies
   migrations first, as in development.
4. Create the first administrator:
   `docker compose -f docker-compose.yml -f docker-compose.prod.yml exec backend python -m app.cli create-admin --email … --name …`.

**Continuous deployment.** `.github/workflows/deploy-azure.yml` runs E2E on each push to `main`. Changes outside Markdown and `docs/`,
and manual runs on `main`, also run backend and frontend CI. Deployment requires all three suites to pass on the
same commit. The E2E job checks the public documentation routes through the production Caddy configuration.
After CI passes, the deploy job connects to the VM over SSH, resets `~/rcd` (a clone of this repo) to the pushed commit, and runs the
same `up -d --build` (see *Releases and rollback*). It then waits for `/health/ready`. It needs the repository secrets `VM_HOST`, `VM_USER`,
`VM_SSH_KEY` and `VM_KNOWN_HOSTS` (see the workflow header). `.env` and the Docker volumes live only on the VM.

**More than one container (ADR-62).** `API_REPLICAS=2` and `WORKER_REPLICAS=2` in `.env` start two of each with the next
release. Caddy asks Docker for the containers behind `backend` every 5 seconds, gives each request to the one with the
fewest open requests, and goes to another one when a container does not take the connection. While all of them restart,
a request waits up to 10 seconds instead of failing. Nothing is kept in a container: sessions, limits, live updates and
the queue are in PostgreSQL and Redis, uploads on the shared volume. Two limits to know:

* **Connections and memory.** Each API process takes up to 20 database connections (PostgreSQL allows 100) and may load
  the embedding model (~500 MB); each worker does load it. `API_WORKERS` starts processes inside a container,
  `API_REPLICAS` starts containers; processes = one times the other.
* **A second host** is not covered. It needs PostgreSQL and Redis that both can reach, uploads in Azure storage (ADR-41),
  and its address in the `Caddyfile`. There is only ever one `beat`.

**Compression.** The image holds a Brotli and a gzip copy of every text file of the web app
(`frontend/scripts/precompress.mjs`), and Caddy sends the one the browser asks for. Caddy has no Brotli for answers made on
the spot, so the API's JSON goes out as zstd or gzip. Vercel compresses with Brotli by itself.

**What a browser keeps.** Built files (`/assets/*`) for a year, because their names change with their content; fonts and
pictures for a week; the page itself is asked for every time. A built file that no longer exists is a 404, not the page.

**Headers of the pages.** The `Caddyfile` sends a Content-Security-Policy: scripts come from our own files only, and no
other site can show ours in a frame. Something new from another address (a font, a script, an API on another host) has to
be added there, or the browser refuses it. After a change to the inline script in `frontend/index.html`, its hash there
changes too; the E2E workflow says which one it expects.

**Networks (ADR-71).** The database and Redis are in the internal network `data`: no published port and no way to the
internet. The API, the worker, `beat` and the migration share it; Caddy does not. `docker-compose.backup.yml` gives the
database its way out again, because it copies to Azure. A new service that needs the database joins `data`.

**The admin gate (ADR-71), off by default.** `ADMIN_NETWORKS=<address> <network/24>` in `.env` lets only those addresses
reach `/api/v1/admin`; for everybody else it answers 404. `ADMIN_REQUIRES_TWO_STEP=true` asks administrators to switch on
two-step sign-in. To undo either, remove the line and start the release again.

**No web application firewall.** One inside Caddy needs our own build of it and takes requirement texts about SQL or
scripts for attacks; one in front costs money or needs our own domain. What is there: limits per person, address and
workspace, body, header and time limits, checked input, a Content-Security-Policy, and 404 for the files scanners try.
Azure protects every public address against floods at the network level, free of charge.

**No CDN.** The web app comes from the Azure server itself: small files, each fetched once (above). A CDN in front of it is a paid Azure service, so there is none.

**A staging site** needs a second server (`STAGING_ENABLED` in `deploy-azure.yml`), which costs money, so there is none.
What stands in for it, free: `e2e.yml` starts the whole stack for every pull request and uses it in a browser.

The SPA calls the origin that serves it, so the same `frontend` image works on any host. Set `VITE_API_BASE_URL` (compiled
into the bundle) only when the API lives on another host. Postgres lives on the VM's disk: switch on the backups of
[`disaster-recovery.md`](disaster-recovery.md) before anyone relies on the site.

## 4. CI/CD Pipeline (GitHub Actions)

- **Implemented (`backend-ci.yml`)**, on every push/PR touching `backend/`: ruff (lint +
  format check), mypy, pytest against real Postgres+pgvector and Redis service containers
  (not mocks — see `tests/conftest.py`), a check that Alembic has exactly one migration head,
  a `pip-audit` scan of the lockfile, and a Docker build check.
- `frontend-ci.yml` runs ESLint, TypeScript, frontend tests, `npm audit` of the runtime packages and a Docker build.
- **Dependency audits block a release, not a branch.** On `main` an advisory stops the deploy unless
  `backend/audit-exceptions.txt` names it with a reason and a review date that has not passed. On other branches
  the same job only reports, so a new CVE in a transitive package cannot stop everyone's work.
- Alembic migrations run automatically as a deploy step (the `migrate` service / container
  entrypoint), never applied by hand against a shared environment.
- Integration-checkpoint builds (Week 7, Week 11) are tagged releases so the team can point
  graders/reviewers at a known-good deployed state.

### Locked dependencies

CI, the Docker images and production install the same exact versions:

| Files | What they pin | Change them with |
|---|---|---|
| `backend/requirements.lock`, `requirements-dev.lock` | Every Python package, with hashes | Edit `requirements*.txt`, then `backend/scripts/lock_requirements.sh` |
| `backend/requirements-torch.txt` | The CPU-only PyTorch build (PyPI's Linux wheel is the ~3 GB CUDA build) | Edit the version, then run the same script |
| `frontend/package-lock.json`, `e2e/package-lock.json` | Every npm package; installed with `npm ci` | `npm install <package>`, commit the lockfile with `package.json` |
| `frontend/.nvmrc` | Node 22, for CI and the images (`node:22-slim`) | Both together |

`tests/core/test_dependency_locks.py` fails when a `requirements*.txt` range and its lockfile disagree, and `npm ci`
fails when `package.json` and `package-lock.json` do.

**Once a week** `dependency-updates.yml` moves the lockfiles to the newest versions the ranges allow, in one draft pull
request that asks nobody for review (ADR-69), and starts its checks. It needs *Settings → Actions → General → Allow GitHub
Actions to create and approve pull requests*; without it the branch is pushed and the run says so. New major versions
are outside the ranges: raise the range by hand. It costs nothing: the repository is public, so its minutes are free.

### Releases and rollback

`deploy-azure.yml` → `deploy-host.yml` → `scripts/deploy/release.sh`, piped to the host over SSH. The script starts the
revision, waits until every API container answers `/health/ready?require=worker,embeddings`, and **returns to the previous release by itself** when the new one is not ready
(the workflow still goes red). It keeps the list of releases in `~/.rcd/releases` on the host.

* **Disk space.** A release first removes images that this deployment no longer runs, and the build cache too when less
  than 15 GB is free (`WANTED_GB`). Volumes and other projects' images are never touched. The API, the worker, beat and
  the migration run one image, built once. If the build still fails, nothing that runs is changed, and the log says how
  much space was free. Then look at `docker system df` on the host, or give the VM a larger disk.
* **Work in progress.** Before anything else is replaced, the script stops the worker and gives its running jobs up to
  3 minutes (`stop_grace_period` in `docker-compose.prod.yml`), while the site still answers and new jobs wait in the
  queue. The API then gets 25 seconds for the requests it is answering. A job that needs longer is cut off and starts again
  by itself, an upload after at most 26 minutes.
* **Going back by hand:** *Actions → Roll back (Azure VM) → Run workflow*, or `release.sh --rollback` on the host.
* **The database does not go back.** Older code cannot migrate a newer database, so a rollback starts with
  migrations off. A migration therefore has to keep the release before it working
  ([`migration-runbook.md`](migration-runbook.md#7-expand-then-contract)).
* **Build once** (off by default): set the repository variable `DEPLOY_FROM_REGISTRY=true`. CI then builds the two images
  once per commit, pushes them to `ghcr.io/<owner>/<repo>/{backend,frontend}:<sha>` and the host only pulls them
  (`docker-compose.registry.yml`). The packages of a public repository still start private: make them public, or run
  `docker login ghcr.io` once on the host with a token that has `read:packages`.
* **Staging first** (off by default): create a GitHub environment named `staging` with its own `VM_*` secrets for a second
  host, then set `STAGING_ENABLED=true`. Production waits for it and is not touched when staging fails.

### AI models

The embedding model is **part of the backend image** (ADR-40): the `models` stage of `backend/Dockerfile` downloads the
revision pinned in `app/embeddings/artifacts.py` to `/opt/models`, loads it without network access and checks its
vectors. A build with a missing or broken model fails; a running release never needs the model hub.

| Setting | Meaning |
|---|---|
| `MODEL_DIR` | Folder of installed models. The image sets `/opt/models`; leave it unset for local development, where the Hugging Face cache is used |
| `MODELS_OFFLINE` | `true` = never download, fail at once if a model is missing |
| `NLI_MODEL` | The optional ranking model (ADR-38, ~370 MB). The one-shot `models` service of `docker-compose.prod.yml` fetches it into the `models` volume before the worker starts; a failure is a warning in its log |

* **Changing the embedding model or its weights:** change the pin, then re-embed, because vectors of two models
  cannot be compared. Vectors carry `model_version`, which is the model's name without the revision; a commit with new
  weights under the same name needs a new version string too.
* **On a host without access to huggingface.co:** build the image elsewhere (*Build once*, above), or run
  `python -m app.embeddings.artifacts install <folder>` where there is access and set `MODEL_DIR` to a copy of the folder.
* **Is it working?** *Project settings → System status*, or `/health/ready?require=worker,embeddings` for monitoring.

### Secrets

`.env` on the host works, and every setting can also come from a **file** in `/run/secrets` named like the setting
(`/run/secrets/jwt_secret`), which keeps it out of `docker inspect` and process listings. That is what Docker secrets and
the Azure Key Vault mounts produce. An environment variable wins over a file, so remove it from `.env` when you move it.

| Secret | Changing it |
|---|---|
| `JWT_SECRET` | Everyone signs in again |
| `JOIN_CODE_PEPPER` | Open join codes stop working; create new ones. Alerts to other apps need their address entered again, and a new signing secret. Authenticator apps stop working: people sign in with a recovery code and set the app up again, or run `reset-two-step` for them. Everybody enters their Groq key again |
| `GEMINI_API_KEY`, `GROQ_API_KEY` | Used by the benchmark only: replace it where the benchmark runs |
| `AZURE_STORAGE_CONNECTION_STRING`, storage keys in `.env.backup` | The account has two keys: switch to the second, then renew the first |
| `BACKUP_PASSPHRASE` | **Do not change it in place**: older backups need the old one. Start a new repository path |

### Monitoring

`MONITORING_ENABLED=true` and `GRAFANA_PASSWORD` in `.env` start Prometheus, Alertmanager, Tempo and Grafana with the next
release (ADR-45, ADR-61, at most 1.2 GB of memory). How to open the dashboard, and what to do for each alert:
[`monitoring.md`](monitoring.md).

### Virus scan

`COMPOSE_PROFILES=clamav` and `CLAMAV_HOST=clamav` in `.env` start ClamAV and scan every upload (ADR-42). It needs about
1.5 GB of memory and a minute to load; until it is ready, uploads answer `503 scanner_unavailable`.

## 5. Production Considerations (NFR-08, NFR-09, NFR-23)

- Target uptime: 99.5%, consistent with IT/DevOps support expectations (NFR-08).
- Automated backup and recovery for requirement data and audit logs (NFR-09): built (ADR-41), off until the storage account exists. See [`disaster-recovery.md`](disaster-recovery.md).
- Data residency / regulatory compliance (NFR-14, GDPR/HIPAA-style) is acknowledged in requirements but not required for the semester deployment target — flagged for the industry-extension picture only.

## 6. Repo Structure Reference

Owners follow [`IT314_RCD_Sprint_Plan_v5.md` §2](../planning/v5/IT314_RCD_Sprint_Plan_v5.md#2-team-and-areas-of-ownership); `.github/CODEOWNERS` enforces review.

```
backend/
  app/ingestion/       # Bansil — parsing and segmentation (implemented)
  app/context/         # Bansil — project context, brief drafter, context gate (implemented)
  app/intake/          # Bansil — EARS templates, composer schemas; posts and drafts later
  app/embeddings/      # Heet
  app/classification/  # Keval
  app/clarification/   # Madhav
  app/core/            # Parth — settings, db, security, auth, permissions, celery, errors, middleware
  app/api/             # Parth — routes; each area's routes are reviewed by its owner
  app/models/          # Parth — SQLAlchemy models for every table
  app/schemas/         # Parth — Pydantic request/response schemas
  app/services/        # Parth — business logic (routes stay thin)
  alembic/             # Parth — migrations 0001–0004a, 0011 implemented
  tests/               # Every owner adds tests for their package; Abhyudit owns integration tests
frontend/
  src/                 # Pranshu (shell, composer, requirements, …), Abhijeet (members, setup, findings, map, …)
docs/
  engineering/         # this document set
  planning/v5/         # revision 5 planning documents (source of truth)
  contracts/           # Sprint 0 interface contracts
  wireframes/          # screen wireframes
sample_docs/           # planted-conflict benchmark SRS and labels
.env.example           # implemented
docker-compose.yml     # implemented — db, redis, migrate, backend, worker, frontend
Makefile               # implemented — `make help` for day-to-day commands
```

Planned directories (`app/realtime/`, `app/graph/`, `app/lint/`, `app/consequences/`, `app/suggestions/`, `app/notifications/`, `app/export/`, `app/search/`, `eval/`, `e2e/`, `load/`) are created by their owners when their sprint starts; see `architecture.md` §2.
