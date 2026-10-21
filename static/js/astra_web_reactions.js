/* ASTRA_WEB_REACTIONS (Wren, 21 Oct 2026; Jasper asked 14:12 BST): emoji reactions in her browser chat.
 *
 * Does nothing unless a message arrives with an id, and the server only sends ids when the switch is on, so with
 * ASTRA_WEB_REACTIONS=0 the page behaves exactly as before. Everything shown is set with textContent: an emoji,
 * a name or an error is never markup. No timers: updates arrive as 'reaction' events on the page's existing
 * /stream, and the POST's own answer repaints at once.
 */
(function (root) {
    'use strict';
    var PALETTE = ['\u2764\uFE0F', '\uD83D\uDE02', '\uD83D\uDC4D', '\uD83D\uDD25', '\uD83D\uDE2E', '\uD83D\uDE22', '\uD83D\uDC4E', '\uD83C\uDF89'];
    var MID = /^m[0-9a-f]{10}$/;
    var byMid = {};

    function docOf(el) { return (el && el.ownerDocument) || root.document; }
    function mk(doc, tag, cls, text) {
        var e = doc.createElement(tag);
        if (cls) e.className = cls;
        if (text !== undefined && text !== null) e.textContent = String(text);
        return e;
    }
    function clear(el) { while (el.firstChild) el.removeChild(el.firstChild); }

    function note(div, text) {
        var row = div._reactRow; if (!row) return;
        var n = mk(docOf(div), 'span', 'react-note', text);
        row.appendChild(n);
        if (root.setTimeout) root.setTimeout(function () { if (n.parentNode) n.parentNode.removeChild(n); }, 4000);
    }

    function send(div, emoji, remove) {
        var mid = div._reactMid; emoji = String(emoji || '').trim();
        if (!mid || !emoji || !root.fetch) return null;
        return root.fetch('/api/react', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ message_id: mid, emoji: emoji, remove: !!remove })
        }).then(function (r) { return r.json(); }).then(function (d) {
            if (d && d.reactions) paint(div, d.reactions);
            if (d && d.ok === false && d.error) note(div, d.error);
            return d;
        }).catch(function () { note(div, 'could not reach her'); });
    }

    function paint(div, reactions) {
        var row = div._reactRow; if (!row) return;
        var doc = docOf(div);
        clear(row);
        (reactions || []).forEach(function (c) {
            if (!c || !c.emoji) return;
            var n = Number(c.count) || 1;
            var chip = mk(doc, 'button', 'react-chip' + (c.mine ? ' mine' : ''), String(c.emoji) + (n > 1 ? ' ' + n : ''));
            chip.type = 'button';
            var by = (c.by || []).map(String).join(', ');
            chip.title = c.mine ? (by + ' \u2014 click to take yours back') : (by + ' \u2014 click to add yours');
            chip.addEventListener('click', function () { send(div, c.emoji, !!c.mine); });
            row.appendChild(chip);
        });
    }

    function closePicker(div) {
        if (div._reactPick && div._reactPick.parentNode) div._reactPick.parentNode.removeChild(div._reactPick);
        div._reactPick = null;
    }

    function openPicker(div) {
        if (div._reactPick) { closePicker(div); return; }
        var doc = docOf(div);
        var pick = mk(doc, 'span', 'react-pick');
        PALETTE.forEach(function (e) {
            var b = mk(doc, 'button', 'react-opt', e); b.type = 'button';
            b.addEventListener('click', function () { closePicker(div); send(div, e, false); });
            pick.appendChild(b);
        });
        var inp = mk(doc, 'input', 'react-any'); inp.type = 'text'; inp.maxLength = 16; inp.placeholder = 'any emoji';
        var go = mk(doc, 'button', 'react-opt', '+'); go.type = 'button'; go.title = 'Add this emoji';
        function addAny() { var v = String(inp.value || '').trim(); if (!v) return; closePicker(div); send(div, v, false); }
        go.addEventListener('click', addAny);
        inp.addEventListener('keydown', function (ev) {
            if (ev && ev.key === 'Enter') { if (ev.preventDefault) ev.preventDefault(); addAny(); }
            if (ev && ev.key === 'Escape') closePicker(div);
        });
        pick.appendChild(inp); pick.appendChild(go);
        div._reactPick = pick;
        div.appendChild(pick);
        try { inp.focus(); } catch (e) { /* not focusable here */ }
    }

    function attach(div, mid, reactions) {
        mid = String(mid || '');
        if (!div || !MID.test(mid)) return false;
        var doc = docOf(div);
        div._reactMid = mid;
        try { div.setAttribute('data-mid', mid); } catch (e) { /* fine */ }
        var row = mk(doc, 'div', 'msg-reacts');
        div._reactRow = row;
        div.appendChild(row);
        var meta = div.querySelector ? div.querySelector('.msg-meta') : null;
        var btn = mk(doc, 'button', 'act-btn react-btn', '\u263A+'); btn.type = 'button';
        btn.title = 'React with an emoji';
        btn.addEventListener('click', function () { openPicker(div); });
        var acts = meta && meta.querySelector ? meta.querySelector('.msg-acts') : null;
        (acts || meta || div).appendChild(btn);
        byMid[mid] = div;
        paint(div, reactions || []);
        return true;
    }

    function update(mid, reactions) {
        mid = String(mid || '');
        if (!MID.test(mid)) return false;
        var div = byMid[mid];
        if (!div) return false;
        paint(div, reactions || []);
        return true;
    }

    var api = { attach: attach, update: update, paint: paint, openPicker: openPicker, PALETTE: PALETTE, _byMid: byMid };
    root.AstraWebReact = api;
    if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
