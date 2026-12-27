// Which line of our source a crash report means (ADR-68, docs/engineering/monitoring.md).
//
//   git checkout <the release's commit> && npm ci && npx vite build --sourcemap hidden
//   node scripts/where.mjs index-BkZxQ1.js:1:23456 [more places]
//
// The maps are made again instead of being published: the same commit gives the same file names.
import console from "node:console";
import { readFileSync } from "node:fs";
import { SourceMap } from "node:module";
import { join } from "node:path";
import process from "node:process";

for (const place of process.argv.slice(2)) {
  const [file, line, column] = place.split(":");
  try {
    const map = new SourceMap(JSON.parse(readFileSync(join("dist", "assets", `${file}.map`), "utf8")));
    const found = map.findEntry(Number(line) - 1, Number(column) - 1);
    console.log(`${place}  ${found.originalSource ?? "?"}:${(found.originalLine ?? -1) + 1}  ${found.name ?? ""}`);
  } catch (error) {
    console.log(`${place}  ${error.code === "ENOENT" ? "not in this build: is it the right commit?" : error.message}`);
  }
}
