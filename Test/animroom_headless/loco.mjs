import { pathToFileURL } from "node:url";
const run = async (dir, withClip) => {
  const { Locomotion } = await import(pathToFileURL(`${dir}/static/js/astra_locomotion.mjs`).href + "?" + dir);
  const L = new Locomotion({ bounds: 20 });
  L.goTo(0, 6, {source: "astra_choice", reason: "test"}); L.canWander = () => false;
  const trace = [];
  for (let i = 0; i < 300; i++) {
    const clip = withClip && (L.state === "start" || L.state === "stop") ? Math.min(1.6, 0.3 + L.stateFor) : undefined;
    L.update(1 / 30, { moveSpeed: 0.9 }, withClip ? { clipSpeed: clip } : {});
    trace.push(L.state + ":" + L.speed.toFixed(4) + ":" + L.pos.z.toFixed(4));
  }
  return trace;
};
const a = await run("before", false), b = await run("after", false), c = await run("after", true);
console.log("no clipSpeed identical:", JSON.stringify(a) === JSON.stringify(b));
console.log("with clipSpeed differs:", JSON.stringify(a) !== JSON.stringify(c), "states seen:", [...new Set(c.map((t) => t.split(":")[0]))].join(","), "final z", c.at(-1));
console.log("before final", a.at(-1));
