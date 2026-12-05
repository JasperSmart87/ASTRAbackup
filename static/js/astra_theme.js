/* Astra UI theme helper, build 78 (ASTRA_UI_THEME=1 only; the server adds this tag only then).
 * Look only. It never POSTs, never removes or re-wires an element, and never changes
 * what Astra said. What it does:
 *   1. Chat bubbles: reads the speaker name the page already prints in each bubble's
 *      meta line and sets data-who="jasper" | "wren" | "other" so the theme can colour them.
 *      A user bubble with no name is Jasper's, and gets that label.
 *   2. Lines the page posts as hers but she did not say (bracketed system notices) get
 *      the class astra-notice; "[SYSTEM ERROR]: Backend unreachable." is shown in plain
 *      words, keeps the original text in data-raw and title, and raises a toast.
 *   3. The body-page rail / room log (#vessel-chat-log): the same notice treatment,
 *      and speaker names/colours. The page's own script only writes "You" / "Astra" and
 *      drops the speaker field, so a GET of /state (the same record the log already
 *      loaded) is used to put the names back. Typed lines with no speaker are Jasper's.
 *      No toast in the narrow rail iframe.
 *   4. Satellite pages: the loose "← Astra · People" links at the top are wrapped in one
 *      consistent crumb bar (same links, same order, nothing dropped).
 */
