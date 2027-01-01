"""TERN_BROWSER=chrome: work inside your everyday Chrome, with your sign-ins, through the Tern Bridge
extension in chrome-extension/.

Tern listens on 127.0.0.1 only. Both sides must prove they know a secret kept in the extension folder
before anything is done. The extension can act on any tab of that Chrome profile, so your blocked list
applies here as it does to windows, and sending, deleting and buying still ask first.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import itertools
import json
import re
import secrets
import threading
import time
import urllib.parse
from pathlib import Path

from .schema import Element, Result, Snapshot, Step
from .web import _SNAPSHOT_JS, draft_url, playwright_key, to_url

PORT = 47831
EXTENSION = Path(__file__).resolve().parent.parent / "chrome-extension"

_KEYS = {"Enter": (13, "\r"), "Tab": (9, ""), "Escape": (27, ""), "Backspace": (8, ""), "Delete": (46, ""),
         "ArrowUp": (38, ""), "ArrowDown": (40, ""), "ArrowLeft": (37, ""), "ArrowRight": (39, ""),
         "PageUp": (33, ""), "PageDown": (34, ""), "Home": (36, ""), "End": (35, ""), "Space": (32, " ")}
_MODIFIERS = {"Alt": 1, "Control": 2, "Meta": 4, "Shift": 8}


def extension_id(folder: Path = EXTENSION) -> str:
    """Chrome derives the id from the public key in the manifest."""
    import base64
    key = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["key"]
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return "".join(chr(ord("a") + int(c, 16)) for c in digest)


def shared_secret(folder: Path = EXTENSION, port: int = PORT) -> str:
    """Made once on this PC. The extension reads it from token.js, which git ignores."""
    path = folder / "token.js"
    try:
        found = re.search(r'TERN_TOKEN = "([0-9a-f]{64})"', path.read_text(encoding="utf-8"))
    except OSError:
        found = None
    token = found.group(1) if found else secrets.token_hex(32)
    path.write_text(f'const TERN_TOKEN = "{token}";\nconst TERN_PORT = {port};\n', encoding="utf-8")
    return token


class Bridge:
    """The same methods as web.Chrome, so the agent can use either."""

    def __init__(self, port: int = PORT, folder: Path = EXTENSION):
        self.token = shared_secret(folder, port)
        self.origin = f"chrome-extension://{extension_id(folder)}"
        self.port = port
        self._link = None
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future] = {}
        self._loop = asyncio.new_event_loop()
        ready, failed = threading.Event(), []
        threading.Thread(target=self._run, args=(ready, failed), daemon=True, name="tern-bridge").start()
        ready.wait(10)
        if failed:
            raise failed[0]

    # ---------------- the connection ----------------
    def _proof(self, text: str) -> str:
        return hmac.new(self.token.encode(), text.encode(), hashlib.sha256).hexdigest()

    def _run(self, ready: threading.Event, failed: list) -> None:
        async def serve():
            from websockets.asyncio.server import serve as websocket_server
            async with websocket_server(self._handle, "127.0.0.1", self.port, origins=[self.origin],
                                        max_size=8 * 2**20):
                ready.set()
                await asyncio.Future()

        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(serve())
        except Exception as error:  # e.g. another Tern already has the port
            failed.append(error)
            ready.set()

    async def _handle(self, socket) -> None:
        try:
            hello = json.loads(await asyncio.wait_for(socket.recv(), 5))
            mine = secrets.token_hex(16)
            await socket.send(json.dumps({"type": "auth", "proof": self._proof("server" + str(hello["nonce"])),
                                          "nonce": mine}))
            reply = json.loads(await asyncio.wait_for(socket.recv(), 5))
            if not hmac.compare_digest(str(reply.get("proof", "")), self._proof("client" + mine)):
                return
            self._link = socket
            async for raw in socket:
                message = json.loads(raw)
                future = self._waiting.pop(message.get("id"), None)
                if future and not future.done():
                    if message.get("ok"):
                        future.set_result(message.get("result"))
                    else:
                        future.set_exception(RuntimeError(message.get("error", "Chrome refused")))
        except Exception:
            pass
        finally:
            if self._link is socket:
                self._link = None

    def connected(self) -> bool:
        return self._link is not None

    def wait(self, seconds: float) -> bool:
        deadline = time.time() + seconds
        while not self.connected() and time.time() < deadline:
            time.sleep(0.2)
        return self.connected()

    def _call(self, op: str, timeout: float = 20, **fields):
        link = self._link
        if link is None:
            raise RuntimeError("Chrome is not connected: load the Tern Bridge extension (docs/lessons-1-3.md)")

        async def send():
            number = next(self._ids)
            future = self._loop.create_future()
            self._waiting[number] = future
            await link.send(json.dumps({"id": number, "op": op, **fields}))
            return await future

        return asyncio.run_coroutine_threadsafe(send(), self._loop).result(timeout)

    def _cdp(self, method: str, **params):
        return self._call("cdp", method=method, params=params)

    def _js(self, function: str, *args):
        expression = f"({function})({', '.join(json.dumps(a) for a in args)})"
        reply = self._cdp("Runtime.evaluate", expression=expression, returnByValue=True)
        if reply.get("exceptionDetails"):
            raise RuntimeError("the page script failed")
        return reply["result"].get("value")

    # ---------------- the same surface as web.Chrome ----------------
    def close(self) -> None:
        pass  # Chrome is yours and stays open

    def focus(self) -> None:
        self._call("focus")

    def _tab(self) -> dict:
        return self._call("tab")

    def _settle(self, seconds: float = 10) -> None:
        deadline = time.time() + seconds
        while time.time() < deadline and self._tab().get("status") != "complete":
            time.sleep(0.3)

    def snapshot(self) -> Snapshot:
        url = self._tab().get("url", "")
        host = urllib.parse.urlsplit(url).netloc
        if not url.startswith(("http://", "https://")):
            return Snapshot(window=f"A Chrome page Tern cannot read ({host or 'new tab'}) - your Chrome")
        for attempt in range(4):
            try:
                self._settle(5)
                data = self._js(_SNAPSHOT_JS)
                break
            except RuntimeError:  # the page moved while we were reading it
                if attempt == 3:
                    return Snapshot(window=f"Loading ({host}) - your Chrome")
                time.sleep(0.5)
        return Snapshot(window=f"{data['title']} ({data['host']}) - your Chrome",
                        elements=[Element(**item) for item in data["items"]])

    def goto(self, target: str) -> Result:
        url = to_url(target)
        self._call("open", url=url)
        time.sleep(0.5)
        self._settle()
        wanted = urllib.parse.urlsplit(url).netloc.removeprefix("www.")
        got = urllib.parse.urlsplit(self._tab().get("url", "")).netloc.removeprefix("www.")
        if got.endswith(wanted):
            return Result("verified", f"I opened {got} in your Chrome.", routine=True)
        return Result("unproven", f"I asked for {wanted} but the page is on {got}. You may need to sign in.")

    def draft(self, to: str, subject: str, body: str) -> Result:
        self._call("open", url=draft_url(to, subject, body))
        first = next((line.strip() for line in body.splitlines() if line.strip()), subject)[:60]
        deadline = time.time() + 15
        while time.time() < deadline:
            time.sleep(0.7)
            if first and any(first in e.value for e in self.snapshot().elements):
                return Result("verified", "The draft is on screen in your Gmail. I did not send it.")
        return Result("unproven", "I opened a Gmail draft but could not read it back. Please check it. Not sent.")

    def _target(self, element: Element, then: str):
        """Find the element the last snapshot numbered, scroll it into view, and do something with it."""
        found = self._js("(id) => { const el = document.querySelector(`[data-tern-id=\"${id}\"]`); "
                         "if (!el) return null; el.scrollIntoView({block: 'center', inline: 'center'}); " + then + " }",
                         element.id)
        if found is None:
            raise LookupError("the element is no longer on the page")
        return found

    def highlight(self, element: Element, seconds: float = 3.0) -> None:
        self._target(element, "const old = el.style.outline; el.style.outline = '5px solid #e8462e'; "
                              f"setTimeout(() => {{ el.style.outline = old; }}, {int(seconds * 1000)}); return true;")

    def _click(self, element: Element, count: int) -> None:
        point = self._target(element, "const r = el.getBoundingClientRect(); "
                                      "return {x: r.left + r.width / 2, y: r.top + r.height / 2};")
        for number in range(1, count + 1):
            for kind in ("mousePressed", "mouseReleased"):
                self._cdp("Input.dispatchMouseEvent", type=kind, x=point["x"], y=point["y"], button="left",
                          clickCount=number)

    def _press(self, combo: str) -> None:
        *modifiers, key = playwright_key(combo).split("+")
        flags = sum(_MODIFIERS[m] for m in modifiers)
        code, text = _KEYS.get(key, (None, ""))
        if code is None:
            if len(key) == 1:
                code, text = ord(key.upper()), "" if flags & 3 else key
            else:
                code, text = 111 + int(key[1:]), ""  # F1 is 112
        for kind in ("keyDown" if text else "rawKeyDown", "keyUp"):
            self._cdp("Input.dispatchKeyEvent", type=kind, key=" " if key == "Space" else key, modifiers=flags,
                      windowsVirtualKeyCode=code, **({"text": text} if text and kind == "keyDown" else {}))

    def perform(self, step: Step, element: Element | None) -> Result | None:
        if step.kind == "goto":
            return self.goto(step.text)
        if step.kind == "draft_email":
            return self.draft(step.to, step.subject, step.text)
        if step.kind == "wait":
            time.sleep(min(float(step.text or 1), 10))
        elif step.kind in ("click", "double_click"):
            if element is None:
                raise ValueError("a click needs an element")
            self._click(element, 2 if step.kind == "double_click" else 1)
            time.sleep(0.8)  # let a navigation start before the next look
        elif step.kind == "type":
            if element is not None:
                refused = self._target(element, """
                    const secret = el.type === 'password' || (el.getAttribute('autocomplete') || '').startsWith('cc-')
                      || el.autocomplete === 'one-time-code';
                    if (secret) return 'secret';
                    el.focus();
                    if (el.select) el.select(); else document.getSelection().selectAllChildren(el);
                    return 'ready';""")
                if refused == "secret":
                    raise ValueError("Tern never types passwords, codes or card numbers")
            self._cdp("Input.insertText", text=step.text)
        elif step.kind == "keys" and step.text.lower() in ("pagedown", "pageup"):
            # the wheel scrolls even when the cursor is in a text box, where the key would only move it
            size = self._js("() => ({x: innerWidth / 2, y: innerHeight / 2})")
            self._cdp("Input.dispatchMouseEvent", type="mouseWheel", x=size["x"], y=size["y"], deltaX=0,
                      deltaY=(1 if step.text.lower() == "pagedown" else -1) * size["y"] * 1.6)
            time.sleep(0.5)
        elif step.kind == "keys":
            self._press(step.text)
            time.sleep(0.5)
        else:
            raise ValueError(f"the browser cannot {step.kind}")
        return None
