/*
 * Urban Assist - embeddable chat widget.
 *
 * Drop this one file on any page:
 *
 *   <script src="urban-assist-widget.js"
 *           data-api-url="https://api.example.com"
 *           data-title="Urban Assist"
 *           data-accent="#1c4d5c"
 *           data-position="right"></script>
 *
 * The widget renders inside a Shadow DOM so the host site's CSS cannot break
 * it (and vice versa). It talks to the FastAPI backend at POST /chat and keeps
 * a session id in sessionStorage so the conversation survives page navigation
 * but disappears when the browser tab closes (matching the TTL session model).
 */
(function () {
  "use strict";

  if (window.__urbanAssistLoaded) return; // avoid double-injection
  window.__urbanAssistLoaded = true;

  var script = document.currentScript;
  var globalCfg = window.UrbanAssistConfig || {};
  var ds = (script && script.dataset) || {};

  var config = {
    apiUrl: String(globalCfg.apiUrl || ds.apiUrl || "http://127.0.0.1:8000").replace(/\/+$/, ""),
    title: globalCfg.title || ds.title || "Urban Assist",
    subtitle: globalCfg.subtitle || ds.subtitle || "UrbanFix assistant",
    accent: globalCfg.accent || ds.accent || "#1c4d5c",
    position: (globalCfg.position || ds.position || "right").toLowerCase() === "left" ? "left" : "right",
    greeting:
      globalCfg.greeting ||
      ds.greeting ||
      "Hi! I'm Urban Assist. Ask me about UrbanFix products, services, careers, or how to navigate the site."
  };

  var SESSION_KEY = "urban_assist_session_id";

  if (!document.body) return;

  // ---------------------------------------------------------------------
  // Session id helpers (sessionStorage may throw in private mode).
  // ---------------------------------------------------------------------
  function loadSession() {
    try {
      return sessionStorage.getItem(SESSION_KEY) || null;
    } catch (err) {
      return null;
    }
  }

  function saveSession(id) {
    try {
      if (id) sessionStorage.setItem(SESSION_KEY, id);
      else sessionStorage.removeItem(SESSION_KEY);
    } catch (err) {
      /* ignore */
    }
  }

  // ---------------------------------------------------------------------
  // Build the shadow host + UI.
  // ---------------------------------------------------------------------
  var host = document.createElement("div");
  host.id = "urban-assist-widget";
  host.style.position = "fixed";
  host.style.bottom = "20px";
  host.style.zIndex = "2147483000";
  host.style.fontFamily =
    "system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif";
  if (config.position === "left") host.style.left = "20px";
  else host.style.right = "20px";

  var shadow = host.attachShadow({ mode: "open" });

  var css = [
    "* { box-sizing: border-box; }",
    ".ua-launcher {",
    "  width: 60px; height: 60px; border: none; border-radius: 50%;",
    "  background: var(--ua-accent); color: #fff; cursor: pointer;",
    "  box-shadow: 0 6px 20px rgba(0,0,0,.22); display: flex;",
    "  align-items: center; justify-content: center; transition: transform .15s ease;",
    "}",
    ".ua-launcher:hover { transform: scale(1.06); }",
    ".ua-launcher:focus-visible { outline: 3px solid #9cc9d6; outline-offset: 2px; }",
    ".ua-panel {",
    "  position: absolute; bottom: 72px; width: 360px; max-width: calc(100vw - 40px);",
    "  height: 520px; max-height: calc(100vh - 130px); background: #fff;",
    "  border-radius: 16px; overflow: hidden; display: none; flex-direction: column;",
    "  box-shadow: 0 18px 48px rgba(0,0,0,.28);",
    "}",
    ".ua-panel.ua-open { display: flex; }",
    ".ua-panel.ua-left { left: 0; }",
    ".ua-panel.ua-right { right: 0; }",
    ".ua-header {",
    "  background: var(--ua-accent); color: #fff; padding: 12px 14px;",
    "  display: flex; align-items: center; justify-content: space-between; gap: 8px;",
    "}",
    ".ua-title { font-size: 15px; font-weight: 700; line-height: 1.2; }",
    ".ua-sub { font-size: 11px; opacity: .8; margin-top: 2px; }",
    ".ua-actions { display: flex; gap: 6px; }",
    ".ua-iconbtn {",
    "  background: rgba(255,255,255,.16); color: #fff; border: none;",
    "  border-radius: 8px; padding: 6px 9px; font-size: 12px; cursor: pointer;",
    "}",
    ".ua-iconbtn:hover { background: rgba(255,255,255,.28); }",
    ".ua-messages {",
    "  flex: 1; overflow-y: auto; padding: 12px; background: #f5f7f8;",
    "  display: flex; flex-direction: column; gap: 8px;",
    "}",
    ".ua-msg {",
    "  max-width: 82%; padding: 9px 12px; border-radius: 12px; font-size: 14px;",
    "  line-height: 1.4; white-space: pre-wrap; word-wrap: break-word;",
    "}",
    ".ua-msg-user {",
    "  align-self: flex-end; background: var(--ua-accent); color: #fff;",
    "  border-bottom-right-radius: 4px;",
    "}",
    ".ua-msg-bot {",
    "  align-self: flex-start; background: #fff; color: #1a1f24;",
    "  border: 1px solid #e3e8ec; border-bottom-left-radius: 4px;",
    "}",
    ".ua-msg-error { background: #fff2f2; border-color: #f3c2c2; color: #8a1f1f; }",
    ".ua-typing { align-self: flex-start; display: flex; gap: 4px; padding: 10px 12px; }",
    ".ua-typing span {",
    "  width: 7px; height: 7px; border-radius: 50%; background: #9aa7b0;",
    "  animation: ua-bounce 1s infinite ease-in-out;",
    "}",
    ".ua-typing span:nth-child(2) { animation-delay: .15s; }",
    ".ua-typing span:nth-child(3) { animation-delay: .3s; }",
    "@keyframes ua-bounce {",
    "  0%, 80%, 100% { transform: translateY(0); opacity: .5; }",
    "  40% { transform: translateY(-5px); opacity: 1; }",
    "}",
    ".ua-form {",
    "  display: flex; gap: 8px; padding: 10px; background: #fff;",
    "  border-top: 1px solid #e3e8ec;",
    "}",
    ".ua-input {",
    "  flex: 1; border: 1px solid #d5dde3; border-radius: 20px; padding: 10px 14px;",
    "  font-size: 14px; outline: none; font-family: inherit; color: #1a1f24;",
    "}",
    ".ua-input:focus { border-color: var(--ua-accent); }",
    ".ua-send {",
    "  border: none; border-radius: 20px; background: var(--ua-accent); color: #fff;",
    "  padding: 0 16px; height: 40px; font-size: 14px; font-weight: 600; cursor: pointer;",
    "}",
    ".ua-send:disabled { opacity: .5; cursor: default; }",
    ".ua-foot { font-size: 10px; color: #98a4ad; text-align: center; padding: 0 0 8px; }"
  ].join("\n");

  shadow.innerHTML =
    "<style>:host{} .ua-root{--ua-accent:" +
    config.accent +
    ";} " +
    css +
    "</style>" +
    '<div class="ua-root">' +
    '  <div class="ua-panel ua-' +
    config.position +
    '" role="dialog" aria-label="' +
    config.title +
    '">' +
    '    <div class="ua-header">' +
    '      <div><div class="ua-title"></div><div class="ua-sub"></div></div>' +
    '      <div class="ua-actions">' +
    '        <button class="ua-iconbtn ua-new" type="button" title="Start a new chat">New</button>' +
    '        <button class="ua-iconbtn ua-close" type="button" title="Close" aria-label="Close chat">Close</button>' +
    "      </div>" +
    "    </div>" +
    '    <div class="ua-messages" role="log" aria-live="polite"></div>' +
    '    <form class="ua-form">' +
    '      <input class="ua-input" type="text" autocomplete="off" placeholder="Ask about UrbanFix..." aria-label="Message" />' +
    '      <button class="ua-send" type="submit">Send</button>' +
    "    </form>" +
    '    <div class="ua-foot">Powered by UrbanFix</div>' +
    "  </div>" +
    '  <button class="ua-launcher" type="button" aria-label="Open chat">' +
    '    <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    '      <path d="M21 11.5a8.5 8.5 0 0 1-12.2 7.7L3 21l1.8-5.8A8.5 8.5 0 1 1 21 11.5z"></path>' +
    "    </svg>" +
    "  </button>" +
    "</div>";

  var el = {
    panel: shadow.querySelector(".ua-panel"),
    title: shadow.querySelector(".ua-title"),
    sub: shadow.querySelector(".ua-sub"),
    messages: shadow.querySelector(".ua-messages"),
    form: shadow.querySelector(".ua-form"),
    input: shadow.querySelector(".ua-input"),
    send: shadow.querySelector(".ua-send"),
    launcher: shadow.querySelector(".ua-launcher"),
    close: shadow.querySelector(".ua-close"),
    newChat: shadow.querySelector(".ua-new")
  };

  el.title.textContent = config.title;
  el.sub.textContent = config.subtitle;

  var sessionId = loadSession();
  var busy = false;
  var greeted = false;

  // ---------------------------------------------------------------------
  // Rendering helpers
  // ---------------------------------------------------------------------
  function addMessage(role, text, isError) {
    var bubble = document.createElement("div");
    bubble.className =
      "ua-msg ua-msg-" + (role === "user" ? "user" : "bot") + (isError ? " ua-msg-error" : "");
    bubble.textContent = text;
    el.messages.appendChild(bubble);
    el.messages.scrollTop = el.messages.scrollHeight;
    return bubble;
  }

  var typingEl = null;

  function showTyping() {
    if (typingEl) return;
    typingEl = document.createElement("div");
    typingEl.className = "ua-typing";
    typingEl.innerHTML = "<span></span><span></span><span></span>";
    el.messages.appendChild(typingEl);
    el.messages.scrollTop = el.messages.scrollHeight;
  }

  function hideTyping() {
    if (typingEl && typingEl.parentNode) typingEl.parentNode.removeChild(typingEl);
    typingEl = null;
  }

  function setBusy(value) {
    busy = value;
    el.input.disabled = value;
    el.send.disabled = value;
  }

  function ensureGreeting() {
    if (greeted) return;
    greeted = true;
    addMessage("bot", config.greeting);
  }

  function openPanel() {
    el.panel.classList.add("ua-open");
    ensureGreeting();
    el.input.focus();
  }

  function closePanel() {
    el.panel.classList.remove("ua-open");
  }

  // ---------------------------------------------------------------------
  // Sending messages
  // ---------------------------------------------------------------------
  async function send(text) {
    addMessage("user", text);
    setBusy(true);
    showTyping();

    try {
      var response = await fetch(config.apiUrl + "/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId || undefined, message: text })
      });

      var data = null;
      try {
        data = await response.json();
      } catch (err) {
        data = null;
      }

      if (!response.ok) {
        if (response.status === 429) {
          throw new Error("You're sending messages too quickly. Please wait a moment.");
        }
        var detail = data && data.detail ? data.detail : "The assistant is unavailable right now.";
        throw new Error(detail);
      }

      if (data && data.session_id) {
        sessionId = data.session_id;
        saveSession(sessionId);
      }
      hideTyping();
      addMessage("bot", (data && data.reply) || "Sorry, I didn't get a response.");
    } catch (err) {
      hideTyping();
      addMessage(
        "bot",
        err && err.message
          ? err.message
          : "Sorry, I couldn't reach the assistant. Please try again.",
        true
      );
    } finally {
      setBusy(false);
      el.input.focus();
    }
  }

  el.form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (busy) return;
    var text = el.input.value.trim();
    if (!text) return;
    el.input.value = "";
    send(text);
  });

  el.launcher.addEventListener("click", function () {
    if (el.panel.classList.contains("ua-open")) closePanel();
    else openPanel();
  });

  el.close.addEventListener("click", closePanel);

  el.newChat.addEventListener("click", async function () {
    var old = sessionId;
    sessionId = null;
    saveSession(null);
    greeted = false;
    el.messages.innerHTML = "";
    ensureGreeting();
    if (old) {
      try {
        await fetch(config.apiUrl + "/session/" + encodeURIComponent(old) + "/reset", {
          method: "POST"
        });
      } catch (err) {
        /* best effort */
      }
    }
  });

  document.body.appendChild(host);
})();
