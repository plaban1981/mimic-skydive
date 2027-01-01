"""Lesson 2: the browser. Same idea as the desktop: read the page as a numbered list, act, check.

Tern opens its own Chrome window with its own profile (data/chrome-profile), because Chrome does not allow
remote control of your normal profile. Sign in to GitHub and Gmail there once, by hand: Tern never types
passwords. While that window is open, other programs on this PC could also control it through the local
debugging port, so close it when you are done.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .schema import Element, Result, Snapshot, Step

PORT = 9333
SITES = {"github": "https://github.com", "gmail": "https://mail.google.com", "google": "https://www.google.com",
         "youtube": "https://www.youtube.com", "linkedin": "https://www.linkedin.com",
         "google drive": "https://drive.google.com", "google calendar": "https://calendar.google.com",
         "git hub": "https://github.com", "g mail": "https://mail.google.com",
         "openrouter": "https://openrouter.ai", "pinecone": "https://app.pinecone.io"}
_HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+(:\d+)?([/?#].*)?", re.I)

_SNAPSHOT_JS = r"""
() => {
  const sel = 'a[href],button,input:not([type=hidden]),textarea,select,summary,h1,h2,h3,[role=alert],[role=status],' +
    '[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=heading],' +
    '[role=combobox],[role=textbox],[role=option],[contenteditable=""],[contenteditable=true]';
  document.querySelectorAll('[data-tern-id]').forEach(e => e.removeAttribute('data-tern-id'));
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || r.bottom < 0 || r.top > innerHeight || r.right < 0 || r.left > innerWidth) continue;
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0 || el.disabled) continue;
    const tag = el.tagName.toLowerCase(), type = (el.getAttribute('type') || '').toLowerCase();
    const aria = el.getAttribute('role');
    const textInput = tag === 'textarea' || el.isContentEditable ||
      (tag === 'input' && !['checkbox','radio','submit','button','file','range','color','image','reset'].includes(type));
    let role = 'Button';
    if (textInput || aria === 'textbox') role = 'Edit';
    else if (aria === 'checkbox' || type === 'checkbox') role = 'CheckBox';
    else if (aria === 'radio' || type === 'radio') role = 'RadioButton';
    else if (aria === 'combobox' || tag === 'select') role = 'ComboBox';
    else if (aria === 'tab') role = 'TabItem';
    else if (aria === 'menuitem') role = 'MenuItem';
    else if (aria === 'option') role = 'ListItem';
    else if (aria === 'link' || tag === 'a') role = 'Hyperlink';
    else if (['h1','h2','h3'].includes(tag) || ['alert','status','heading'].includes(aria)) role = 'Text';
    const secret = type === 'password' || (el.getAttribute('autocomplete') || '').startsWith('cc-');
    let name = el.getAttribute('aria-label') || (textInput ? '' : el.innerText) || el.getAttribute('placeholder') ||
      el.getAttribute('title') || el.getAttribute('alt') || el.getAttribute('name') || '';
    if (!name && tag === 'input') name = (el.labels && el.labels[0] ? el.labels[0].innerText : '') ||
      (['submit','button','reset'].includes(type) ? el.value : '');
    name = name.replace(/\s+/g, ' ').trim().slice(0, 100);
    const value = secret ? '' : textInput ? (el.value !== undefined ? el.value : el.innerText || '') : '';
    if (!name && !value && role !== 'Edit') continue;
    const id = out.length + 1;
    el.setAttribute('data-tern-id', String(id));
    out.push({id, role, name, value: value.slice(0, 2000), password: secret});
    if (out.length >= 150) break;
  }
  return {title: document.title, host: location.host, items: out};
}
"""


def to_url(target: str) -> str:
    """'github' / 'example.com' / 'best python books' -> an http(s) address. Anything else is refused."""
    text = target.strip()
    known = SITES.get(text.lower())
    if known:
        return known
    if re.match(r"https?://", text, re.I):
        return text
    if _HOST.fullmatch(text):
        return "https://" + text
    if re.match(r"[a-z][a-z0-9+.-]*:", text, re.I):  # file:, javascript:, chrome:, data: ...
        raise ValueError(f"I only open web pages, not {text.split(':')[0]}: addresses")
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(text)


def draft_url(to: str, subject: str, body: str) -> str:
    """Gmail's own 'compose' address: the draft arrives filled in, and nothing is sent."""
    query = urllib.parse.urlencode({"view": "cm", "fs": "1", "to": to, "su": subject, "body": body},
                                   quote_via=urllib.parse.quote)
    return "https://mail.google.com/mail/?" + query


