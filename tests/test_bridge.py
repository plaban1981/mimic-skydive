"""The Chrome bridge: a real extension in a throwaway test browser, never your Chrome."""
import json
import os
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tern import instant, safety
from tern.bridge import EXTENSION, Bridge, extension_id, shared_secret
from tern.desktop import EscTwice
from tern.schema import Element, Selector, Snapshot, Step

PAGE = """<title>Practice</title><h1>Sign in</h1><label for=n>Name</label><input id=n value=old>
<input type=password aria-label=Secret value=hunter2><div style=height:2000px></div>
<p role=status id=s></p>
<button onclick="document.getElementById('s').textContent='Saved '+document.getElementById('n').value">Save</button>"""


def test_browser():
    """Any Chromium that Playwright has downloaded, newest first."""
    found = sorted(Path(os.environ.get("LOCALAPPDATA", ""), "ms-playwright").glob("chromium-*/chrome-win*/chrome.exe"),
                   key=lambda p: int(p.parts[-3].split("-")[1]))
    if not found:
        pytest.skip("no test browser: run  playwright install chromium")
    return str(found[-1])


test_browser.__test__ = False


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def copy_extension(tmp_path, port):
    folder = tmp_path / "extension"
    shutil.copytree(EXTENSION, folder, ignore=shutil.ignore_patterns("token.js"))
    shared_secret(folder, port)
    return folder


def test_the_secret_is_kept_between_runs(tmp_path):
    folder = copy_extension(tmp_path, 1)
    assert shared_secret(folder, 1) == shared_secret(folder, 1) and len(extension_id(folder)) == 32


@pytest.mark.parametrize("origin_ok, secret_ok", [(True, False), (False, True)])
def test_strangers_are_not_accepted(tmp_path, origin_ok, secret_ok):
    from websockets.sync.client import connect
    port = free_port()
    bridge = Bridge(port, copy_extension(tmp_path, port))
    origin = bridge.origin if origin_ok else "https://evil.example"
    try:
        with connect(f"ws://127.0.0.1:{port}/tern", origin=origin) as ws:
            ws.send(json.dumps({"type": "hello", "nonce": "1"}))
            challenge = json.loads(ws.recv(timeout=3))
            ws.send(json.dumps({"type": "auth", "proof": "wrong" if not secret_ok else bridge._proof("client" + challenge["nonce"])}))
            time.sleep(0.3)
    except Exception:
        pass
    assert not bridge.connected()


def test_the_real_extension_reads_types_and_clicks(tmp_path):
    from playwright.sync_api import sync_playwright

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE.encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = free_port()
    folder = copy_extension(tmp_path, port)
    bridge = Bridge(port, folder)
    with sync_playwright() as p:  # Playwright's own Chromium: branded Chrome no longer loads extensions this way
        browser = p.chromium.launch_persistent_context(
            str(tmp_path / "profile"), headless=False, executable_path=test_browser(),
            args=["--headless=new", f"--disable-extensions-except={folder}", f"--load-extension={folder}"])
        try:
            browser.pages[0].goto("about:blank")
            done = []

            def work():
                try:
                    assert bridge.wait(30), "the extension did not connect"
                    assert bridge.goto(f"http://127.0.0.1:{server.server_port}").proof == "verified"
                    screen = bridge.snapshot()
                    assert "Practice" in screen.window and "hunter2" not in screen.render()
                    box = next(e for e in screen.elements if e.role == "Edit" and e.name == "Name")
                    bridge.perform(Step(kind="type", text="Asha", selector=Selector(role="Edit", name="Name")), box)
                    secret = next(e for e in screen.elements if e.password)
                    with pytest.raises(ValueError):
                        bridge.perform(Step(kind="type", text="x"), secret)
                    for _ in range(6):  # the button is far below the fold, and the cursor is still in the name box
                        button = next((e for e in bridge.snapshot().elements if e.name == "Save"), None)
                        if button:
                            break
                        bridge.perform(Step(kind="keys", text="pagedown"), None)
                    assert button, bridge.snapshot().render()
                    bridge.perform(Step(kind="click"), button)
                    after = bridge.snapshot().render()
                    assert "Saved Asha" in after, after
                    done.append(True)
                except Exception as error:
                    done.append(error)

            worker = threading.Thread(target=work, daemon=True)
            worker.start()
            deadline = time.time() + 90
            while worker.is_alive() and time.time() < deadline:
                browser.pages[0].wait_for_timeout(100)  # lets Playwright keep the browser's events moving
            assert done == [True], done
        finally:
            browser.close()
            server.shutdown()


@pytest.mark.parametrize("command, keys", [("Scroll down.", "pagedown"), ("next tab", "ctrl+tab"), ("zoom in", "ctrl+="),
                                           ("go back", "alt+left"), ("close this tab", "ctrl+w")])
def test_freefall_style_commands(command, keys):
    assert instant.match(command)[0].text == keys


def test_closing_a_tab_asks_and_granting_access_asks():
    screen = Snapshot(window="x", elements=[Element(id=1, role="Button", name="Authorize app"),
                                            Element(id=2, role="Button", name="Continue with Google"),
                                            Element(id=3, role="Button", name="Allow")])
    assert safety.rules(Step(kind="keys", text="ctrl+w"), screen, []).decision == "confirm"
    for name, decision in (("Authorize app", "confirm"), ("Allow", "confirm"), ("Continue with Google", "allow")):
        step = Step(kind="click", selector=Selector(role="Button", name=name))
        assert safety.rules(step, screen, []).decision == decision


def test_escape_twice_stops_and_once_does_not():
    presses = iter([True, False, False, True, False, True])
    esc = EscTwice(lambda: next(presses))
    assert not esc.poll(0.0) and not esc.poll(0.1) and not esc.poll(1.5)
    assert not esc.poll(2.0) and not esc.poll(2.1)  # a second press, but long after the first
    assert esc.poll(2.5)
