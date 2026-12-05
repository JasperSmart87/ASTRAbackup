import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

// Load the actual browser modules, replacing only the browser import URL.
const poseUrl = new URL('../static/js/astra_vrm_poses.mjs', import.meta.url).href;
const pathSource = (await readFile(new URL('../static/js/astra_vrm_pose_paths.mjs', import.meta.url), 'utf8'))
  .replace('"/static/js/astra_vrm_poses.mjs"', JSON.stringify(poseUrl));
const { POSES } = await import(poseUrl);
const { pathDuration, sampleEnterPath, stageTimings } = await import(
  `data:text/javascript;base64,${Buffer.from(pathSource).toString('base64')}`);

for (const fromId of ['sit', 'lay', 'sleep', 'kneel']) {
  for (const targetId of ['highFive', 'fistBump']) {
    test(`${fromId} to ${targetId} keeps the native get-up route before the gesture`, () => {
      const from = { ...POSES[fromId], rootZ: POSES[fromId].rootZ ?? 0 };
      const control = stageTimings('idle', fromId);
      const actual = stageTimings(targetId, fromId);
      assert.deepEqual(actual, control);
      assert.ok(actual.length > 3, 'getting up has intermediate body stages');
      assert.equal(pathDuration(fromId, targetId), pathDuration(fromId, 'offer'));
      for (const u of [0, 0.05, 0.15, 0.3, 0.5, 0.65]) {
        const gesture = sampleEnterPath(targetId, u, from, fromId);
        const standing = sampleEnterPath('idle', u, from, fromId);
        assert.equal(gesture.stage, standing.stage);
        assert.equal(gesture.rootY, standing.rootY);
        assert.equal(gesture.rootPitch, standing.rootPitch);
        assert.equal(gesture.rootZ, standing.rootZ);
        assert.ok(Number.isFinite(gesture.rootY));
      }
      const end = sampleEnterPath(targetId, 1, from, fromId);
      for (const [bone, angles] of Object.entries(POSES[targetId].bones)) {
        for (const axis of ['x', 'y', 'z']) {
          assert.ok(Math.abs(end.bones[bone][axis] - (angles[axis] ?? 0)) < 1e-12,
            `${bone}.${axis} reaches the authored gesture target`);
        }
      }
      assert.equal(end.rootY, POSES[targetId].rootY);
      assert.equal(end.rootPitch, POSES[targetId].rootPitch);
      assert.equal(end.rootZ, POSES[targetId].rootZ ?? 0);
    });
  }
}