def playwright_key(combo: str) -> str:
    names = {"ctrl": "Control", "alt": "Alt", "shift": "Shift", "enter": "Enter", "tab": "Tab", "esc": "Escape",
             "delete": "Delete", "backspace": "Backspace", "space": "Space", "up": "ArrowUp", "down": "ArrowDown",
             "left": "ArrowLeft", "right": "ArrowRight", "home": "Home", "end": "End",
             "pageup": "PageUp", "pagedown": "PageDown"}
    parts = [p.strip() for p in combo.split("+") if p.strip()]
    out = []
    for part in parts:
        low = part.lower()
        if low in names:
            out.append(names[low])
        elif len(low) == 1:
            out.append(low)
        elif low.startswith("f") and low[1:].isdigit():
            out.append(low.upper())
        else:
            raise ValueError(f"unknown key {part!r}")
    return "+".join(out)


def _alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as reply:
            return "webSocketDebuggerUrl" in json.loads(reply.read())
    except Exception:
        return False


class Chrome:
    """Use through OnOneThread: Playwright only works on the thread that started it."""

    def __init__(self, profile: Path, port: int = PORT, headless: bool = False):
        self.profile, self.port, self.headless = Path(profile), port, headless
        self._pw = self._context = self.page = None

    def _launch(self) -> None:
        import os
        roots = (os.environ.get(n, "") for n in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"))
        exe = next((p for r in roots if r and (p := Path(r) / "Google/Chrome/Application/chrome.exe").is_file()), None)
        if exe is None:
            raise FileNotFoundError("Google Chrome was not found")
        self.profile.mkdir(parents=True, exist_ok=True)
        args = [str(exe), f"--remote-debugging-port={self.port}", f"--user-data-dir={self.profile.resolve()}",
                "--no-first-run", "--no-default-browser-check"] + (["--headless=new"] if self.headless else [])
        subprocess.Popen(args, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        deadline = time.time() + 20
        while not _alive(self.port):
            if time.time() > deadline:
                raise RuntimeError("Chrome did not open in time")
            time.sleep(0.3)

    def _active(self):
        if self._context is not None and not _alive(self.port):  # the window was closed
            self.close()
        if self._context is None:
            from playwright.sync_api import sync_playwright
            if not _alive(self.port):
                self._launch()
            self._pw = sync_playwright().start()
            browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}")
            self._context = browser.contexts[0]
            self._context.on("page", lambda page: setattr(self, "page", page))  # follow new tabs
        if self.page is None or self.page.is_closed():
            self.page = self._context.pages[-1] if self._context.pages else self._context.new_page()
        return self.page

    def close(self) -> None:
        """Disconnect. The Chrome window stays open."""
        try:
            if self._pw:
                self._pw.stop()
        except Exception:
            pass
        self._pw = self._context = self.page = None

    def snapshot(self) -> Snapshot:
        page = self._active()
        for attempt in range(4):
            try:
                page.wait_for_load_state("domcontentloaded", timeout=5000)
                data = page.evaluate(_SNAPSHOT_JS)
                break
            except Exception:  # the page moved while we were reading it
                if attempt == 3:
                    return Snapshot(window=f"Loading ({urllib.parse.urlsplit(page.url).netloc}) - Tern browser")
                time.sleep(0.5)
        return Snapshot(window=f"{data['title']} ({data['host']}) - Tern browser",
                        elements=[Element(**item) for item in data["items"]])

    def focus(self) -> None:
        self._active().bring_to_front()

    def goto(self, target: str) -> Result:
        url = to_url(target)
        page = self._active()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.bring_to_front()
        wanted = urllib.parse.urlsplit(url).netloc.removeprefix("www.")
        got = urllib.parse.urlsplit(page.url).netloc.removeprefix("www.")
        if got == "github.com" and not page.evaluate(
                "() => (document.querySelector('meta[name=user-login]') || {}).content || ''"):
            return Result("verified", "GitHub is open, but not signed in to your account. "
                                      "Sign in once in this window and I will remember it.")
        if got.endswith(wanted):
            return Result("verified", f"{got} is open.", routine=True)
        return Result("unproven", f"I asked for {wanted} but the page is on {got}. You may need to sign in.")

    def draft(self, to: str, subject: str, body: str) -> Result:
        page = self._active()
        page.goto(draft_url(to, subject, body), wait_until="domcontentloaded", timeout=30000)
        page.bring_to_front()
        first_line = next((line.strip() for line in body.splitlines() if line.strip()), subject)[:60]
        deadline = time.time() + 10
        while time.time() < deadline:
            if "accounts.google.com" in page.url:
                raise RuntimeError("Gmail wants you to sign in. Sign in once in the Tern browser, then ask again")
            if first_line and any(first_line in (e.value or "") for e in self.snapshot().elements):
                return Result("verified", "The draft is on screen. I did not send it.")
            time.sleep(0.5)
        return Result("unproven", "I opened a Gmail draft but could not read it back. Please check it. Not sent.")

    def highlight(self, element: Element, seconds: float = 3.0) -> None:
        target = self._active().locator(f'[data-tern-id="{element.id}"]').first
        target.evaluate("""(el, ms) => { const old = el.style.outline; el.style.outline = '5px solid #e8462e';
            setTimeout(() => { el.style.outline = old; }, ms); }""", int(seconds * 1000))

    def perform(self, step: Step, element: Element | None) -> Result | None:
        page = self._active()
        if step.kind == "goto":
            return self.goto(step.text)
        if step.kind == "draft_email":
            return self.draft(step.to, step.subject, step.text)
        if step.kind == "wait":
            time.sleep(min(float(step.text or 1), 10))
            return None
        target = None
        if element is not None:
            target = page.locator(f'[data-tern-id="{element.id}"]').first
        if step.kind in ("click", "double_click"):
            if target is None:
                raise ValueError("a click needs an element")
            (target.click if step.kind == "click" else target.dblclick)(timeout=7000)
            time.sleep(0.8)  # let a navigation start before the next look
        elif step.kind == "type":
            if target is None:
                page.keyboard.type(step.text, delay=5)
            else:
                target.fill(step.text, timeout=5000)
        elif step.kind == "keys":
            page.keyboard.press(playwright_key(step.text))
            time.sleep(0.5)
        else:
            raise ValueError(f"the browser cannot {step.kind}")
        return None


class MyBrowser:
    """TERN_BROWSER=mine: open pages in your everyday browser, where you are already signed in.

    Tern does not control that browser from inside. It opens the address, then works with the window the
    same way it works with any Windows app (the accessibility tree), so it can prove less."""

    def __init__(self, desktop, opener=None, wait: float = 8.0, settle: float = 2.0):
        import os
        self.desktop, self.opener, self.wait = desktop, opener or os.startfile, wait
        self.settle = settle

    def _until(self, found) -> bool:
        deadline = time.time() + self.wait
        while True:
            if found(self.desktop.snapshot()):
                return True
            if time.time() > deadline:
                return False
            time.sleep(0.5)

    def perform(self, step: Step, element: Element | None) -> Result:
        if step.kind == "goto":
            url = to_url(step.text)  # http and https only, so this can only ever open a web page
            host = urllib.parse.urlsplit(url).netloc.removeprefix("www.")
            name = "gmail" if host == "mail.google.com" else host.split(".")[0]
            before = self.desktop.snapshot().window
            titles = getattr(self.desktop, "window_titles", lambda: [])
            already = set(titles())
            self.opener(url)

            def arrived(screen) -> bool:
                # the title must have CHANGED to it: a tab that already said "GitHub" proves nothing
                if screen.window != before and name in screen.window.lower():
                    return True
                # Windows may leave the browser behind the window you are in: look there, and bring it up
                for title in titles():
                    if (title not in already and name in title.lower()
                            and any(b in title for b in ("Chrome", "Edge", "Firefox", "Brave"))):
                        self.desktop.bring(title)
                        return True
                return False

            if self._until(arrived):
                time.sleep(self.settle)  # the title arrives before the page does
                return Result("verified", f"I opened {host} in your browser.", routine=True)
            return Result("unproven", f"I asked your browser to open {host}. Please check it.")
        self.opener(draft_url(step.to, step.subject, step.text))
        first = next((line.strip() for line in step.text.splitlines() if line.strip()), step.subject)[:40]
        if first and self._until(lambda screen: any(first in e.value for e in screen.elements)):
            return Result("verified", "The draft is on screen in your Gmail. I did not send it.")
        return Result("unproven", "I asked your browser for a Gmail draft. Please check it. I did not send it.")


class OnOneThread:
    """Sends every call to one thread that lives as long as Tern does."""

    def __init__(self, target):
        self._target = target
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tern-browser")

    def __getattr__(self, name):
        method = getattr(self._target, name)
        return lambda *args, **kwargs: self._thread.submit(method, *args, **kwargs).result()
