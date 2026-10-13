import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import {createBodyViewActivity} from '../static/js/astra_view_lifecycle.mjs';
import {bindWorldStore} from '../static/js/astra_world_store.mjs';

function surfaceFixture(rectangles = 1) {
  const handlers = new Map();
  const attributes = new Map();
  const parent = {};
  const surface = {location: {origin: 'http://localhost:8766'}, parent,
    frameElement: {getClientRects: () => Array(rectangles).fill({})},
    // Browser tab visibility must not replace dashboard pane visibility.
    document: {hidden: true, documentElement: {setAttribute(name, value) { attributes.set(name, value); }}},
    addEventListener(type, handler) {
      if (!handlers.has(type)) handlers.set(type, []);
      handlers.get(type).push(handler);
    }};
  return {surface, attributes, setRectangles: count => { rectangles = count; },
    dispatch(type, event = {}) { for (const handler of handlers.get(type) || []) handler(event); },
    activity(active, source = parent, origin = surface.location.origin) {
      this.dispatch('message', {source, origin, data: {type: 'astra-view-activity', active}});
    }};
}

test('hidden embedding geometry prevents startup publication before a parent message', () => {
  const fixture = surfaceFixture(0);
  const activity = createBodyViewActivity(fixture.surface);
  assert.equal(activity.isActive(), false);
  assert.equal(fixture.attributes.get('data-vessel-active'), 'false');
  fixture.activity(true);
  assert.equal(activity.isActive(), false);
  fixture.setRectangles(1);
  assert.equal(activity.isActive(), true);
  assert.equal(fixture.attributes.get('data-vessel-active'), 'true');
});

test('only the same-origin embedding parent selects body activity', () => {
  const fixture = surfaceFixture();
  const activity = createBodyViewActivity(fixture.surface);
  fixture.activity(false);
  assert.equal(activity.isActive(), false);
  fixture.activity(true, {});
  assert.equal(activity.isActive(), false);
  fixture.activity(true, fixture.surface.parent, 'http://another.example');
  assert.equal(activity.isActive(), false);
  fixture.activity('true');
  assert.equal(activity.isActive(), false);
  fixture.activity(true);
  assert.equal(activity.isActive(), true);
});

test('selected panes remain active in background tabs and top-level vessels still work', () => {
  const fixture = surfaceFixture();
  assert.equal(createBodyViewActivity(fixture.surface).isActive(), true);
  fixture.surface.frameElement = null;
  assert.equal(createBodyViewActivity(fixture.surface).isActive(), true);
});

test('pagehide stops publication and pageshow can restore a selected pane', () => {
  const fixture = surfaceFixture();
  const activity = createBodyViewActivity(fixture.surface);
  fixture.dispatch('pagehide');
  assert.equal(activity.isActive(), false);
  fixture.dispatch('pageshow');
  assert.equal(activity.isActive(), true);
});

const dashboard = await readFile(new URL('../templates/index.html', import.meta.url), 'utf8');
const renderer = await readFile(new URL('../static/js/astra_vessel_glb.mjs', import.meta.url), 'utf8');
test('boot handover storage exists before the first awaited model load', () => {
  const declared = renderer.indexOf('let _wakingLine = "";');
  assert.ok(declared >= 0);
  assert.ok(declared < renderer.indexOf('await loadModel(modelKind);'));
});
test('native Discord voice status and Stop use only the local voice API', async () => {
  const elements = new Map([['discord-voice-status', {textContent: ''}], ['discord-voice-stop', {disabled: false}]]);
  const requests = [];
  let voice = {running: false, phase: 'offline'};
  const context = vm.createContext({
    document: {getElementById: id => elements.get(id)},
    setTimeout() {},
    fetch: async (url, options) => {
      requests.push({url, options});
      return {ok: true, json: async () => url.endsWith('/status') ? voice : {queued: true}};
    },
  });
  vm.runInContext(sourceBetween(dashboard, '        async function refreshDiscordVoice(){', '        async function refreshDiscord(){'), context);
  await vm.runInContext('refreshDiscordVoice()', context);
  assert.equal(elements.get('discord-voice-status').textContent, 'voice offline');
  assert.equal(elements.get('discord-voice-stop').disabled, true);
  voice = {running: true, phase: 'listening', channel: '<room>', connected: true, listening: true};
  await vm.runInContext('refreshDiscordVoice()', context);
  assert.equal(elements.get('discord-voice-stop').disabled, false);
  assert.match(elements.get('discord-voice-status').textContent, /<room>.*connected.*listening/);
  await vm.runInContext('stopDiscordVoice()', context);
  assert.equal(requests.at(-1).url, '/api/discord/voice/stop');
  assert.equal(requests.at(-1).options.method, 'POST');
  assert.equal(elements.get('discord-voice-stop').disabled, true);
  assert.equal(elements.get('discord-voice-status').textContent, 'voice stop requested');
});
function sourceBetween(source, start, end) {
  const at = source.indexOf(start);
  assert.ok(at >= 0, `Missing actual source start ${start}`);
  const to = source.indexOf(end, at + start.length);
  assert.ok(to > at, `Missing actual source end ${end}`);
  return source.slice(at, to);
}

