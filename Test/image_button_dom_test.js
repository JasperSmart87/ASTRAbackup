// ASTRA_WEB_IMAGE_BUTTON (Wren, 21 Oct 2026): static/js/astra_image_button.js against a tiny fake DOM. Run: node <this>
'use strict';
const assert = require('assert');
const path = require('path');

class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentNode = null; this._text = '';
    this.className = ''; this.attrs = {}; this.handlers = {}; this.value = ''; this.disabled = false; this.id = '';
    const self = this; this.classList = { toggle(c) { const s = new Set(self.className.split(' ').filter(Boolean));
      s.has(c) ? s.delete(c) : s.add(c); self.className = [...s].join(' '); }, contains(c) { return self.className.split(' ').includes(c); } }; }
  appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c; }
  insertBefore(c, ref) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; const i = this.childNodes.indexOf(ref);
    this.childNodes.splice(i < 0 ? this.childNodes.length : i, 0, c); return c; }
  removeChild(c) { const i = this.childNodes.indexOf(c); if (i >= 0) { this.childNodes.splice(i, 1); c.parentNode = null; } return c; }
  set textContent(v) { this.childNodes = []; this._text = String(v); }
  get textContent() { return this._text + this.childNodes.map(c => c.textContent).join(''); }
  get innerHTML() { throw new Error('innerHTML must not be used'); }
  set innerHTML(v) { throw new Error('innerHTML must not be used'); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  click() { (this.handlers.click || []).forEach(f => f({})); }
  focus() {}
  all() { return this.childNodes.reduce((a, c) => a.concat([c], c.all ? c.all() : []), []); }
}
class Text { constructor(t) { this.textContent = String(t); } }
const body = new El('body'), head = new El('head');
const main = new El('div'), chat = new El('div'), thinking = new El('div'), area = new El('div');
chat.id = 'chat-box'; thinking.id = 'thinking-indicator'; area.className = 'input-area';
chat.appendChild(thinking); main.appendChild(chat); main.appendChild(area); body.appendChild(main);
const doc = { readyState: 'complete', head, body,
  createElement: t => new El(t), createTextNode: t => new Text(t),
  getElementById: id => [body, ...body.all()].find(e => e.id === id) || null,
  querySelector: sel => [body, ...body.all()].find(e => sel.startsWith('.') && (e.className || '').split(' ').includes(sel.slice(1))) || null,
  addEventListener() {} };
const calls = [];
let status = { code: 404, body: { ok: false } }, reply = { code: 202, body: { ok: true, id: 'iabc', state: 'queued' } };
global.document = doc;
global.window = global;
global.fetch = (url, opt) => { calls.push([url, opt ? JSON.parse(opt.body) : null]);
  const r = url === '/api/image_status' ? status : reply;
  return Promise.resolve({ ok: r.code < 300, status: r.code, json: () => Promise.resolve(r.body) }); };
const tick = () => new Promise(r => setTimeout(r, 0));
const file = path.join(__dirname, '..', 'static', 'js', 'astra_image_button.js');

(async () => {
  // switch off: status 404 -> nothing drawn
  require(file); await tick(); await tick();
  assert.strictEqual(window.AstraImageButton.mounted, false);
  assert.strictEqual(doc.getElementById('image-btn'), null);
  assert.deepStrictEqual(calls.map(c => c[0]), ['/api/image_status']);

  // switch on
  delete require.cache[require.resolve(file)]; calls.length = 0;
  status = { code: 200, body: { ok: true, on: true, busy: false } };
  require(file); await tick(); await tick();
  const B = window.AstraImageButton;
  assert.strictEqual(B.mounted, true);
  const btn = doc.getElementById('image-btn'), row = doc.getElementById('image-row');
  const box = doc.getElementById('image-prompt'), go = doc.getElementById('image-send'), line = doc.getElementById('image-status');
  assert(btn && row && box && go && line);
  assert.strictEqual(btn.parentNode, area); assert.strictEqual(row.parentNode, main);
  btn.click(); assert(row.classList.contains('open'));

  // empty / too long never reach the server
  box.value = '   '; go.click(); assert.strictEqual(calls.length, 1); assert(/empty/.test(line.textContent));
  box.value = 'x'.repeat(601); go.click(); assert.strictEqual(calls.length, 1); assert(/limit is 600/.test(line.textContent));

  // a real one
  box.value = '  a red fox <img src=x onerror=alert(1)>  '; go.click(); await tick(); await tick();
  assert.deepStrictEqual(calls[1], ['/api/image_request', { prompt: 'a red fox <img src=x onerror=alert(1)>' }]);
  assert.strictEqual(go.disabled, true); assert.strictEqual(box.value, '');
  B.update({ id: 'iother', state: 'failed', text: 'not mine' }); assert.strictEqual(go.disabled, true);   // another id ignored
  B.update({ id: 'iabc', state: 'waiting', text: 'She is finishing a turn first.' }); assert(/Waiting/.test(line.textContent));
  B.update({ id: 'iabc', state: 'making', text: '' }); assert(/Making an image/.test(line.textContent));
  const before = chat.childNodes.length;
  B.update({ id: 'iabc', state: 'done', text: 'Made.', url: '/api/image_file/jasper_1_2_0_ab.png',
             path: 'C:\\x\\jasper_1_2_0_ab.png', prompt: 'a red fox <img src=x onerror=alert(1)>' });
  assert.strictEqual(chat.childNodes.length, before + 1);
  const msg = chat.childNodes[chat.childNodes.length - 2];               // inserted before the thinking indicator
  assert.strictEqual(chat.childNodes[chat.childNodes.length - 1], thinking);
  assert(msg.className.includes('msg system'));
  const img = msg.all().find(e => e.tagName === 'IMG');
  assert.strictEqual(img.src, '/api/image_file/jasper_1_2_0_ab.png');
  assert(msg.textContent.includes('a red fox <img src=x onerror=alert(1)>'));   // text, never markup
  assert(msg.textContent.includes('C:\\x\\jasper_1_2_0_ab.png'));
  assert.strictEqual(go.disabled, false); assert(/Done/.test(line.textContent));

  // a done event with a bad url draws no image
  B.update({ state: 'done', url: 'javascript:alert(1)', prompt: 'p', path: 'q' });
  const last = chat.childNodes[chat.childNodes.length - 2];
  assert.strictEqual(last.all().find(e => e.tagName === 'IMG'), undefined);

  // server refusal shows its reason and frees the button
  reply = { code: 409, body: { ok: false, error: 'An image is already being made.' } };
  box.value = 'two'; go.click(); await tick(); await tick();
  assert(/already being made/.test(line.textContent)); assert.strictEqual(go.disabled, false);
  console.log('image_button_dom_test: ok');
})().catch(e => { console.error(e); process.exit(1); });
