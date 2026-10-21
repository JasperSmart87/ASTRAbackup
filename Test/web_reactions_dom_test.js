// ASTRA_WEB_REACTIONS (Wren, 21 Oct 2026): static/js/astra_web_reactions.js against a tiny fake DOM. Run: node <this>
'use strict';
const assert = require('assert');
const path = require('path');

class El {
  constructor(doc, tag) { this.ownerDocument = doc; this.tagName = tag.toUpperCase(); this.childNodes = []; this.parentNode = null;
    this._text = ''; this.className = ''; this.attrs = {}; this.handlers = {}; this.value = ''; }
  get firstChild() { return this.childNodes[0] || null; }
  appendChild(c) { if (c.parentNode) c.parentNode.removeChild(c); c.parentNode = this; this.childNodes.push(c); return c; }
  removeChild(c) { const i = this.childNodes.indexOf(c); if (i >= 0) { this.childNodes.splice(i, 1); c.parentNode = null; } return c; }
  set textContent(v) { this.childNodes = []; this._text = String(v); }
  get textContent() { return this._text + this.childNodes.map(c => c.textContent).join(''); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(t, f) { (this.handlers[t] = this.handlers[t] || []).push(f); }
  click() { (this.handlers.click || []).forEach(f => f({})); }
  key(k) { (this.handlers.keydown || []).forEach(f => f({ key: k, preventDefault() {} })); }
  focus() {}
  all() { return this.childNodes.reduce((a, c) => a.concat([c], c.all()), []); }
  querySelector(sel) { const cls = sel.replace(/^\./, ''); return this.all().find(e => e.className.split(' ').includes(cls)) || null; }
  querySelectorAll(sel) { const cls = sel.replace(/^\./, ''); return this.all().filter(e => e.className.split(' ').includes(cls)); }
}
const doc = { createElement: t => new El(doc, t) };
const calls = [];
let reply = { ok: true, reactions: [] };
global.window = { document: doc, fetch: (url, opt) => { calls.push([url, JSON.parse(opt.body)]); return Promise.resolve({ json: () => Promise.resolve(reply) }); },
                  setTimeout: () => 0 };
const R = require(path.join(__dirname, '..', 'static', 'js', 'astra_web_reactions.js'));
assert.strictEqual(window.AstraWebReact, R);

function bubble() { const d = doc.createElement('div'); d.className = 'msg astra'; const meta = doc.createElement('div'); meta.className = 'msg-meta';
  const acts = doc.createElement('span'); acts.className = 'msg-acts'; meta.appendChild(acts); d.appendChild(meta); return d; }

(async () => {
  // only a real id gets anything
  const plain = bubble();
  for (const bad of ['', 'x', 'm123', '"]<b>', 'm0123456789z']) assert.strictEqual(R.attach(plain, bad, []), false, bad);
  assert.strictEqual(plain.querySelector('.msg-reacts'), null);
  assert.strictEqual(R.update('"]; alert(1)', []), false);

  const d = bubble(); const MID = 'm0123456789';
  assert.strictEqual(R.attach(d, MID, [{ emoji: '\u2764\ufe0f', count: 2, by: ['Jasper', 'Astra'], mine: true }]), true);
  assert.strictEqual(d.attrs['data-mid'], MID);
  const btn = d.querySelector('.react-btn'); assert.ok(btn && btn.parentNode.className === 'msg-acts');
  let chips = d.querySelectorAll('.react-chip');
  assert.strictEqual(chips.length, 1); assert.strictEqual(chips[0].textContent, '\u2764\ufe0f 2');
  assert.ok(chips[0].className.includes('mine')); assert.ok(chips[0].title.startsWith('Jasper, Astra'));

  // escaping: hostile emoji / names stay text, no element is ever made from them
  const evil = '<img src=x onerror=alert(1)>';
  R.update(MID, [{ emoji: evil, count: 1, by: ['<b>me</b>'], mine: false }]);
  chips = d.querySelectorAll('.react-chip');
  assert.strictEqual(chips[0].textContent, evil); assert.ok(chips[0].title.includes('<b>me</b>'));
  assert.ok(d.all().every(e => ['DIV', 'SPAN', 'BUTTON', 'INPUT'].includes(e.tagName)));

  // clicking someone else's chip adds mine; clicking mine takes it back
  chips[0].click(); assert.deepStrictEqual(calls.pop(), ['/api/react', { message_id: MID, emoji: evil, remove: false }]);
  R.update(MID, [{ emoji: '\uD83D\uDC4D', count: 1, by: ['Jasper'], mine: true }]);
  d.querySelector('.react-chip').click();
  assert.deepStrictEqual(calls.pop()[1], { message_id: MID, emoji: '\uD83D\uDC4D', remove: true });

  // the picker: palette, then any emoji, then Escape
  btn.click(); let pick = d.querySelector('.react-pick'); assert.ok(pick);
  const opts = pick.querySelectorAll('.react-opt'); assert.strictEqual(opts.length, R.PALETTE.length + 1);
  reply = { ok: true, reactions: [{ emoji: '\uD83D\uDE02', count: 1, by: ['Jasper'], mine: true }] };
  opts[1].click();
  assert.strictEqual(d.querySelector('.react-pick'), null);
  assert.deepStrictEqual(calls.pop()[1], { message_id: MID, emoji: '\uD83D\uDE02', remove: false });
  await new Promise(r => setImmediate(r)); await new Promise(r => setImmediate(r));
  assert.strictEqual(d.querySelector('.react-chip').textContent, '\uD83D\uDE02');   // repainted from the POST's answer
  btn.click(); pick = d.querySelector('.react-pick'); const inp = pick.querySelector('.react-any');
  inp.value = '  \uD83E\uDD84  '; inp.key('Enter');
  assert.deepStrictEqual(calls.pop()[1], { message_id: MID, emoji: '\uD83E\uDD84', remove: false });
  btn.click(); d.querySelector('.react-any').key('Escape'); assert.strictEqual(d.querySelector('.react-pick'), null);
  btn.click(); d.querySelector('.react-any').value = '   '; d.querySelector('.react-any').key('Enter');
  assert.strictEqual(calls.length, 0);                                          // nothing typed: nothing sent

  // a refusal shows as a short note, as text
  reply = { ok: false, error: '<i>60 reactions an hour is the limit</i>', reactions: [] };
  R.update(MID, [{ emoji: '\uD83D\uDC4D', count: 1, by: ['Astra'], mine: false }]);
  d.querySelector('.react-chip').click(); calls.pop();
  await new Promise(r => setImmediate(r)); await new Promise(r => setImmediate(r));
  const n = d.querySelector('.react-note'); assert.ok(n && n.textContent === '<i>60 reactions an hour is the limit</i>');
  console.log('ALL OK');
})().catch(e => { console.error(e); process.exit(1); });
