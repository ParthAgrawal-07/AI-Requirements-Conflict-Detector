# Large project — 10,000 requirements, 20,000 relationships, 200 people reading

| | |
|---|---|
| **Requirements** | NFR-02 (dashboard and map within 2 s), roadmap targets: standard reads p95 < 300 ms, 200 people |
| **Scripts** | `load/large_project.py` (fills the project, times every read route), `load/reads.js` (k6 0.54) |
| **Where** | 23 Dec 2026, a cloud machine with 4 cores at 2.1 GHz; PostgreSQL 16 + pgvector, Redis, the API and k6 share it |
| **Not covered** | AI calls, uploads, writes and reconnects under load. No network. The data is made up |

## 1. One request at a time

The server's own time. The map was already in the cache here; building it took 1.25 s.

| Route | Status | First ms | Then ms | Budget ms | Queries | Slowest query ms | KB |
|---|---|---|---|---|---|---|---|
| `/` | 200 | 50 | 19 | 300 | 8 | 0 | 1 |
| `/members` | 200 | 24 | 18 | 300 | 9 | 1 | 0 |
| `/context` | 200 | 20 | 18 | 300 | 9 | 0 | 1 |
| `/context/versions` | 200 | 21 | 21 | 300 | 9 | 2 | 0 |
| `/documents` | 200 | 25 | 18 | 300 | 9 | 1 | 0 |
| `/jobs` | 200 | 21 | 18 | 300 | 9 | 1 | 0 |
| `/system-status` | 200 | 22 | 22 | 300 | 8 | 4 | 1 |
| `/requirements?limit=50` | 200 | 45 | 42 | 300 | 9 | 13 | 27 |
| `/requirements?limit=50&offset=9950` | 200 | 43 | 42 | 300 | 9 | 18 | 27 |
| `/requirements?search=latency` | 200 | 33 | 33 | 300 | 9 | 10 | 27 |
| `/llm-usage` | 200 | 21 | 18 | 300 | 9 | 0 | 0 |
| `/llm-usage/log` | 200 | 18 | 18 | 300 | 9 | 1 | 0 |
| `/channels` | 200 | 24 | 20 | 300 | 8 | 1 | 0 |
| `/graph` | 200 | 44 | 44 | 2000 | 8 | 1 | 5969 |
| `/findings?sort=evidence&limit=20` | 200 | 111 | 80 | 300 | 14 | 39 | 30 |
| `/findings?status=flagged&sort=severity&limit=50` | 200 | 51 | 51 | 300 | 13 | 11 | 75 |
| `/findings?q=REQ-9999` | 200 | 150 | 148 | 300 | 12 | 57 | 0 |
| `/issues` | 200 | 21 | 18 | 300 | 9 | 0 | 0 |
| `/change-requests` | 200 | 23 | 20 | 300 | 9 | 1 | 0 |
| `/decision-rules` | 200 | 20 | 19 | 300 | 8 | 1 | 0 |
| `/thresholds/preview` | 200 | 323 | 277 ❌ | 300 | 18 | 17 | 0 |
| `/suggestions/stats` | 200 | 25 | 19 | 300 | 10 | 0 | 0 |
| `/baselines` | 200 | 17 | 15 | 300 | 8 | 0 | 0 |
| `/analytics` | 200 | 244 | 64 | 2000 | 21 | 5 | 1 |
| `/changes` | 200 | 19 | 19 | 300 | 8 | 1 | 0 |
| `/changes/summary` | 200 | 25 | 21 | 300 | 9 | 1 | 0 |
| `/graph/revisions` | 200 | 21 | 20 | 300 | 10 | 1 | 0 |
| `/compliance/queue` | 200 | 120 | 124 | 300 | 58 | 20 | 253 |
| `/compliance/audit` | 200 | 89 | 89 | 300 | 12 | 16 | 390 |
| `/findings/review-progress` | 200 | 25 | 25 | 300 | 8 | 5 | 0 |
| `/ai-feedback` | 200 | 335 | 335 ❌ | 300 | 11 | 18 | 1 |
| `/srs/readiness` | 200 | 508 | 509 ❌ | 300 | 15 | 57 | 2 |
| `/srs` | 200 | 22 | 19 | 300 | 8 | 1 | 0 |
| `/export` | 200 | 4897 | 4857 | 10000 | 82 | 13 | 62 |
| `/open-items?format=json&counts_only=true` | 200 | 28 | 25 | 300 | 12 | 4 | 0 |
| `/open-items?format=json` | 200 | 1037 | 1009 | 10000 | 153 | 28 | 4162 |
| `/open-items?format=pdf` | 200 | 4727 | 4727 | 10000 | 153 | 26 | 10876 |

What was slow and is not any more:

| Route | Before | Now | Cause |
|---|---|---|---|
| Search in findings | did not finish in 60 s | under 0.2 s | a subquery ran once per finding |
| Banner on *Baselines* and *Updated SRS* | 7.5 s, 10.9 MB | under 0.1 s, under 1 KB | the page loaded the whole open-items report to show four counts (`counts_only`) |
| SRS readiness | 1.7 s | about 0.5 s | every live finding was loaded to find the blocking ones |

Still over 300 ms: SRS readiness, the AI feedback page and the threshold preview. They are opened rarely.

## 2. Many people at once

Each person opens a page (dashboard, map, requirements, findings, search, Review Center) about every 5 seconds.
p95 in ms:

| | Dashboard | Map | Requirements | Findings | Review | Search | Failed |
|---|---|---|---|---|---|---|---|
| 200 people, 1 process, **before** | 60,000 | 60,000 | 60,000 | 60,000 | 60,000 | 60,000 | **47.8%** |
| 200 people, 1 process | 2,170 | 2,220 | 1,960 | 2,160 | 2,130 | 2,280 | 0% |
| 100 people, 1 process | 203 | 190 | 131 | 308 | 209 | 352 | 0% |
| 200 people, 2 processes | 314 | 217 | 198 | 383 | 341 | 548 | 0% |

**The lock-up.** A request took a database connection to check who is asking, gave its thread back, and needed a thread
again for the answer. With more requests than connections, all 40 threads waited for a connection whose owner waited
for a thread, until the 30-second timeout. Requests now wait for a connection before they take a thread
(`app/core/database.py`, `get_db`), and the pool has 20 connections per process instead of 15. The test
`test_a_crowd_is_served_through_two_connections` fails without the fix.

**What it means for production.** The host runs one API process. That is enough for about 100 people reading a project
of this size at once. For more, set `API_WORKERS=2` in `.env` (a second process may load the embedding model, about
500 MB). The metrics add the processes up.

**Already there:** one request builds the map for a revision while the others wait for it (`snapshot_cache.py`), so a
rebuild does not run fifty times.
