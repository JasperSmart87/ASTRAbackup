/* test_settings_singleton.mjs -- one settings object per page, whatever URL astra_settings.mjs is imported under (Wren, 17 Nov 2026). */
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { readFileSync, readdirSync } from "node:fs";
const root = pathToFileURL(process.cwd() + "/").href;
console.warn = () => {};
let n = 0; const ok = (c, m) => { assert.ok(c, m); n++; console.log("ok   " + m); };
const a = await import(root + "static/js/astra_settings.mjs?v=eh2");
const b = await import(root + "static/js/astra_settings.mjs?v=eh3");
const c = await import(root + "static/js/astra_settings.mjs");
ok(a !== b && b !== c, "the three imports are three different module instances (as in the browser)");
ok(a.settings === b.settings && b.settings === c.settings, "...and they share ONE settings object");
let calls = 0;
const fetchFn = async () => { calls++; return { ok: true, json: async () => ({ flags: { room_normalized_bones: true, wake_arms: true } }) }; };
const pa = a.loadSettings(fetchFn); const pb = b.loadSettings(fetchFn);
ok(pa === pb, "one load promise serves both instances");
await pa;
ok(calls === 1, "settings are fetched once, not once per URL");
ok(b.settings.loaded === true && c.settings.room_normalized_bones === true && c.settings.wake_arms === true, "flags loaded through one URL are visible through the others");
ok(["sleep_slack", "sleep_soft_pose", "wake_arms"].every((k) => a.FLAG_NAMES.includes(k) && k in a.settings), "the three new flags are named and have defaults");
// no file under static/js may import it under two different URLs
const dir = new URL("static/js/", root); const specs = new Map();
for (const f of readdirSync(dir)) if (f.endsWith(".mjs")) {
  const src = readFileSync(new URL(f, dir), "utf8");
  for (const m of src.matchAll(/from\s+["']([^"']*astra_settings\.mjs[^"']*)["']|import\(\s*["']([^"']*astra_settings\.mjs[^"']*)["']\s*\)/g)) { const s = m[1] || m[2]; specs.set(s, (specs.get(s) || []).concat(f)); }
}
ok(specs.size === 1, "every import of astra_settings.mjs in static/js uses one specifier (" + [...specs.keys()].join(", ") + ")");
ok(/_rigNbAtBuild/.test(readFileSync(new URL("static/js/astra_vrm_driver.mjs", root), "utf8")), "the driver warns if room_normalized_bones changes after the Rig is built");
console.log(`DONE ${n} checks`);
