// Writes a .br and a .gz copy next to every text file of the build (ADR-62). Caddy cannot make Brotli
// itself; it serves these copies, compressed once with the best setting. Vercel does this by itself,
// so only the Docker image runs the script: node scripts/precompress.mjs dist
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import console from "node:console";
import process from "node:process";
import { brotliCompressSync, constants, gzipSync } from "node:zlib";

const root = process.argv[2] ?? "dist";
const TEXT = /\.(html|js|mjs|css|svg|json|txt|webmanifest)$/;
const SMALLEST = 1024; // below that the headers weigh more than what is saved

let before = 0;
let after = 0;
for (const name of readdirSync(root, { recursive: true })) {
  if (!TEXT.test(name)) continue;
  const path = join(root, name);
  const content = readFileSync(path);
  if (content.length < SMALLEST) continue;
  const brotli = brotliCompressSync(content, {
    params: {
      [constants.BROTLI_PARAM_QUALITY]: constants.BROTLI_MAX_QUALITY,
      [constants.BROTLI_PARAM_SIZE_HINT]: content.length,
    },
  });
  writeFileSync(`${path}.br`, brotli);
  writeFileSync(`${path}.gz`, gzipSync(content, { level: 9 }));
  before += content.length;
  after += brotli.length;
}
if (before === 0) throw new Error(`nothing to compress in ${root}`);
console.log(`precompress: ${Math.round(before / 1024)} KiB to ${Math.round(after / 1024)} KiB (Brotli)`);
