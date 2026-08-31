import { chromium } from "playwright";
import { mkdirSync } from "fs";

mkdirSync("/workspace/screenshots", { recursive: true });

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
page.on("console", (m) => {
  const t = m.text();
  if (t.includes("[prop]") || t.includes("error") || m.type() === "error") console.log("CON:", t);
});

await page.goto("http://127.0.0.1:8080/", { waitUntil: "networkidle", timeout: 60000 });
await page.waitForTimeout(4000);

// Inject measurement via r3f scene graph
const metrics = await page.evaluate(() => {
  const canvas = document.querySelector("canvas");
  if (!canvas) return { err: "no canvas" };
  // Find fiber root
  const key = Object.keys(canvas).find((k) => k.startsWith("__reactFiber") || k.startsWith("__reactContainer"));
  // Walk window.__R3F or store on canvas
  const store =
    canvas.__r3f?.root?.getState?.() ||
    canvas.__r3f?.store?.getState?.() ||
    null;
  // drei/r3f v9: internal fiber on canvas
  let scene = null;
  let found = [];
  const tryWalk = (obj, depth = 0) => {
    if (!obj || depth > 8) return;
    if (obj.isScene) scene = obj;
    if (obj.children) for (const c of obj.children) tryWalk(c, depth + 1);
  };
  // Access via __r3f
  const r3f = canvas.__r3f;
  if (r3f?.root) {
    const st = typeof r3f.root.getState === "function" ? r3f.root.getState() : r3f.root;
    scene = st?.scene;
  }
  if (!scene && window.__THREE_DEVTOOLS__) {
    // ignore
  }
  // Fallback: search all fibers
  function findSceneFromFiber(fiber, depth = 0) {
    if (!fiber || depth > 40) return null;
    const props = fiber.memoizedProps || fiber.pendingProps;
    if (props?.object?.isScene) return props.object;
    if (fiber.stateNode?.isScene) return fiber.stateNode;
    return (
      findSceneFromFiber(fiber.child, depth + 1) ||
      findSceneFromFiber(fiber.sibling, depth + 1)
    );
  }
  if (!scene) {
    const fiberKey = Object.keys(canvas).find((k) => k.startsWith("__reactFiber"));
    if (fiberKey) scene = findSceneFromFiber(canvas[fiberKey]);
  }

  if (!scene) {
    // last resort: traverse document for __r3f internal
    return { err: "no scene", keys: Object.keys(canvas).slice(0, 20) };
  }

  const bones = {};
  const meshes = [];
  scene.traverse((o) => {
    if (o.isBone) {
      if (/Bust|SkirtBack|Hips|UpLeg|Spine$/.test(o.name)) {
        bones[o.name] = {
          sx: +o.scale.x.toFixed(3),
          sy: +o.scale.y.toFixed(3),
          sz: +o.scale.z.toFixed(3),
          px: +o.position.x.toFixed(4),
          pz: +o.position.z.toFixed(4),
        };
      }
    }
    if (o.isSkinnedMesh) {
      o.updateMatrixWorld(true);
      const box = new (window.THREE?.Box3 || Object)();
      // compute via geometry
      meshes.push(o.name);
    }
  });

  // Compute world AABB of bust bones and hips
  const THREE = window.THREE;
  // try get THREE from first mesh
  let Box3, Vector3;
  scene.traverse((o) => {
    if (o.isSkinnedMesh && o.geometry) {
      // use constructors from three via mesh
    }
  });

  return { bones, meshCount: meshes.length, meshNames: meshes.slice(0, 15) };
});

console.log(JSON.stringify(metrics, null, 2));

// Orbit drag for side view
const box = await page.locator("canvas").boundingBox();
if (box) {
  const cx = box.x + box.width * 0.55;
  const cy = box.y + box.height * 0.45;
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx - 280, cy, { steps: 30 });
  await page.mouse.up();
  await page.waitForTimeout(800);
  await page.screenshot({ path: "/workspace/screenshots/bust-butt-side.png" });
  // more orbit to 3/4 back
  await page.mouse.move(cx, cy);
  await page.mouse.down();
  await page.mouse.move(cx - 120, cy + 40, { steps: 20 });
  await page.mouse.up();
  await page.waitForTimeout(600);
  await page.screenshot({ path: "/workspace/screenshots/bust-butt-back34.png" });
}

await browser.close();
console.log("done");
