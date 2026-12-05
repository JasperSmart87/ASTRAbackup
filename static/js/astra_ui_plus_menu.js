/* astra_ui_plus_menu.js -- ASTRA_UI_PLUS_MENU (default off).
 *
 * When GET /api/ui_flags includes ui_plus_menu: true, the room chrome and the
 * dashboard composer hide occasional controls behind a single + button, in the
 * same spirit as a chat app's attach menu. Off, this file is a no-op and the
 * markup is unchanged.
 *
 * Cache bust: templates load this as ?v=ui1.
 */
(function () {
  "use strict";

  var LS_OPEN = "astra.uiPlus.menuOpen";
  var LS_DEV = "astra.uiPlus.devOpen";

  function flagsThen(cb) {
    fetch("/api/ui_flags", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) { if (j && j.ui_plus_menu) cb(); })
      .catch(function () {});
  }

  function isEmbeddedVessel() {
    var b = document.body;
    if (!b) return false;
    return b.classList.contains("mode-rail")
      || b.classList.contains("mode-overlay")
      || b.classList.contains("mode-companion");
  }

  function section(title) {
    var s = document.createElement("section");
    s.className = "ui-plus-section";
    var h = document.createElement("h2");
    h.className = "ui-plus-heading";
    h.textContent = title;
    s.appendChild(h);
    var items = document.createElement("div");
    items.className = "ui-plus-items";
    s.appendChild(items);
    return { root: s, items: items };
  }

  function move(el, dest) {
    if (el && dest) dest.appendChild(el);
  }

  function initVessel() {
    if (isEmbeddedVessel()) return;
    if (!document.getElementById("vessel-follow")) return;

    document.body.classList.add("ui-plus-on");
    document.documentElement.classList.add("ui-plus-on");

    var chrome = document.getElementById("chrome");
    if (!chrome) return;

    var wrap = document.createElement("div");
    wrap.id = "vessel-plus";
    wrap.className = "ui-plus";

    var btn = document.createElement("button");
    btn.type = "button";
    btn.id = "vessel-plus-btn";
    btn.className = "btn ui-plus-btn";
    btn.setAttribute("aria-haspopup", "true");
    btn.setAttribute("aria-controls", "vessel-plus-menu");
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-label", "More room actions");
    btn.textContent = "+";

    var menu = document.createElement("div");
    menu.id = "vessel-plus-menu";
    menu.className = "ui-plus-menu";
    menu.setAttribute("role", "menu");
    menu.hidden = true;

    var room = section("Room");
    move(document.getElementById("vessel-follow"), room.items);
    move(document.getElementById("vessel-wander"), room.items);
    menu.appendChild(room.root);

    var ask = section("Ask her");
    move(document.getElementById("vessel-research"), ask.items);
    menu.appendChild(ask.root);

    var modelPanel = document.getElementById("model-panel");
    if (modelPanel) {
      var model = section("Model and body");
      model.items.appendChild(modelPanel);
      menu.appendChild(model.root);
    }

    var dev = document.createElement("details");
    dev.className = "ui-plus-dev";
    dev.id = "vessel-plus-dev";
    var sum = document.createElement("summary");
    sum.textContent = "Dev";
    sum.setAttribute("aria-controls", "vessel-plus-dev-body");
    dev.appendChild(sum);
    var devBody = document.createElement("div");
    devBody.id = "vessel-plus-dev-body";
    devBody.className = "ui-plus-items";
    move(document.getElementById("hint"), devBody);
    move(document.getElementById("vessel-debug"), devBody);
    dev.appendChild(devBody);
    menu.appendChild(dev);

    wrap.appendChild(btn);
    wrap.appendChild(menu);
    chrome.appendChild(wrap);

    wireMenu(wrap, btn, menu, dev, { closeOnItemClick: false });
    adoptDailyLabel(chrome, wrap);
  }

  function adoptDailyLabel(chrome, plus) {
    function find() {
      var nodes = document.body.children;
      for (var i = 0; i < nodes.length; i++) {
        var n = nodes[i];
        if (n.tagName !== "DIV") continue;
        if (n.getAttribute("role") !== "status") continue;
        if (n.id) continue;
        if (!n.style || n.style.position !== "fixed") continue;
        n.id = "vessel-daily-label";
        var sep = chrome.querySelector(".sep");
        chrome.insertBefore(n, sep || plus);
        return true;
      }
      return false;
    }
    if (find()) return;
    var n = 0;
    var t = setInterval(function () {
      n += 1;
      if (find() || n > 20) clearInterval(t);
    }, 500);
  }

  function initIndex() {
    var research = document.getElementById("research-btn");
    var watch = document.getElementById("watch-btn");
    var area = document.querySelector("#page-console .input-area") || document.querySelector(".input-area");
    if (!area || (!research && !watch)) return;

    document.body.classList.add("ui-plus-on");

    var wrap = document.createElement("div");
    wrap.id = "composer-plus";
    wrap.className = "ui-plus";

    var btn = document.createElement("button");
    btn.type = "button";
    btn.id = "composer-plus-btn";
    btn.className = "ui-plus-btn";
    btn.setAttribute("aria-haspopup", "true");
    btn.setAttribute("aria-controls", "composer-plus-menu");
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-label", "More chat actions");
    btn.textContent = "+";

    var menu = document.createElement("div");
    menu.id = "composer-plus-menu";
    menu.className = "ui-plus-menu ui-plus-menu-up";
    menu.setAttribute("role", "menu");
    menu.hidden = true;

    var ask = section("Ask her");
    move(research, ask.items);
    move(watch, ask.items);
    menu.appendChild(ask.root);

    wrap.appendChild(btn);
    wrap.appendChild(menu);
    area.insertBefore(wrap, area.firstChild);

    wireMenu(wrap, btn, menu, null, { closeOnItemClick: true });
  }

  function wireMenu(wrap, btn, menu, dev, opts) {
    function isOpen() { return menu.hidden !== true; }
    function setOpen(open, fromUser) {
      menu.hidden = !open;
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      btn.classList.toggle("open", open);
      try { localStorage.setItem(LS_OPEN, open ? "1" : "0"); } catch (e) {}
      if (open && fromUser) {
        var first = menu.querySelector("button, a, [href], input, summary, [tabindex]:not([tabindex='-1'])");
        if (first && typeof first.focus === "function") first.focus();
      }
    }

    if (dev) {
      try { if (localStorage.getItem(LS_DEV) === "1") dev.open = true; } catch (e) {}
      dev.addEventListener("toggle", function () {
        try { localStorage.setItem(LS_DEV, dev.open ? "1" : "0"); } catch (e) {}
      });
    }

    btn.addEventListener("click", function (e) {
      e.preventDefault();
      e.stopPropagation();
      setOpen(!isOpen(), true);
    });

    document.addEventListener("pointerdown", function (e) {
      if (isOpen() && wrap.contains && !wrap.contains(e.target)) setOpen(false, false);
    });

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && isOpen()) {
        setOpen(false, false);
        btn.focus();
        e.preventDefault();
      }
    });

    if (opts && opts.closeOnItemClick) {
      menu.addEventListener("click", function (e) {
        if (e.target && e.target.closest && e.target.closest("button, a")) {
          setOpen(false, false);
          btn.focus();
        }
      });
    }

    try {
      if (localStorage.getItem(LS_OPEN) === "1") setOpen(true, false);
    } catch (e) {}
  }

  function start() {
    flagsThen(function () {
      if (document.getElementById("vessel-canvas")) initVessel();
      else if (document.getElementById("user-input")) initIndex();
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
})();