test('the actual dashboard navigation and iframe load synchronize one selected view', () => {
  const messages = new Map();
  const handlers = new Map();
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      id, src: id === 'vessel-frame' ? '/vessel' : '', dataset: {src: '/vessel'},
      classList: {add() {}, remove() {}},
      contentWindow: {postMessage(data, origin) {
        messages.set(id, [...(messages.get(id) || []), {data, origin}]);
      }},
      addEventListener(type, handler) { handlers.set(`${id}:${type}`, handler); },
    });
    return elements.get(id);
  }
  const context = vm.createContext({currentPage: 'console',
    window: {location: {origin: 'http://localhost:8766'}},
    document: {getElementById: element, querySelectorAll: () => []},
    pushMoodToVessel() {}, loadWhispers() {}, loadDreams() {}, loadTrials() {}, loadQuestions() {},
    loadDebugStats() {}, loadDebugConfig() {}, syncPauseBtn() {}});
  vm.runInContext(sourceBetween(dashboard, '        function syncVesselViews(){', '        function updateClock()'), context);
  vm.runInContext(sourceBetween(dashboard, '        function showPage(name){', '        // Ask her.'), context);
  const last = id => messages.get(id).at(-1).data.active;
  assert.equal(last('astra-portrait-frame'), true);
  assert.equal(last('vessel-frame'), false);
  vm.runInContext("showPage('vessel')", context);
  assert.equal(element('vessel-frame').src, '/vessel');
  assert.equal(last('astra-portrait-frame'), false);
  assert.equal(last('vessel-frame'), true);
  handlers.get('astra-portrait-frame:load')();
  assert.equal(last('astra-portrait-frame'), false);
  vm.runInContext("showPage('subconscious')", context);
  assert.equal(last('astra-portrait-frame'), false);
  assert.equal(last('vessel-frame'), false);
  vm.runInContext("showPage('console')", context);
  assert.equal(last('astra-portrait-frame'), true);
  assert.equal(last('vessel-frame'), false);
});

test('actual renderer reporting entrypoints and both clocks do no hidden-pane work', async () => {
  let scheduled = 0, elapsedDiscarded = 0;
  const context = vm.createContext({
    viewActivity: {isActive: () => false},
    clock: {getDelta() { elapsedDiscarded++; return 1; }},
    performance: {now: () => 900},
    requestAnimationFrame() { scheduled++; },
    fetch() { throw new Error('Hidden pane attempted network publication'); },
    _lastTickAt: 0, _lastStepAt: 0,
  });
  const definitions = [
    ['  function worldBodyReport() {', '  if (worldBall) bindWorldStore'],
    ['  function reportInteroception(force) {', '  /* Live sight feed.'],
    ['  function reportSees() {', '  function _paintSeesHud()'],
    ['  function _sendMirror() {', '  /* THE TIME OF DAY,'],
    ['  function tick() {', '  setMood(moodState);'],
    ['  async function pollDailyPresence() {', '  pollDailyPresence();'],
    ['  function pollState() {', '  pollState();'],
  ];
  for (const [start, end] of definitions) vm.runInContext(sourceBetween(renderer, start, end), context);
  assert.equal(vm.runInContext('worldBodyReport()', context), null);
  vm.runInContext('reportInteroception(true); reportSees(); _sendMirror(); pollState(); tick();', context);
  await vm.runInContext('pollDailyPresence()', context);
  const watchdog = sourceBetween(renderer, '  setInterval(() => {\n    try {', '  }, 2000);');
  vm.runInContext(watchdog.replace('  setInterval(() => {', '(() => {') + '})()', context);
  assert.equal(scheduled, 1);
  assert.equal(elapsedDiscarded, 2);
  assert.equal(context._lastTickAt, 900);
  assert.equal(context._lastStepAt, 900);
});

test('actual world synchronizer receives no hidden body and resumes measured publication', async () => {
  const original = {window: globalThis.window, fetch: globalThis.fetch,
    setInterval: globalThis.setInterval, clearInterval: globalThis.clearInterval};
  const calls = [];
  let timer;
  let active = false;
  try {
    globalThis.window = {addEventListener() {}};
    globalThis.setInterval = callback => { timer = callback; return 1; };
    globalThis.clearInterval = () => {};
    globalThis.fetch = async (url, options) => {
      calls.push({url, options});
      return {ok: true, json: async () => ({objects: []})};
    };
    bindWorldStore({}, () => active ? {publisher: {id: 'visible-room'}, position: [1, 2]} : null);
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(calls.map(call => call.url), ['/api/world']);
    active = true;
    await timer();
    assert.deepEqual(calls.map(call => call.url), ['/api/world', '/api/world', '/api/world/body']);
    assert.equal(JSON.parse(calls.at(-1).options.body).publisher.id, 'visible-room');
    active = false;
    await timer();
    assert.equal(calls.filter(call => call.url === '/api/world/body').length, 1);
  } finally {
    Object.assign(globalThis, original);
  }
});
