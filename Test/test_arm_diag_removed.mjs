// test_arm_diag_removed.mjs -- staged tidy-up: the temporary ASTRA_ARM_DIAG diagnostic is gone.
import { readFileSync, existsSync } from "node:fs";

const ROOT = new URL("../", import.meta.url);
let n = 0;
let failed = 0;
function ok(cond, msg) {
  n += 1;
  if (cond) console.log(`ok ${n} ${msg}`);
  else { failed += 1; console.log(`NOT OK ${n} ${msg}`); }
}
function text(rel) { return readFileSync(new URL(rel, ROOT), "utf8"); }

const settings = text("static/js/astra_settings.mjs");
const glb = text("static/js/astra_vessel_glb.mjs");
const app = text("app.py");
const bat = text("run_astra.bat");
const organs = text("organs.json");

ok(!/FLAG_NAMES\.push\("arm_diag"\)/.test(settings), "astra_settings.mjs no longer registers arm_diag");
ok(!/\("__wrenArmDiag"|astra_arm_diag\.mjs|\/vessel\/arm_diag|settings\.arm_diag\)/.test(glb)
   && !/__wrenArmDiag/.test(glb)
   && !/astra_arm_diag\.mjs/.test(glb)
   && !/\/vessel\/arm_diag/.test(glb)
   && !/settings\.arm_diag/.test(glb), "astra_vessel_glb.mjs no longer loads or posts the arm diagnostic");
ok(!/\("arm_diag", "ASTRA_ARM_DIAG"\)/.test(app), "app.py no longer serves the arm_diag flag");
ok(!/\/vessel\/arm_diag/.test(app) && !/_ARM_DIAG_LOCK/.test(app) && !/def vessel_arm_diag/.test(app), "app.py no longer has the /vessel/arm_diag route");
ok(!/ASTRA_ARM_DIAG/.test(bat), "run_astra.bat no longer names ASTRA_ARM_DIAG");
ok(!/"astra_arm_diag"/.test(organs), "organs.json no longer lists astra_arm_diag");
ok(!existsSync(new URL("static/js/astra_arm_diag.mjs", ROOT)), "static/js/astra_arm_diag.mjs is not in the staged tree");
ok(!existsSync(new URL("Test/test_arm_diag.mjs", ROOT)), "Test/test_arm_diag.mjs is not in the staged tree");
if (failed) {
  console.log(`FAILED ${failed} of ${n} checks`);
  process.exit(1);
}
console.log(`DONE ${n} checks`);