(function () {
  "use strict";
  var root = document.documentElement;
  var me = document.currentScript;
  var page = (me && me.getAttribute("data-astra-page")) || root.getAttribute("data-astra-page") || "other";
  if (!root.classList.contains("astra-theme")) root.classList.add("astra-theme");
  if (!root.hasAttribute("data-astra-page")) root.setAttribute("data-astra-page", page);

  var NOTICE = /^\[(SYSTEM ERROR|she has been asked|could not ask her|shutting down|she is down|dream cycle crashed|chose sleep)/i;
  var BACKEND_DOWN = /^\[SYSTEM ERROR\]:?\s*Backend unreachable\.?$/i;
  var PLAIN_DOWN = "Couldn\u2019t reach Astra. She may be offline or restarting, so this message may not have arrived.";
  var loadedAt = Date.now();

  /* ---- toasts ---- */
  var host = null;
  function toast(title, body, kind) {
    if (!document.body) return;
    if (!host) {
      host = document.createElement("div");
      host.className = "astra-toasts";
      host.setAttribute("role", "status");
      host.setAttribute("aria-live", "polite");
      document.body.appendChild(host);
    }
    var t = document.createElement("div");
    t.className = "astra-toast" + (kind ? " is-" + kind : "");
    var txt = document.createElement("div");
    var s = document.createElement("strong"); s.textContent = title; txt.appendChild(s);
    if (body) { var sp = document.createElement("span"); sp.textContent = body; txt.appendChild(sp); }
    var x = document.createElement("button"); x.type = "button"; x.setAttribute("aria-label", "Dismiss"); x.textContent = "\u00D7";
    function close() { t.classList.add("leaving"); setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 200); }
    x.addEventListener("click", close);
    t.appendChild(txt); t.appendChild(x); host.appendChild(t);
    setTimeout(close, 8000);
    while (host.children.length > 3) host.removeChild(host.firstChild);
  }
  window.AstraTheme = { toast: toast, version: "78" };

  /* ---- chat bubbles ---- */
  function whoFrom(name) {
    var n = (name || "").trim().toLowerCase();
    if (!n || n === "jasper" || n === "you" || n === "jaspie") return "jasper";
    if (n === "wren" || n.indexOf("wren ") === 0) return "wren";
    return "other";
  }
  function dressUser(msg) {
    var meta = msg.querySelector(".msg-meta");
    var existing = meta && meta.querySelector(".astra-who");
    var name = existing ? existing.textContent.trim() : "";
    if (!name && meta && meta.firstChild && meta.firstChild.nodeType === 3) {
      var raw = meta.firstChild.nodeValue || "";
      name = raw.indexOf(" \u00B7 ") > 0 ? raw.split(" \u00B7 ")[0] : "";
    }
    var who = whoFrom(name);
    if (msg.getAttribute("data-who") !== who) msg.setAttribute("data-who", who);
    var label = name || (who === "jasper" ? "Jasper" : "");
    if (meta && label && !meta.querySelector(".astra-who") && meta.firstChild && meta.firstChild.nodeType === 3) {
      var rest = name ? meta.firstChild.nodeValue.slice(name.length) : (" \u00B7 " + meta.firstChild.nodeValue);
      var span = document.createElement("span"); span.className = "astra-who"; span.textContent = label;
      meta.firstChild.nodeValue = rest;
      meta.insertBefore(span, meta.firstChild);
    }
  }
  function dressAstra(msg) {
    if (msg.id === "thinking-indicator" || msg.hasAttribute("data-astra-dressed")) return;
    var inner = msg.querySelector(".msg-inner");
    if (!inner) return;
    var label = inner.querySelector("strong");
    var text = (inner.textContent || "").replace(label ? label.textContent : "", "").trim();
    msg.setAttribute("data-astra-dressed", "1");
    if (!NOTICE.test(text)) return;
    msg.classList.add("astra-notice");
    if (BACKEND_DOWN.test(text)) {
      msg.classList.add("is-error");
      inner.setAttribute("data-raw", text);
      inner.title = text;
      for (var i = inner.childNodes.length - 1; i >= 0; i--) {
        var c = inner.childNodes[i];
        if (c !== label) inner.removeChild(c);
      }
      inner.appendChild(document.createTextNode(PLAIN_DOWN));
      if (Date.now() - loadedAt > 4000) toast("Can\u2019t reach Astra", "She may be offline or restarting. Try again in a moment.", "error");
    }
  }
  function dress(node) {
    if (!node || node.nodeType !== 1 || !node.classList.contains("msg")) return;
    if (node.classList.contains("user")) dressUser(node);
    else if (node.classList.contains("astra")) dressAstra(node);
    labelActs(node);
  }
  function watchChat() {
    var box = document.getElementById("chat-box");
    if (!box) return;
    Array.prototype.forEach.call(box.querySelectorAll(".msg"), dress);
    new MutationObserver(function (muts) {
      muts.forEach(function (m) {
        Array.prototype.forEach.call(m.addedNodes, dress);
        if (m.type === "childList" && m.target && m.target.classList && m.target.classList.contains("msg-meta")) {
          var msg = m.target.closest(".msg.user"); if (msg) dressUser(msg);
        }
      });
    }).observe(box, { childList: true, subtree: true });
  }

  /* ---- Navigation (§8): one grouping on every page --------------------------------
     Talk: Chat, Body.  Her world: People, Memory library, Interests, Activities, Making (+ Paint, Play, Discord).
     Mind: Mind, Glass Mind, Subconscious, Self-improvement, Paper, Rules, Mirror.  Tools: Research, Watch, Debug.
     On the dashboard the existing buttons are MOVED (not cloned) into the group menus, so every id and every
     handler stays exactly as it was. Elsewhere the same menus are made from plain links. */
  if (!me) me = document.querySelector('script[data-astra-theme][data-astra-page]');
  var routesAttr = me ? me.getAttribute("data-astra-routes") : null;
  var ROUTES = (routesAttr === null || routesAttr === undefined) ? null : routesAttr.split(",");
  function has(route) { return !route || ROUTES === null || ROUTES.indexOf(route) >= 0; }
  function mk(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function L(key, label, href, route, sel) { return { kind: "link", key: key, label: label, href: href, route: route, sel: sel }; }
  function T(key, label, tab, sel) { return { kind: "tab", key: key, label: label, href: "/#" + tab, sel: sel }; }
  function P(key, label, sel) { return { kind: "proxy", key: key, label: label, href: "/#" + key, sel: sel }; }
  function S(sel) { return { kind: "shell", sel: sel }; }
  var GROUPS = [
    { id: "world", label: "Her world", sections: [
      { items: [L("people", "People", "/people", "/people", 'a[href="/people"]'),
                L("memories", "Memory library", "/memories", "/memories", 'a[href="/memories"]'),
                L("life", "Interests", "/life", "/life"),
                L("activities", "Activities", "/activities", "/activities", 'a[href="/activities"]'),
                L("making", "Making", "/making", "/making")] },
      { title: "Together", items: [S("#paint-btn"), S("#game-btn"), S("#discord-btn")] }] },
    { id: "mind", label: "Mind", sections: [
      { title: "Inner life", items: [T("mind", "Mind", "mind", "#nav-mind"), T("glass", "Glass Mind", "glass", "#nav-glass"),
                                      T("subconscious", "Subconscious", "subconscious", "#nav-subconscious"),
                                      T("improvement", "Self-improvement", "improvement", "#nav-improvement")] },
      { title: "How she thinks", items: [T("paper", "Paper", "paper", "#nav-paper"),
                                         L("rules", "Rules", "/rules", "/rules"),
                                         L("mirror", "Mirror", "/omega/mirror.html", "/omega/mirror.html")] }] },
    { id: "tools", label: "Tools", sections: [
      { items: [P("research", "Research", "#research-btn"), P("watch", "Watch", "#watch-btn"), T("debug", "Debug", "debug", "#nav-debug")] }] }
  ];
  var PAGE_KEY = { people: "people", memories: "memories", life: "life", activities: "activities", making: "making",
                   rules: "rules", mirror: "mirror", paper: "paper", glassmind: "glass", vessel: "body" };
  var SHELL = !!(document.getElementById("nav-bar") && document.getElementById("nav-options") && typeof window.showPage === "function");
  var allHrefs = [];

  function itemNode(it) {
    var node;
    if (SHELL) {
      if (it.sel) node = document.querySelector(it.sel);
      if (it.kind === "shell") return node || null;
      if (it.kind === "proxy") {
        var orig = node; if (!orig) return null;
        node = mk("button", "astra-item", it.label); node.type = "button"; node.setAttribute("data-astra-proxy", it.sel);
        node.addEventListener("click", function () { orig.click(); });
        return node;
      }
      if (node) return node;
      if (it.kind === "tab") return null;
    } else {
      if (it.kind === "shell") return null;
    }
    if (it.kind === "link" && !has(it.route)) return null;
    node = mk("a", "astra-item", it.label); node.href = it.href;
    if (PAGE_KEY[page] === it.key) { node.setAttribute("aria-current", "page"); node.classList.add("is-here"); }
    return node;
  }
  function buildMenu(g, summaryText) {
    var d = mk("details", "astra-menu"); d.setAttribute("data-group", g.id);
    var sm = mk("summary", null, summaryText || g.label); d.appendChild(sm);
    var panel = mk("div", "astra-menu-panel"), n = 0, here = false;
    g.sections.forEach(function (sec) {
      var wrap = mk("div", "astra-menu-items"), c = 0;
      sec.items.forEach(function (it) { var x = itemNode(it); if (x) { wrap.appendChild(x); c++; if (x.classList.contains("is-here")) here = true; } });
      if (!c) return;
      if (sec.title) { var h = mk("div", "astra-menu-heading", sec.title); h.setAttribute("role", "presentation"); panel.appendChild(h); }
      panel.appendChild(wrap); n += c;
    });
    if (!n) return null;
    d.appendChild(panel);
    if (here) d.classList.add("has-here");
    return d;
  }
  function closeMenus(except) {
    Array.prototype.forEach.call(document.querySelectorAll("details.astra-menu[open], #nav-options[open]"), function (d) { if (d !== except) d.open = false; });
  }
  function wireMenus() {
    document.addEventListener("toggle", function (e) { var d = e.target; if (d && d.open && (d.classList.contains("astra-menu") || d.id === "nav-options")) closeMenus(d); }, true);
    document.addEventListener("pointerdown", function (e) { if (!e.target.closest || !e.target.closest("details.astra-menu")) closeMenus(null); }, true);
    document.addEventListener("keydown", function (e) {
      if (e.key !== "Escape") return;
      var d = document.querySelector("details.astra-menu[open]");
      if (d) { d.open = false; var s = d.querySelector("summary"); if (s) s.focus(); }
    });
    document.addEventListener("click", function (e) {
      var d = e.target.closest && e.target.closest(".astra-menu-panel"); if (!d) return;
      if (e.target.closest("a, button")) { var m = d.closest("details.astra-menu"); if (m) m.open = false; }
    });
  }
  function dashboardNav() {
    var bar = document.getElementById("nav-bar"), opt = document.getElementById("nav-options");
    bar.classList.add("astra-gnav"); bar.setAttribute("aria-label", "Pages");
    GROUPS.forEach(function (g) { var m = buildMenu(g); if (m) bar.insertBefore(m, opt); });
    // Options: what is left is the controls. Split them into labelled groups; nothing is removed.
    var panel = document.getElementById("options-panel");
    ["options-work", "options-views"].forEach(function (id) {
      var h = document.getElementById(id), sec = h && h.closest("section");
      if (sec && !sec.querySelector("button, a")) sec.hidden = true;
    });
    var ch = document.getElementById("options-controls"), ctl = ch && ch.closest("section");
    if (ch && ctl) {
      ch.textContent = "Her state";
      var ses = mk("section", "options-group astra-options-session"); ses.setAttribute("aria-label", "Session");
      var wrap = mk("div", "options-items");
      ses.appendChild(mk("h2", "options-heading", "Session")); ses.appendChild(wrap);
      ["restart-btn", "ask-stop-btn", "stop-btn"].forEach(function (id) { var b = document.getElementById(id); if (b) wrap.appendChild(b); });
      if (wrap.children.length) ctl.parentNode.insertBefore(ses, ctl.nextSibling);
    }
    // current-view highlight + title follow the existing tab state
    var tabs = bar.querySelectorAll(".navbtn");
    var sync = function () {
      var cur = null;
      Array.prototype.forEach.call(document.querySelectorAll("#nav-bar .navbtn"), function (b) {
        if (b.classList.contains("active")) { b.setAttribute("aria-current", "page"); cur = b; } else b.removeAttribute("aria-current");
      });
      if (cur && cur.id !== "nav-console") { var t = (cur.textContent || "").replace(/[\u2197\u00B7]|\s+$/g, "").trim(); if (t && !baseTitle) baseTitle = document.title; if (t) document.title = "Astra \u00B7 " + t; }
      else if (baseTitle) document.title = baseTitle;
    };
    var baseTitle = "";
    var mo = new MutationObserver(sync);
    Array.prototype.forEach.call(document.querySelectorAll("#nav-bar .navbtn"), function (b) { mo.observe(b, { attributes: true, attributeFilter: ["class"] }); });
    sync();
    // links such as /#debug or /#research (from the other pages) open that view
    var HASH = { chat: "console", body: "vessel", mind: "mind", glass: "glass", paper: "paper", subconscious: "subconscious", debug: "debug", improvement: "improvement" };
    var route = function () {
      var h = (location.hash || "").replace(/^#/, "");
      if (HASH[h]) { try { window.showPage(HASH[h]); } catch (e) { /* look only */ } }
      else if (h === "research" || h === "watch") {
        try { window.showPage("console"); } catch (e) { /* look only */ }
        var b = document.getElementById(h + "-btn"); if (b) { b.focus(); b.classList.add("astra-nudge"); setTimeout(function () { b.classList.remove("astra-nudge"); }, 2000); }
      }
    };
    window.addEventListener("hashchange", route); route();
  }
  function satelliteNav() {
    if (["people", "memories", "activities", "life", "making", "rules", "mirror", "paper", "glassmind"].indexOf(page) < 0) return;
    if (window.self !== window.top) return;
    var body = document.body, lead = [], n = body.firstChild;
    while (n) {
      if (n.nodeType === 3) { if (/^[\s\u00B7|]*$/.test(n.nodeValue)) { lead.push(n); n = n.nextSibling; continue; } break; }
      if (n.nodeType === 1 && (n.tagName === "A" || n.tagName === "NAV")) { lead.push(n); n = n.nextSibling; continue; }
      if (n.nodeType === 8) { n = n.nextSibling; continue; }
      break;
    }
    var bar = mk("nav", "astra-gnav astra-gnav-page"); bar.setAttribute("aria-label", "Astra pages");
    var mark = mk("a", "astra-mark", "ASTRA"); mark.href = "/"; bar.appendChild(mark);
    var chat = mk("a", "astra-tab", "Chat"); chat.href = "/"; bar.appendChild(chat);
    var bodyTab = mk("a", "astra-tab", "Body"); bodyTab.href = "/#body"; bar.appendChild(bodyTab);
    var hrefs = ["/", "/#body"];
    GROUPS.forEach(function (g) { var m = buildMenu(g); if (m) bar.appendChild(m); });
    Array.prototype.forEach.call(bar.querySelectorAll("a[href]"), function (a) { hrefs.push(a.getAttribute("href")); });
    // keep any lead link the page had that the menus do not already offer
    lead.forEach(function (x) {
      if (x.nodeType === 3) { if (x.parentNode) x.parentNode.removeChild(x); return; }
      var links = x.tagName === "A" ? [x] : Array.prototype.slice.call(x.querySelectorAll("a[href]"));
      var keep = links.filter(function (a) { return hrefs.indexOf(a.getAttribute("href")) < 0; });
      if (x.parentNode) x.parentNode.removeChild(x);
      keep.forEach(function (a) { a.classList.add("astra-gnav-extra"); bar.appendChild(a); });
    });
    var here = bar.querySelector(".astra-menu.has-here"); 
    body.insertBefore(bar, body.firstChild);
    var title = (document.title || "").replace(/^Astra\s*[\u00B7\-\u2014:]\s*/i, "");
    if (title && !/^astra\b/i.test(document.title)) document.title = "Astra \u00B7 " + title;
  }
  function vesselNav() {
    // the Body page when opened on its own (not in the dashboard's frame, rail or companion)
    if (page !== "vessel" || window.self !== window.top) return;
    var chrome = document.getElementById("chrome");
    if (!chrome || !(document.body.className.indexOf("mode-room") >= 0 || !/mode=(rail|companion|overlay)/.test(location.search))) return;
    var d = mk("details", "astra-menu astra-menu-all"); d.appendChild(mk("summary", null, "Pages"));
    var panel = mk("div", "astra-menu-panel");
    var talk = mk("div", "astra-menu-items");
    [["Chat", "/"], ["Body", "/#body"]].forEach(function (x) { var a = mk("a", "astra-item", x[0]); a.href = x[1]; if (x[0] === "Body") { a.setAttribute("aria-current", "page"); } talk.appendChild(a); });
    panel.appendChild(mk("div", "astra-menu-heading", "Talk")); panel.appendChild(talk);
    GROUPS.forEach(function (g) {
      g.sections.forEach(function (sec, i) {
        var wrap = mk("div", "astra-menu-items"), c = 0;
        sec.items.forEach(function (it) { var x = itemNode(it); if (x) { wrap.appendChild(x); c++; } });
        if (!c) return;
        panel.appendChild(mk("div", "astra-menu-heading", sec.title ? g.label + " \u00B7 " + sec.title : g.label)); panel.appendChild(wrap);
      });
    });
    d.appendChild(panel); chrome.appendChild(d);
  }
  function nav() {
    if (SHELL) { dashboardNav(); wireMenus(); }
    else { satelliteNav(); vesselNav(); if (document.querySelector("details.astra-menu")) wireMenus(); }
  }
  /* per-bubble actions: a calm row, shown on hover/focus, with a tooltip and a spoken label */
  var ACT = { "\u21BB": "Ask again", "\u2192": "Carry on", "\u2387": "Another way", "\u2398": "Copy", "\u270E": "Fix a typo", "\u2326": "Hide" };
  function labelActs(msg) {
    Array.prototype.forEach.call(msg.querySelectorAll(".act-btn, .say-btn"), function (b) {
      if (b.hasAttribute("data-tip")) return;
      var title = (b.getAttribute("title") || "").trim();
      var label = b.classList.contains("say-btn") ? "Read aloud" : (ACT[(b.textContent || "").trim()] || title || "Action");
      b.setAttribute("data-tip", label);
      if (title && title.toLowerCase() !== label.toLowerCase()) b.setAttribute("data-desc", title);
      b.setAttribute("aria-label", title && title.toLowerCase() !== label.toLowerCase() ? label + ". " + title : label);
      b.removeAttribute("title");
    });
  }
  function emptyStates() {
    // mark empty lists so the stylesheet can show a quiet message instead of a blank panel
    ["list", "chat-box"].forEach(function (id) {
      var el = document.getElementById(id); if (!el) return;
      var chk = function () { el.classList.toggle("astra-empty", !el.querySelector("button, .msg, a, li")); };
      chk(); new MutationObserver(chk).observe(el, { childList: true });
    });
  }
  /* people/activities list: show which entry is open (aria-current), by click only */

  /* ---- body-page / rail mini-chat (#vessel-chat-log) ---- */
  function vchatSenderClass(sender) {
    return sender === "user" ? "vchat-user" : (sender === "system" ? "vchat-system" : "vchat-astra");
  }
  function vchatText(row) {
    var t = row && row.querySelector(".vchat-text");
    return t ? String(t.getAttribute("data-raw") || t.textContent || "").trim() : "";
  }
  function dressVLine(row, speaker) {
    if (!row || row.nodeType !== 1 || !row.classList.contains("vchat-line")) return;
    var whoEl = row.querySelector(".vchat-who");
    var textEl = row.querySelector(".vchat-text");
    var text = vchatText(row);
    if (row.classList.contains("vchat-user")) {
      var name = String(speaker || "").trim() || "Jasper";
      var who = whoFrom(name);
      if (row.getAttribute("data-who") !== who) row.setAttribute("data-who", who);
      if (whoEl && whoEl.textContent !== name) whoEl.textContent = name;
    } else {
      if (NOTICE.test(text)) {
        row.classList.add("astra-notice");
        if (textEl && BACKEND_DOWN.test(text) && !textEl.getAttribute("data-raw")) {
          row.classList.add("is-error");
          textEl.setAttribute("data-raw", text);
          textEl.title = text;
          textEl.textContent = PLAIN_DOWN;
        }
      }
    }
    row.setAttribute("data-astra-dressed", "1");
  }
  function watchVesselChat() {
    var log = document.getElementById("vessel-chat-log");
    if (!log) return;
    var pending = [];
    var stateIn = false;
    function speakerFromParent(row) {
      try {
        var box = window.parent && window.parent !== window && window.parent.document.getElementById("chat-box");
        if (!box) return null;
        var body = vchatText(row);
        var sel = row.classList.contains("vchat-user") ? ".msg.user" : ".msg.astra";
        var list = box.querySelectorAll(sel);
        for (var i = list.length - 1; i >= 0; i--) {
          var m = list[i], inner = m.querySelector(".msg-inner");
          if (!inner) continue;
          var label = inner.querySelector("strong");
          var text = String(inner.getAttribute("data-raw") || (inner.textContent || "").replace(label ? label.textContent : "", "")).trim();
          if (text !== body) continue;
          var who = m.querySelector(".astra-who");
          if (who && who.textContent) return who.textContent;
          if (m.getAttribute("data-who") === "jasper") return "Jasper";
          return "";
        }
      } catch (e) {}
      return null;
    }
    function takePending(row) {
      var body = vchatText(row);
      for (var i = 0; i < pending.length; i++) {
        var p = pending[i];
        if (row.classList.contains(vchatSenderClass(p.sender)) && p.text === body) {
          pending.splice(i, 1);
          return p.speaker;
        }
      }
      var fromParent = speakerFromParent(row);
      if (fromParent !== null && fromParent !== "") return fromParent;
      return row.classList.contains("vchat-user") ? "Jasper" : "";
    }
    function scan() {
      Array.prototype.forEach.call(log.querySelectorAll(".vchat-line"), function (row) {
        if (row.getAttribute("data-astra-dressed") === "1" && stateIn) return;
        dressVLine(row, takePending(row));
      });
    }
    new MutationObserver(scan).observe(log, { childList: true });
    scan();
    // GET only, same /state the log already used; speaker is in the record but
    // astra_vessel_chat.mjs never writes it into the row.
    fetch("/state", { cache: "no-store" }).then(function (r) { return r.json(); }).then(function (d) {
      var hist = (d && d.chat_history) || [];
      pending = [];
      for (var i = 0; i < hist.length; i++) {
        var m = hist[i] || {};
        var body = String(m.text || "").trim();
        if (!body) continue;
        pending.push({ sender: String(m.sender || "astra"), speaker: String(m.speaker || ""), text: body });
      }
      stateIn = true;
      Array.prototype.forEach.call(log.querySelectorAll(".vchat-line"), function (row) {
        row.removeAttribute("data-astra-dressed");
      });
      scan();
    }).catch(function () {});
  }

  function listCurrent() {
    var list = document.getElementById("list");
    if (!list) return;
    list.addEventListener("click", function (e) {
      var b = e.target.closest("button"); if (!b) return;
      Array.prototype.forEach.call(list.querySelectorAll("button[aria-current]"), function (x) { x.removeAttribute("aria-current"); });
      b.setAttribute("aria-current", "true");
    }, true);
  }

  /* ---- Composer (build 78b): paragraphs, and attach behind a + menu ------------------
     Main chat: the one-line #user-input becomes a textarea with the SAME id (every other script finds it by
     id when it runs; the only top-level reference was the old Enter listener, which this replaces). Enter sends,
     Shift+Enter is a newline, it grows to a cap and then scrolls. The text is read by the page's own
     sendMessage() (value.trim(), JSON body), so newlines inside the message go to /chat unchanged.
     File and Image (#file-btn, #image-btn, mounted by their own scripts when their switches are on) are MOVED
     into a + menu beside the composer; their ids, handlers and the hidden #file-input are untouched.
     Portrait rail: a textarea stands in front of #vessel-chat-input; the hidden original answers .value and
     .focus() from it, so astra_vessel_chat.mjs works unchanged whatever the load order. */
  var TAV = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value");
  function fit(ta) {
    var max = parseFloat(getComputedStyle(ta).maxHeight); if (!isFinite(max)) max = 220;
    ta.style.height = "auto";
    var border = ta.offsetHeight - ta.clientHeight;
    var want = ta.scrollHeight + (border > 0 ? border : 0);
    ta.style.height = Math.min(want, max) + "px";
    ta.style.overflowY = want > max ? "auto" : "hidden";
  }
  function growing(ta) {
    Object.defineProperty(ta, "value", { configurable: true,
      get: function () { return TAV.get.call(this); },
      set: function (v) { TAV.set.call(this, v); fit(this); } });
    ta.addEventListener("input", function () { fit(ta); });
    window.addEventListener("resize", function () { fit(ta); });
    fit(ta);
  }
  function hint(area, text) {
    var h = mk("div", "astra-hint", text); h.setAttribute("aria-hidden", "true"); area.appendChild(h); return h;
  }
  /* ---- Enter policy (build 78c) -------------------------------------------------------
     Desktop and any hardware keyboard: Enter sends, Shift+Enter is a newline (unchanged from 78b).
     Touch phone/tablet (primary pointer coarse and no hover) with no sign of a physical keyboard: Enter inserts a
     newline and the visible Send button sends. A physical keyboard shows itself by key events a soft keyboard does
     not produce (Shift/Ctrl/Alt/Meta, Tab, Esc, arrows, F-keys, or a printable key with a real key code instead
     of 229); once seen, Enter sends again for the rest of the session. IME: Enter while composing (isComposing,
     key code 229, or between compositionstart and compositionend) is never a send, here or in any other field. */
  var mqTouch = null; try { mqTouch = window.matchMedia("(pointer: coarse) and (hover: none)"); } catch (e) { /* none */ }
  var hwKeys = false; try { hwKeys = sessionStorage.getItem("astra_hwkb") === "1"; } catch (e) { /* private mode */ }
  var HW_NAMED = /^(Shift|Control|Alt|AltGraph|Meta|Tab|Escape|CapsLock|Arrow(Up|Down|Left|Right)|Home|End|PageUp|PageDown|Insert|F([1-9]|1[0-2]))$/;
  var composers = [];
  function enterIsNewline() { return !!(mqTouch && mqTouch.matches) && !hwKeys; }
  function applyEnter() {
    var nl = enterIsNewline();
    document.documentElement.setAttribute("data-astra-enter", nl ? "newline" : "send");
    composers.forEach(function (c) {
      c.ta.setAttribute("enterkeyhint", nl ? "enter" : "send");
      c.ta.setAttribute("aria-label", nl ? "Message Astra. Enter starts a new line; use the Send button to send." : "Message Astra. Enter sends, Shift+Enter starts a new line.");
      if (c.hint) c.hint.textContent = nl ? "Enter for a new line \u00B7 tap Send to send" : "Enter to send \u00B7 Shift+Enter for a new line";
    });
  }
  function noteKey(e) {
    if (hwKeys || !e.isTrusted) return;
    var k = e.key || "";
    var real = HW_NAMED.test(k) || e.ctrlKey || e.metaKey || e.altKey || (e.shiftKey && k === "Enter") ||
      (k.length === 1 && e.keyCode && e.keyCode !== 229);
    if (!real) return;
    hwKeys = true; try { sessionStorage.setItem("astra_hwkb", "1"); } catch (x) { /* ignore */ }
    applyEnter();
  }
  function composingKey(e) { return !!(e.isComposing || e.keyCode === 229); }
  function wireEnter(ta, send, hintEl) {
    var comp = false, entry = { ta: ta, hint: hintEl || null }; composers.push(entry);
    ta.addEventListener("compositionstart", function () { comp = true; });
    ta.addEventListener("compositionend", function () { comp = false; });
    ta.addEventListener("keydown", function (e) {
      noteKey(e);
      if (e.key !== "Enter" || e.shiftKey || comp || composingKey(e)) return;   // a newline, or an IME confirming text
      if (enterIsNewline()) return;                                             // touch: Enter is a newline, Send sends
      e.preventDefault(); send();
    });
    applyEnter();
  }
  function imeGuard() {   // Enter that only confirms an IME candidate must not reach any other page handler either
    document.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && composingKey(e) && e.target && /^(INPUT|TEXTAREA)$/.test(e.target.tagName)) e.stopImmediatePropagation();
    }, true);
    if (mqTouch) { var f = function () { applyEnter(); }; if (mqTouch.addEventListener) mqTouch.addEventListener("change", f); else if (mqTouch.addListener) mqTouch.addListener(f); }
  }
  function mainComposer() {
    var old = document.getElementById("user-input");
    if (!old || old.tagName !== "INPUT") return;
    var ta = document.createElement("textarea");
    Array.prototype.forEach.call(old.attributes, function (a) { if (a.name !== "type" && a.name !== "value") ta.setAttribute(a.name, a.value); });
    ta.rows = 1; ta.value = old.value;
    ta.setAttribute("enterkeyhint", "send");
    ta.setAttribute("aria-label", "Message Astra. Enter sends, Shift+Enter starts a new line.");
    ta.setAttribute("data-astra-composer", "1");
    var focused = document.activeElement === old;
    old.parentNode.replaceChild(ta, old);
    growing(ta);
    var area = ta.closest(".input-area");
    wireEnter(ta, function () { if (typeof window.sendMessage === "function") window.sendMessage(); }, area ? hint(area, "") : null);
    applyEnter();
    if (focused) ta.focus();
    fit(ta);
  }

  /* the + menu (Attach) */
  function wirePlus(wrap, btn, menu, fixed) {
    function open(on, fromKey) {
      menu.hidden = !on; btn.setAttribute("aria-expanded", on ? "true" : "false"); btn.classList.toggle("open", on);
      if (on && fixed) {  // inside the narrow rail: place by the button, not by the clipped panel
        var r = btn.getBoundingClientRect();
        menu.style.position = "fixed"; menu.style.left = Math.max(6, r.left) + "px"; menu.style.bottom = (window.innerHeight - r.top + 6) + "px"; menu.style.top = "auto";
      }
      if (on && fromKey) { var f = menu.querySelector("button, a"); if (f) f.focus(); }
    }
    btn.addEventListener("click", function (e) { e.preventDefault(); open(menu.hidden, false); });
    btn.addEventListener("keydown", function (e) { if (e.key === "ArrowUp" || e.key === "ArrowDown") { e.preventDefault(); open(true, true); } });
    menu.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
      var items = Array.prototype.slice.call(menu.querySelectorAll("button:not([disabled]), a")), i = items.indexOf(document.activeElement);
      if (i < 0) return; e.preventDefault();
      items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus();
    });
    menu.addEventListener("click", function (e) {
      if (!(e.target.closest && e.target.closest("button, a"))) return;
      open(false, false);
      var ae = document.activeElement;                       // an item that moved focus itself (Image) keeps it
      if (document.hasFocus() && (!ae || ae === document.body || menu.contains(ae))) btn.focus();
    });
    document.addEventListener("pointerdown", function (e) { if (!menu.hidden && !wrap.contains(e.target)) open(false, false); }, true);
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !menu.hidden) { open(false, false); btn.focus(); } });
  }
  function makePlus(title) {
    var wrap = mk("div", "astra-plus"); wrap.id = "astra-plus";
    var btn = mk("button", "astra-plus-btn"); btn.type = "button"; btn.id = "astra-plus-btn"; btn.textContent = "+";
    btn.setAttribute("aria-haspopup", "menu"); btn.setAttribute("aria-expanded", "false"); btn.setAttribute("aria-controls", "astra-plus-menu");
    btn.setAttribute("aria-label", title); btn.setAttribute("data-tip", title);
    var menu = mk("div", "astra-plus-menu astra-menu-panel"); menu.id = "astra-plus-menu"; menu.setAttribute("role", "menu"); menu.hidden = true;
    menu.appendChild(mk("div", "astra-menu-heading", "Attach"));
    var items = mk("div", "astra-menu-items"); menu.appendChild(items);
    wrap.appendChild(btn); wrap.appendChild(menu);
    return { wrap: wrap, btn: btn, menu: menu, items: items };
  }
  var ATTACH = [["file-btn", "File"], ["image-btn", "Image"]];
  var plusMain = null;
  function ensureSquarePlus(area) {
    if (plusMain && plusMain.wrap && plusMain.wrap.isConnected) return plusMain;
    var pm = makePlus("Attach a file or an image");
    area.insertBefore(pm.wrap, area.firstChild);
    wirePlus(pm.wrap, pm.btn, pm.menu, false);
    plusMain = pm;
    return plusMain;
  }
  /* The circular + is #composer-plus .ui-plus-btn (border-radius 999px). The
   * soft-square + is #astra-plus .astra-plus-btn. Keep the square, move the
   * circular menu's items into it, and remove the circular button. */
  function absorbCircularPlus() {
    if (!plusMain || !plusMain.menu) return;
    var wrap = document.getElementById("composer-plus");
    if (!wrap || wrap === plusMain.wrap) return;
    var menu = document.getElementById("composer-plus-menu") || wrap.querySelector(".ui-plus-menu");
    if (menu) {
      while (menu.firstChild) plusMain.menu.appendChild(menu.firstChild);
    }
    wrap.remove();
  }
  function adoptAttach() {
    var area = document.querySelector("#page-console .input-area") || document.querySelector(".input-area");
    if (!area) return;
    var have = ATTACH.filter(function (a) { var b = document.getElementById(a[0]); return b && !b.closest(".astra-plus-menu"); });
    var circle = document.getElementById("composer-plus");
    if (!have.length && !plusMain && !circle) return;
    ensureSquarePlus(area);
    ATTACH.forEach(function (a) {
      var b = document.getElementById(a[0]); if (!b) return;
      if (b.textContent && b.textContent.trim().toUpperCase() === a[1].toUpperCase()) b.textContent = a[1];
      b.setAttribute("role", "menuitem");
      plusMain.items.appendChild(b);                                   // reparent, never clone; order File, Image
    });
    absorbCircularPlus();
  }
  function attachWatch() {
    var area = document.querySelector("#page-console .input-area") || document.querySelector(".input-area");
    if (!area) return;
    adoptAttach();
    new MutationObserver(adoptAttach).observe(area, { childList: true });
    var n = 0, t = setInterval(function () { adoptAttach(); if (++n > 40) clearInterval(t); }, 500);
  }

  /* portrait rail: a paragraph box and the same Attach menu, reaching the dashboard's own buttons */
  function railComposer() {
    var input = document.getElementById("vessel-chat-input"), form = document.getElementById("vessel-chat-form");
    if (!input || !form || input.tagName !== "INPUT" || input.hasAttribute("data-astra-proxied")) return;
    if (!(document.body.classList.contains("mode-rail") || /[?&]mode=rail\b/.test(location.search))) return;
    var ta = document.createElement("textarea");
    ta.id = "vessel-chat-ta"; ta.className = "astra-rail-ta"; ta.rows = 1;
    ta.placeholder = input.getAttribute("placeholder") || "talk to her";
    ta.maxLength = parseInt(input.getAttribute("maxlength") || "2000", 10) || 2000;
    ta.setAttribute("aria-label", "Message Astra. Enter sends, Shift+Enter starts a new line."); ta.setAttribute("enterkeyhint", "send"); ta.setAttribute("autocomplete", "off");
    input.setAttribute("data-astra-proxied", "1"); input.setAttribute("aria-hidden", "true"); input.tabIndex = -1;
    var IV = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
    Object.defineProperty(input, "value", { configurable: true,           // the page's code reads and clears the box through this
      get: function () { return ta.value; },
      set: function (v) { ta.value = (v === null || v === undefined) ? "" : String(v); } });
    input.focus = function (o) { ta.focus(o); };
    input.blur = function () { ta.blur(); };
    form.insertBefore(ta, input);
    growing(ta);
    wireEnter(ta, function () {
      if (typeof form.requestSubmit === "function") form.requestSubmit();
      else form.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    });
    // Attach: proxies to the dashboard's own buttons (same origin), only when they exist
    var pm = null, rows = [];
    function parentBtn(id) { try { return window.parent !== window ? window.parent.document.getElementById(id) : null; } catch (e) { return null; } }
    function sync() {
      var any = ATTACH.some(function (a) { return parentBtn(a[0]); });
      if (!any) return;
      if (!pm) { pm = makePlus("Attach a file or an image"); form.insertBefore(pm.wrap, form.firstChild); wirePlus(pm.wrap, pm.btn, pm.menu, true); }
      ATTACH.forEach(function (a) {
        if (rows.indexOf(a[0]) >= 0 || !parentBtn(a[0])) return;
        var it = mk("button", "astra-item", a[1]); it.type = "button"; it.setAttribute("role", "menuitem"); it.setAttribute("data-astra-proxy", a[0]);
        it.addEventListener("click", function () {
          var b = parentBtn(a[0]); if (!b) return; b.click();
          if (a[0] === "image-btn") { try { var pr = window.parent.document.getElementById("image-prompt"); if (pr) pr.focus(); } catch (e) { /* look only */ } }
        });
        pm.items.appendChild(it); rows.push(a[0]);
      });
      var circle = document.getElementById("vessel-plus") || (form.querySelector && form.querySelector(".ui-plus"));
      if (pm && circle && circle !== pm.wrap) {
        var cmenu = circle.querySelector(".ui-plus-menu, [role=menu]");
        if (cmenu) { while (cmenu.firstChild) pm.menu.appendChild(cmenu.firstChild); }
        circle.remove();
      }
    }
    sync(); var n = 0, t = setInterval(function () { sync(); if (++n > 40) clearInterval(t); }, 500);
  }

  function start() {
    try { watchChat(); } catch (e) { /* look only */ }
    try { watchVesselChat(); } catch (e) { /* look only */ }
    try { nav(); } catch (e) { if (window.console) console.warn("astra_theme nav:", e); }
    try { emptyStates(); } catch (e) { /* look only */ }
    try { imeGuard(); } catch (e) { /* look only */ }
    try { mainComposer(); attachWatch(); } catch (e) { if (window.console) console.warn("astra_theme composer:", e); }
    try { railComposer(); } catch (e) { if (window.console) console.warn("astra_theme rail:", e); }
    try { listCurrent(); } catch (e) { /* look only */ }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
