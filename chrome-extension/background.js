// Tern Bridge: lets the Tern program on this PC work in this Chrome, with your sign-ins.
// Adapted from the idea of Vani Bridge, with one difference that matters: any program could listen on
// Tern's port, so this extension obeys nothing until the other side proves it knows the shared secret
// in token.js (written by Tern on this PC, never published).
importScripts("token.js");  // defines TERN_TOKEN and TERN_PORT

const IDLE_DETACH_MS = 5000;
let ws = null;
let trusted = false;
let lastUse = 0;
const attached = new Set();

async function proof(text) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey("raw", enc.encode(TERN_TOKEN), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const mac = await crypto.subtle.sign("HMAC", key, enc.encode(text));
  return [...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

const randomHex = () => [...crypto.getRandomValues(new Uint8Array(16))].map((b) => b.toString(16).padStart(2, "0")).join("");

function connect() {
  if (ws && (ws.readyState === WebSocket.CONNECTING || ws.readyState === WebSocket.OPEN)) return;
  const socket = new WebSocket(`ws://127.0.0.1:${TERN_PORT}/tern`);
  const mine = randomHex();
  ws = socket;
  trusted = false;
  socket.onopen = () => socket.send(JSON.stringify({ type: "hello", nonce: mine }));
  socket.onmessage = async (event) => {
    let msg;
    try { msg = JSON.parse(event.data); } catch { return; }
    if (!trusted) {
      if (msg.type !== "auth" || msg.proof !== (await proof("server" + mine))) return socket.close();
      trusted = true;
      socket.send(JSON.stringify({ type: "auth", proof: await proof("client" + msg.nonce) }));
      return;
    }
    let reply;
    try {
      reply = { id: msg.id, ok: true, result: await handle(msg) };
    } catch (e) {
      reply = { id: msg.id, ok: false, error: String((e && e.message) || e) };
    }
    if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify(reply));
  };
  socket.onclose = () => { if (ws === socket) { ws = null; trusted = false; } };
  socket.onerror = () => {};
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab) throw new Error("No Chrome tab is open.");
  return tab;
}

async function attach(tabId) {
  if (attached.has(tabId)) return;
  await chrome.debugger.attach({ tabId }, "1.3");
  attached.add(tabId);
  await chrome.debugger.sendCommand({ tabId }, "Page.enable").catch(() => {});
}

// Only the few things Tern needs. There is deliberately no way to read cookies or saved passwords.
const ALLOWED = new Set(["Runtime.evaluate", "Input.dispatchMouseEvent", "Input.dispatchKeyEvent", "Input.insertText"]);

async function handle(msg) {
  lastUse = Date.now();
  if (msg.op === "tab") {
    const t = await activeTab();
    return { id: t.id, url: t.url, title: t.title, status: t.status };
  }
  if (msg.op === "open") {  // a new tab, so that nothing you were doing is replaced
    const t = await chrome.tabs.create({ url: msg.url, active: true });
    await chrome.windows.update(t.windowId, { focused: true });
    return { id: t.id };
  }
  if (msg.op === "focus") {
    const t = await activeTab();
    await chrome.windows.update(t.windowId, { focused: true });
    return {};
  }
  if (msg.op === "cdp" && ALLOWED.has(msg.method)) {
    const tabId = (await activeTab()).id;
    await attach(tabId);
    return await chrome.debugger.sendCommand({ tabId }, msg.method, msg.params || {});
  }
  throw new Error("Tern Bridge does not do that.");
}

// A page dialog freezes the tab. Plain alerts are closed; "are you sure?" boxes are answered no.
chrome.debugger.onEvent.addListener((source, method, params) => {
  if (method !== "Page.javascriptDialogOpening") return;
  const accept = params.type === "alert";
  chrome.debugger.sendCommand({ tabId: source.tabId }, "Page.handleJavaScriptDialog", { accept }).catch(() => {});
});

setInterval(() => {
  if (ws && ws.readyState === WebSocket.OPEN) { if (trusted) ws.send('{"type":"ping"}'); }
  else connect();
  if (attached.size && Date.now() - lastUse > IDLE_DETACH_MS) {
    for (const tabId of [...attached]) {
      attached.delete(tabId);
      chrome.debugger.detach({ tabId }).catch(() => {});
    }
  }
}, 2000);
chrome.alarms.create("tern-keepalive", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
chrome.debugger.onDetach.addListener((src) => attached.delete(src.tabId));
connect();
