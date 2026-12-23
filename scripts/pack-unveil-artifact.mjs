#!/usr/bin/env node
/**
 * Lay the static build out for a host that limits the number of files.
 *
 *   npm run build:unveil && node scripts/pack-unveil-artifact.mjs <out-dir>
 *
 * The frames go into JSON packs, one frame per line. Packs follow the player's
 * loading order: every 8th frame first, so the whole move can be scrubbed
 * early, then the rest in runs, so a pack holds neighbours.
 */
import { cp, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const out = process.argv[2] && path.resolve(process.argv[2]);
if (!out) throw new Error("usage: pack-unveil-artifact.mjs <out-dir>");
const PER_PACK = 14;

await rm(path.join(out, "film"), { recursive: true, force: true });
await mkdir(path.join(out, "film"), { recursive: true });
const index = {};
for (const tier of ["2k", "1k"]) {
  const dir = path.join(root, "public/unveil/film", tier);
  const files = (await readdir(dir)).filter((f) => f.endsWith(".webp")).sort();
  const last = files.length - 1;
  const coarse = files.filter((_, i) => i % 8 === 0 || i === last);
  const order = [...coarse, ...files.filter((f) => !coarse.includes(f))];
  for (let n = 0; n * PER_PACK < order.length; n++) {
    const pack = `film/${tier}-${String(n).padStart(2, "0")}.json`;
    const rows = await Promise.all(
      order.slice(n * PER_PACK, (n + 1) * PER_PACK).map(async (f) => {
        const key = `unveil/film/${tier}/${f}`;
        index[key] = pack;
        return JSON.stringify([key, (await readFile(path.join(dir, f))).toString("base64")]);
      }),
    );
    await writeFile(path.join(out, pack), `[\n${rows.join(",\n")}\n]\n`);
  }
}

const shim = `<script>
{
  const index = ${JSON.stringify(index)};
  const packs = {};
  const open = (name) =>
    (packs[name] ??= fetch(name)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(name + " " + r.status))))
      .then((rows) => new Map(rows))
      .catch((e) => { delete packs[name]; throw e; }));
  window.__UNVEIL_FRAME = async (path) => {
    const pack = await open(index[path]);
    const bytes = Uint8Array.from(atob(pack.get(path)), (c) => c.charCodeAt(0));
    pack.delete(path);
    return URL.createObjectURL(new Blob([bytes], { type: "image/webp" }));
  };
}
</script>
`;
const html = await readFile(path.join(root, "public/unveil-standalone.html"), "utf8");
await writeFile(path.join(out, "index.html"), html.replace('<div id="unveil-root">', () => `${shim}<div id="unveil-root">`));
for (const f of ["reference/ferrari-458.jpg", "showroom/ferrari-458-showroom.webp"]) {
  await cp(path.join(root, "public/unveil", f), path.join(out, "unveil", f), { recursive: true });
}
console.log(`packed ${Object.keys(index).length} frames into ${new Set(Object.values(index)).size} files`);
