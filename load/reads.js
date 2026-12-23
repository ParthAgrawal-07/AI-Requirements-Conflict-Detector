// People reading a large project at the same time: the dashboard, the map, lists and the Review
// Center, each about one page every 5 seconds. Fill the project first: load/large_project.py.
//   docker run --rm --network host -e VUS=200 -v $PWD/load:/load grafana/k6:0.54.0 run /load/reads.js
import http from "k6/http";
import { check, sleep } from "k6";

const API = `${__ENV.API || "http://localhost:8000"}/api/v1`;
const PAGES = {
  dashboard: ["/analytics"],
  requirements: ["/requirements?limit=50"],
  findings: ["/findings?sort=evidence&limit=20"],
  search: ["/findings?q=REQ-0123&limit=20"],
  review: ["/findings?status=flagged&sort=evidence&limit=50", "/findings/review-progress"],
  map: ["/graph"],
};
const names = Object.keys(PAGES);

export const options = {
  discardResponseBodies: true,
  scenarios: { read: { executor: "ramping-vus", startVUs: 0, stages: [
    { duration: "10s", target: Number(__ENV.VUS || 200) }, { duration: "45s", target: Number(__ENV.VUS || 200) },
  ], gracefulRampDown: "5s" } },
  thresholds: Object.fromEntries([
    ["http_req_failed", ["rate<0.01"]],
    ...names.map((name) => [`http_req_duration{page:${name}}`, [["dashboard", "map"].includes(name) ? "p(95)<2000" : "p(95)<300"]]),
  ]),
  summaryTrendStats: ["med", "p(95)", "max"],
};

export function setup() {
  const json = { responseType: "text" };
  const login = http.post(`${API}/auth/login`, { username: "owner@demo.local", password: "demo-password-123" }, json);
  const headers = { Authorization: `Bearer ${login.json("access_token")}` };
  for (const workspace of http.get(`${API}/workspaces`, { headers, ...json }).json()) {
    const id = workspace.id || workspace.workspace.id;
    const list = http.get(`${API}/workspaces/${id}/projects?limit=100`, { headers, ...json }).json();
    const project = (list.items || list).find((p) => p.name === "Large project");
    if (project) return { headers, base: `${API}/projects/${project.id}` };
  }
  throw new Error("Run load/large_project.py first");
}

export default function ({ headers, base }) {
  const page = names[Math.floor(Math.random() * names.length)];
  for (const path of PAGES[page]) {
    check(http.get(base + path, { headers, tags: { page } }), { "200": (r) => r.status === 200 });
  }
  sleep(4 + Math.random() * 2);
}
