/* ASTRA_CHAT_SEND_ROBUST (fix172, Wren for Jasper). Served only when the switch is "1".
 * Replaces the chat page's sendMessage with the same behaviour plus: a client_id on every message, up to five
 * resends of the same message when the browser rejects the request (network error only; an HTTP answer is never
 * resent), and a one-line report of each rejection to /vessel/page_log so the cause reaches astra.log. */
(function () {
  "use strict";
  if (typeof window.sendMessage !== "function") return;
  var DELAYS = [1000, 2000, 4000, 8000, 15000];
  function cid() { return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10); }
  function sleep(ms) { return new Promise(function (ok) { setTimeout(ok, ms); }); }
  function note(detail) {
    try {
      fetch("/vessel/page_log", { method: "POST", headers: { "Content-Type": "application/json" }, keepalive: true,
        body: JSON.stringify({ src: "chat_page", event: "note_error", detail: String(detail).slice(0, 200) }) })
        .catch(function () {});
    } catch (e) {}
  }
  function sse() { try { return !!sseConnected; } catch (e) { return false; } }
  window.sendMessage = async function () {
    var input = document.getElementById("user-input"), btn = document.getElementById("send-btn");
    var text = input.value.trim(); if (!text) return;
    input.value = ""; btn.disabled = true; showThinking();
    var id = cid(), res = null, tries = 0;
    try {
      for (var i = 0; i <= DELAYS.length; i++) {
        tries = i + 1;
        try {
          res = await fetch("/chat", { method: "POST", headers: { "Content-Type": "application/json" }, cache: "no-store",
            body: JSON.stringify({ text: text, client_id: id }) });
          break;
        } catch (err) {
          note("chat_send_rejected try=" + tries + " err=" + ((err && err.name) || "?") + ":" + ((err && err.message) || "") +
               " online=" + navigator.onLine + " vis=" + document.visibilityState + " sse=" + sse());
          if (i < DELAYS.length) await sleep(DELAYS[i]);
        }
      }
      if (res) {
        if (tries > 1) note("chat_send_recovered try=" + tries + " status=" + res.status);
        if (!sse()) {
          var data = {};
          try { data = await res.json(); } catch (e) { data = {}; }
          hideThinking();
          if (!data.duplicate) appendMessage("user", text);
          if (data.response) appendMessage("astra", data.response);
          else if (data.duplicate || !res.ok) _awaitLateReply();
        } else if (res.ok) {
          try { var d2 = await res.clone().json(); if (d2 && d2.duplicate) _awaitLateReply(); } catch (e) {}
        }
      } else if (await _backendAlive()) {
        note("chat_send_gave_up tries=" + tries + " backend_alive=true");
        hideThinking(); appendMessage("astra", "[SYSTEM ERROR]: Backend unreachable.");
      } else {
        hideThinking(); appendMessage("astra", "[SYSTEM ERROR]: Backend unreachable.");
      }
    } finally { btn.disabled = false; input.focus(); }
  };
})();
