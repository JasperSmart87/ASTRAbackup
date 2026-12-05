// Test/sky_loader.mjs -- lets node resolve the page's import-map names ("three", "three/addons/...") for the headless sky checks.
import { register } from "node:module";
import { pathToFileURL } from "node:url";
const root = process.env.ASTRA_STATIC_ROOT || "C:/Astra/ASTRA-main/static/js";
const hooks = `
export async function resolve(spec, ctx, next) {
  const root = ${JSON.stringify(root)};
  if (spec === "three") return { url: "file:///" + root + "/three.module.min.js", shortCircuit: true };
  if (spec.startsWith("three/addons/")) return { url: "file:///" + root + "/vendor/jsm/" + spec.slice(13), shortCircuit: true };
  return next(spec, ctx);
}`;
register("data:text/javascript," + encodeURIComponent(hooks), pathToFileURL("./"));