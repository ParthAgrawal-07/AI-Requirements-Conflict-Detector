"""How the API does with a very large project (roadmap: 10,000 requirements, 20,000 relationships).

    cd backend
    DATABASE_URL=...  # a throwaway database, migrated, with `python -m app.cli seed-demo`
    python ../load/large_project.py            # fills "Large project" once, then measures
    python ../load/large_project.py --explain  # also prints the plan of every query over 50 ms

Every GET route that needs only a project is called as its first page shows it, one at a time, in
this process: the numbers are the server's own time without the network or a queue. Rules and AI
do not run, the data is made up. Exit code 1 when a route is over its budget.
"""

import argparse
import logging
import statistics
import sys
import time
import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from app.core import security
from app.core.database import get_engine
from app.main import app
from app.models import Project, User

NAME = "Large project"
REQUIREMENTS = 10_000
FINDINGS = 20_000
READ_MS = 300  # the roadmap's target for a standard read (p95)
# Dashboard and map: NFR-02. A file of the whole project is a download, not a page.
SLOW_MS = {"/analytics": 2000, "/graph": 2000, "/export": 10_000, "/open-items": 10_000}
QUERIES = {
    "/findings": [
        "?sort=evidence&limit=20",
        "?status=flagged&sort=severity&limit=50",
        "?q=REQ-9999",
    ],
    "/open-items": ["?format=json&counts_only=true", "?format=json", "?format=pdf"],
    "/requirements": ["?limit=50", "?limit=50&offset=9950", "?search=latency"],
}


def fill(db: Session, project: Project, owner: User) -> None:
    ids = {"p": project.id, "u": owner.id, "n": REQUIREMENTS, "f": FINDINGS}
    db.execute(
        text(
            """
            INSERT INTO requirements (id, project_id, source_req_id, body, state, origin, owner_id,
                                      order_index, is_protected)
            SELECT gen_random_uuid(), :p, 'REQ-' || lpad(i::text, 5, '0'),
                   'The ' || (ARRAY['billing','search','login','export','report'])[1 + i % 5]
                   || ' service number ' || i / 10 || ' shall answer with a latency under '
                   || i % 10 + 1 || ' seconds for every signed-in user of the workspace.',
                   (ARRAY['Proposed','Under_Review','Approved'])[1 + i % 3], 'post', :u, i, i % 50 = 0
            FROM generate_series(1, :n) i
            """
        ),
        ids,
    )
    # Neighbours at distance 1, 2, 3…: distinct pairs, an average of four edges per requirement.
    db.execute(
        text(
            """
            WITH r AS (SELECT id, order_index AS i FROM requirements WHERE project_id = :p),
            pairs AS (
                INSERT INTO candidate_pairs (id, requirement_a_id, requirement_b_id, similarity_score)
                SELECT gen_random_uuid(), least(a.id, b.id), greatest(a.id, b.id), 0.8
                FROM r a CROSS JOIN generate_series(1, 3) d JOIN r b ON b.i = a.i + d
                LIMIT :f RETURNING id
            ), numbered AS (SELECT id, row_number() OVER () AS k FROM pairs)
            INSERT INTO findings (id, project_id, candidate_pair_id, category, confidence, rationale,
                                  explanation, original_ai_output, severity, status)
            SELECT gen_random_uuid(), :p, id,
                   (ARRAY['Conflicting','Duplicate','Dependent'])[1 + k % 3], 0.5 + (k % 50) / 100.0,
                   'They state different limits.', 'They state different limits.', '{}',
                   (ARRAY['low','medium','high'])[1 + k % 3],
                   CASE WHEN k % 4 = 0 THEN 'dismissed' WHEN k % 4 = 1 THEN 'confirmed'
                        ELSE 'flagged' END
            FROM numbered
            """
        ),
        ids,
    )
    db.commit()
    db.connection(execution_options={"isolation_level": "AUTOCOMMIT"}).execute(text("ANALYZE"))


def routes(project_id: uuid.UUID) -> list[str]:
    found = []
    for path, methods in app.openapi()["paths"].items():
        if "get" not in methods or path.count("{") != 1 or "{project_id}" not in path:
            continue
        if any(p.get("required") and p["in"] == "query" for p in methods["get"]["parameters"]):
            continue
        suffix = path.split("{project_id}")[1]
        found += [
            path.replace("{project_id}", str(project_id)) + q for q in QUERIES.get(suffix, [""])
        ]
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--explain", action="store_true")
    parser.add_argument("--only", default="", help="routes that contain this")
    args = parser.parse_args()
    logging.disable(logging.INFO)
    engine = get_engine()
    with Session(engine, expire_on_commit=False) as db:
        demo = db.scalar(select(Project).where(Project.name == "Demo Project"))
        owner = db.scalar(select(User).where(User.email == "owner@demo.local"))
        if demo is None or owner is None:
            sys.exit("Run `python -m app.cli seed-demo` on this database first")
        project = db.scalar(select(Project).where(Project.name == NAME))
        if project is None:
            project = Project(name=NAME, workspace_id=demo.workspace_id, status=demo.status)
            db.add(project)
            db.flush()
            fill(db, project, owner)

    queries: list[tuple[float, str, Any]] = []

    @event.listens_for(engine, "before_cursor_execute")
    def before(conn: Any, _c: Any, _s: str, _p: Any, _x: Any, _m: bool) -> None:
        conn.info["at"] = time.perf_counter()

    @event.listens_for(engine, "after_cursor_execute")
    def after(conn: Any, _c: Any, statement: str, params: Any, _x: Any, _m: bool) -> None:
        queries.append(((time.perf_counter() - conn.info["at"]) * 1000, statement, params))

    client = TestClient(app)
    headers = {"Authorization": f"Bearer {security.create_access_token(owner.id)[0]}"}
    over = 0
    print("| Route | Status | First ms | Then ms | Budget ms | Queries | Slowest query ms | KB |")
    print("|---|---|---|---|---|---|---|---|")
    for route in routes(project.id):
        if args.only not in route:
            continue
        times = []
        for _ in range(3):
            queries.clear()
            started = time.perf_counter()
            response = client.get(route, headers=headers)
            times.append((time.perf_counter() - started) * 1000)
            if times[-1] > 10_000:
                break
        name = route.split(str(project.id))[1] or "/"
        budget = SLOW_MS.get(name.split("?")[0], READ_MS)
        if "counts_only" in name:
            budget = READ_MS
        median = statistics.median(times)
        slow = max(times[0], median) > budget
        over += slow
        slowest = max(queries, default=(0.0, "", None), key=lambda q: q[0])
        print(
            f"| `{name}` | {response.status_code} | {times[0]:.0f} "
            f"| {median:.0f}{' ❌' if slow else ''} | {budget} | {len(queries)} | {slowest[0]:.0f} | {len(response.content) / 1024:.0f} |"
        )
        if args.explain:
            for took, statement, params in list(queries):
                if took > 50 and statement.lstrip().upper().startswith(("SELECT", "WITH")):
                    with engine.connect() as conn:
                        plan = conn.exec_driver_sql(
                            f"EXPLAIN (ANALYZE, BUFFERS) {statement}", params
                        )
                        lines = "\n".join(row[0] for row in plan)
                    print(f"\n<!-- {took:.0f} ms\n{statement[:1500]}\n\n{lines[:3000]}\n-->")
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
