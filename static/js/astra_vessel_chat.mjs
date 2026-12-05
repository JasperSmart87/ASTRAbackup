/**
 * Neuro-style chat layer on the vessel. Display only.
 * The body does not wait on this. Speech still comes from astra-say / captions.
 */
import { listenToStream } from "/static/js/astra_stream_bus.mjs";

const MAX_LINES = 36;
const STORE_KEY = "astra.vessel.chatOpen.v2";

function escapeHtml(t) {
  return String(t || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

/** Felt, touch, and filler lines do not belong in the ASTRA chat log. */
function isHudLine(sender, text) {
  const t = String(text || "").trim();
  if (!t) return true;
  const low = t.toLowerCase();
  if (low.startsWith("[felt]") || low.startsWith("[touch]")) return true;
  if (sender === "system" && low.indexOf("talk here") === 0) return true;
  return false;
}

function mountChat() {
  const log = document.getElementById("vessel-chat-log");
  const form = document.getElementById("vessel-chat-form");
  const input = document.getElementById("vessel-chat-input");
  const send = document.getElementById("vessel-chat-send");
  const panel = document.getElementById("vessel-chat");
  const toggle = document.getElementById("vessel-chat-toggle");
  const wait = document.getElementById("vessel-chat-wait");
  if (!log || !form || !input || !panel) return;

  let lastKey = "";
  let waiting = false;

  function setOpen(on) {
    panel.dataset.open = on ? "1" : "0";
    if (toggle) {
      toggle.setAttribute("aria-pressed", on ? "true" : "false");
      toggle.textContent = on ? "Chat" : "Chat · hidden";
    }
    try { localStorage.setItem(STORE_KEY, on ? "1" : "0"); } catch (_) {}
  }

  const saved = (() => {
    try { return localStorage.getItem(STORE_KEY); } catch (_) { return null; }
  })();
  const overlay = document.body.classList.contains("mode-overlay");
  const rail = document.body.classList.contains("mode-rail");
  if (overlay) {
    // Overlay rides other windows: a slim reply pill, no log --
    // type to her in place, the video never shifts.
    panel.classList.add("slim");
    setOpen(true);
  }
  else if (rail) setOpen(true);
  else setOpen(saved === "1");
  if (toggle) toggle.addEventListener("click", () => setOpen(panel.dataset.open !== "1"));

  function addLine(sender, text) {
    const who = String(sender || "astra");
    const body = String(text || "").trim();
    if (!body) return;
    if (isHudLine(who, body)) return;
    const key = who + "\n" + body;
    if (key === lastKey) return;
    lastKey = key;
    const row = document.createElement("div");
    row.className = "vchat-line vchat-" + who;
    const name = who === "user" ? "You" : (who === "system" ? "sys" : "Astra");
    row.innerHTML = '<span class="vchat-who">' + escapeHtml(name)
      + '</span><span class="vchat-text">' + escapeHtml(body) + "</span>";
    log.appendChild(row);
    while (log.children.length > MAX_LINES) log.removeChild(log.firstChild);
    log.scrollTop = log.scrollHeight;
    if (who === "astra" || who === "system") {
      waiting = false;
      if (wait) wait.hidden = true;
    }
  }

  function showWait(on) {
    waiting = !!on;
    if (wait) wait.hidden = !on;
    if (on) log.scrollTop = log.scrollHeight;
  }

  fetch("/state")
    .then((r) => r.json())
    .then((d) => {
      const hist = (d && d.chat_history) || [];
      for (const m of hist) addLine(m.sender, m.text);
    })
    .catch(() => {});

  // ubturnlook47: do not open a second EventSource; the dashboard fans /stream out.
  try {
    listenToStream((msg) => {
      try {
        if (!msg || !msg.type) return;
        if (msg.type === "thought") {
          const el = document.getElementById("vessel-thought");
          const t = (msg.data && msg.data.text) ? String(msg.data.text) : "";
          if (el && t) el.textContent = t;
          return;
        }
        if (msg.type !== "message") return;
        const d = msg.data || {};
        addLine(d.sender, d.text);
      } catch (_) {}
    });
  } catch (_) {}

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || waiting) return;
    input.value = "";
    addLine("user", text);
    showWait(true);
    if (send) send.disabled = true;
    fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    })
      .then((r) => {
        if (!r.ok) throw new Error("chat " + r.status);
      })
      .catch(() => {
        showWait(false);
        addLine("system", "chat did not reach her.");
      })
      .finally(() => { if (send) send.disabled = false; input.focus(); });
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && document.activeElement === input) {
      input.blur();
      e.preventDefault();
    }
  });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", mountChat);
} else {
  mountChat();
}
