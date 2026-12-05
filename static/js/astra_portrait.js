/* astra_portrait.js -- build 80. Adds a portrait panel and consent status to the People page. Look and read-only
   status, plus one operator button (delete). It wraps the page's own global refresh() and show(); nothing else of the
   page is replaced. All text is set with textContent. */
(function () {
  "use strict";
  var STATUS = {};              // person_id|name -> {status,label,has_portrait}
  var MODE = "off";

  function el(tag, cls, text) {
    var x = document.createElement(tag);
    if (cls) x.className = cls;
    if (text !== undefined && text !== null) x.textContent = text;
    return x;
  }
  function jget(path) {
    return fetch(path).then(function (r) { return r.json().then(function (d) { if (!r.ok) throw Error(d.error || "Request failed"); return d; }); });
  }
  function when(ts) {
    if (!ts) return "";
    var d = new Date(ts * 1000);
    return d.toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }
  function tone(status) {
    if (status === "granted_done") return "ok";
    if (status === "declined" || status === "declined_soft" || status === "withdrawn") return "no";
    if (status === "pending" || status === "granted") return "wait";
    return "none";
  }
  function pill(status, label) { var p = el("span", "ap-pill ap-" + tone(status), label || status); return p; }

  function routeFor(id) { return "/api/people/" + encodeURIComponent(id); }

  function decorateList() {
    var list = document.getElementById("list");
    if (!list) return;
    jget("/api/people/portraits").then(function (data) {
      var buttons = list.querySelectorAll("button.person");
      MODE = data.mode;
      STATUS = data.people || {};
      var byName = {};
      Object.keys(STATUS).forEach(function (k) { byName[STATUS[k].name] = k; });
      buttons.forEach(function (b) {
        if (b.querySelector(".ap-thumb")) return;
        var label = b.textContent;
        var id = byName[label] || Object.keys(STATUS).filter(function (k) { return STATUS[k].name === label; })[0];
        var st = id ? STATUS[id] : null;
        b.textContent = "";
        var thumb = el("span", "ap-thumb" + (st && st.has_portrait ? "" : " ap-thumb-empty"));
        if (st && st.has_portrait) {
          var img = document.createElement("img");
          img.alt = "";
          img.src = routeFor(id) + "/portrait?t=" + Date.now();
          thumb.appendChild(img);
        } else {
          thumb.textContent = (label || "?").trim().charAt(0).toUpperCase();
        }
        var name = el("span", "ap-name", label);
        b.appendChild(thumb);
        b.appendChild(name);
        if (st) { var dot = el("span", "ap-dot ap-" + tone(st.status)); dot.title = "Portrait: " + (st.label || st.status); dot.setAttribute("aria-label", dot.title); b.appendChild(dot); }
      });
    }).catch(function () { /* the list stays as the page made it */ });
  }

  function panel(identity, s) {
    var card = el("div", "ap-card");
    card.setAttribute("data-ap-panel", "1");
    var head = el("div", "ap-head");
    head.appendChild(el("h3", "ap-title", "Portrait"));
    head.appendChild(pill(s.status, s.label));
    card.appendChild(head);
    var body = el("div", "ap-body");
    var frame = el("div", "ap-frame" + (s.has_portrait ? "" : " ap-frame-empty"));
    if (s.has_portrait) {
      var img = document.createElement("img");
      img.alt = "Portrait of " + s.name;
      img.src = routeFor(identity) + "/portrait?t=" + Date.now();
      frame.appendChild(img);
    } else {
      frame.appendChild(el("span", "", "No portrait"));
    }
    body.appendChild(frame);
    var side = el("div", "ap-side");
    var lines = [];
    if (s.status === "none") lines.push("Astra has not asked yet. She asks in her own words and only keeps a picture after a clear yes.");
    if (s.status === "pending") lines.push("Astra has asked. Waiting for their answer.");
    if (s.status === "declined") lines.push("They said no. Astra will not offer again" + (s.cooldown_until ? " before " + when(s.cooldown_until) : "") + " unless they bring it up.");
    if (s.status === "declined_soft") lines.push("They said not now" + (s.cooldown_until ? ". Not offered again before " + when(s.cooldown_until) : "") + ".");
    if (s.status === "withdrawn") lines.push("They asked for it to be deleted. It is gone; the request and deletion stay on record.");
    if (s.status === "granted_unfulfilled") lines.push("They said yes, but their face was not clear in view in time. Nothing was saved.");
    if (s.status === "expired") lines.push("Asked, but no answer came in time. Nothing was taken.");
    if (s.status === "unclear") lines.push("Their replies were not a clear yes or no. Nothing was taken.");
    if (s.mode === "shadow") lines.push("Shadow mode: requests and answers are recorded, but no picture is ever taken.");
    lines.forEach(function (t) { side.appendChild(el("p", "ap-note", t)); });
    if (s.has_portrait) {
      var del = el("button", "ap-del", "Delete portrait");
      del.type = "button";
      del.onclick = function () {
        if (!confirm("Delete the portrait of " + s.name + "? The request and this deletion stay on record.")) return;
        fetch(routeFor(identity) + "/portrait/delete", { method: "POST" })
          .then(function (r) { return r.json().then(function (d) { if (!r.ok) throw Error(d.error || "Failed"); return d; }); })
          .then(function () { if (typeof window.show === "function") window.show(identity); decorateList(); })
          .catch(function (e) { alert(e.message); });
      };
      side.appendChild(del);
    }
    body.appendChild(side);
    card.appendChild(body);
    var hist = s.history || [];
    if (hist.length) {
      var det = document.createElement("details");
      det.className = "ap-history";
      var sum = document.createElement("summary");
      sum.textContent = "What was asked and answered (" + hist.length + ")";
      det.appendChild(sum);
      hist.forEach(function (e) {
        var row = el("div", "ap-row");
        var who, text;
        if (e.ev === "request") { who = "Astra asked"; text = e.question; }
        else if (e.ev === "answer") { who = "They said (" + e.answer + ")"; text = e.text; }
        else if (e.ev === "outcome") { who = "Result"; text = String(e.outcome || "").replace(/_/g, " "); }
        else if (e.ev === "withdrawal") { who = "Withdrawn"; text = e.text || (e.speaker_how || ""); }
        else if (e.ev === "expired") { who = "Expired"; text = "no answer in time"; }
        else if (e.ev === "answer_unconfirmed") { who = "Not counted"; text = "an answer came but who gave it was not confirmed"; }
        else { who = String(e.ev || "").replace(/_/g, " "); text = ""; }
        row.appendChild(el("span", "ap-when", when(e.at) + (e.channel ? " · " + e.channel : "")));
        row.appendChild(el("span", "ap-who", who));
        row.appendChild(el("span", "ap-text", text || ""));
        det.appendChild(row);
      });
      card.appendChild(det);
    }
    return card;
  }

  function decorateDetail() {
    var detail = document.getElementById("detail");
    if (!detail || !detail.querySelector("h2") || detail.querySelector("[data-ap-panel]")) return;
    var id = (typeof selected !== "undefined" && selected) ? selected : null;
    if (!id) return;
    jget(routeFor(id) + "/portrait/status").then(function (s) {
      if (detail.querySelector("[data-ap-panel]")) return;
      var h2 = detail.querySelector("h2");
      h2.insertAdjacentElement("afterend", panel(id, s));
    }).catch(function () { /* no panel for someone the ledger cannot find */ });
  }

  function wrap(name, after) {
    var orig = window[name];
    if (typeof orig !== "function" || orig.__ap) return;
    var w = function () {
      var r = orig.apply(this, arguments);
      return Promise.resolve(r).then(function (v) { try { after(); } catch (e) { /* never break the page */ } return v; });
    };
    w.__ap = true;
    window[name] = w;
  }

  function boot() {
    wrap("refresh", decorateList);
    wrap("show", decorateDetail);
    decorateList();
    var list = document.getElementById("list");
    if (list && window.MutationObserver) new MutationObserver(function () { decorateList(); }).observe(list, { childList: true });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
