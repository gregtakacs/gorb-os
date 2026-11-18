import { readFileSync } from "node:fs";
import { verifyRuntimesZip } from "/site/src/lib/runtime-bundle.ts";
import { readZip } from "/site/src/lib/zip.ts";

const [path, tag] = process.argv.slice(2);
const buf = readFileSync(path);
const entries = readZip(buf);
const v = verifyRuntimesZip(buf, tag);
console.log("ACCEPTED", JSON.stringify({ members: entries.length, version: v.version, hub: v.hub, ids: v.ids,
  runtimeFiles: v.runtimeFiles.length, runner: v.runnerFiles.map((f) => f.name), contract: v.contract?.name ?? null }));
// the same reader must refuse a wrong tag and a flipped byte
for (const [label, b, t] of [
  ["wrong tag", buf, "v0.0.1"],
  ["flipped byte", (() => { const c = Buffer.from(buf); c[c.length >> 1] ^= 0xff; return c; })(), tag],
] as const) {
  try { verifyRuntimesZip(b as Buffer, t as string); console.log("NOT REFUSED", label); process.exitCode = 1; }
  catch (e) { console.log("refused", label + ":", (e as Error).message.slice(0, 160)); }
}
