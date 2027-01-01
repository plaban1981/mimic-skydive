"""The hands and eyes on Windows, through UI Automation (the tree screen readers use).

No screenshots: we read names, roles and values as text. That is cheap and precise, but apps that
draw their own pixels (games, canvases, some video editors) show nothing here.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import time
from ctypes import wintypes

import uiautomation as auto

from .schema import Element, Snapshot, Step

ACTIONABLE = {"Button", "MenuItem", "Edit", "Document", "ComboBox", "CheckBox", "RadioButton",
              "TabItem", "ListItem", "TreeItem", "Hyperlink", "SplitButton", "Slider", "Text"}
MAX_ELEMENTS = 150
APPS = {"notepad": "notepad.exe", "calc": "calc.exe", "calculator": "calc.exe", "paint": "mspaint.exe",
        "explorer": "explorer.exe", "edge": "msedge.exe", "msedge": "msedge.exe", "chrome": "chrome.exe",
        "code": "code", "vscode": "code", "vs code": "code", "visual studio code": "code"}
# Part of the window title each app shows, used to bring it to the front after starting it.
WINDOW_TITLES = {"notepad": "Notepad", "calc": "Calculator", "calculator": "Calculator", "paint": "Paint",
                 "edge": "Edge", "msedge": "Edge", "chrome": "Chrome",
                 "code": "Visual Studio Code", "vscode": "Visual Studio Code", "vs code": "Visual Studio Code",
                 "visual studio code": "Visual Studio Code"}
_SPECIAL = {"pageup": "{PageUp}", "pagedown": "{PageDown}", "enter": "{Enter}", "tab": "{Tab}", "esc": "{Esc}", "delete": "{Delete}", "space": "{Space}",
            "backspace": "{Back}", "up": "{Up}", "down": "{Down}", "left": "{Left}", "right": "{Right}",
            "home": "{Home}", "end": "{End}"}
_MODIFIERS = {"ctrl": "{Ctrl}", "alt": "{Alt}", "shift": "{Shift}", "win": "{Win}"}


def vs_code() -> str:
    """Code.exe itself: the `code` on the PATH is a batch file that needs a shell."""
    command = shutil.which("code")
    if command:
        program = os.path.join(os.path.dirname(os.path.dirname(command)), "Code.exe")
        if os.path.isfile(program):
            return program
    raise FileNotFoundError("I could not find VS Code on this PC")


def to_sendkeys(combo: str) -> str:
    """'ctrl+shift+p' -> '{Ctrl}{Shift}p' (the uiautomation key syntax)."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    out = ""
    for p in parts:
        if p in _MODIFIERS:
            out += _MODIFIERS[p]
        elif p in _SPECIAL:
            out += _SPECIAL[p]
        elif p.startswith("f") and p[1:].isdigit():
            out += "{F%s}" % p[1:]
        elif len(p) == 1:
            out += p
        else:
            raise ValueError(f"unknown key {p!r}")
    return out


def escape(text: str) -> str:
    """Braces are commands for SendKeys, so literal braces must be doubled."""
    return "".join({"{": "{{}", "}": "{}}"}.get(c, c) for c in text).replace("\n", "{Enter}")


class EscTwice:
    """Freefall's kill switch: press Esc twice within a second, in any app, to stop."""

    def __init__(self, pressed=None):
        self.pressed = pressed or (lambda: bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000))
        self.stopped, self._was, self._last = False, False, float("-inf")

    def poll(self, now: float | None = None) -> bool:
        down, now = self.pressed(), time.time() if now is None else now
        if down and not self._was:
            if now - self._last <= 1.0:
                self.stopped = True
            self._last = now
        self._was = down
        return self.stopped


def mouse_in_corner() -> bool:
    """Kill switch: park the mouse in the top-left corner of the screen to stop the agent."""
    point = wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    return point.x <= 3 and point.y <= 3


class UiaDesktop:
    def __init__(self, teach: bool = False):
        self.teach = teach
        self.own_window = 0  # set in hands-free mode
        self._controls: dict[int, auto.Control] = {}
        self._windows: dict[str, auto.Control] = {}  # title -> window, so we can return to it
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # so highlight boxes land on the right pixels
        except Exception:
            pass
        auto.SetGlobalSearchTimeout(2)

    def _window(self) -> auto.Control:
        return auto.GetForegroundControl().GetTopLevelControl()

    def front_title(self) -> str:
        return self._window().Name or ""

    def snapshot(self) -> Snapshot:
        window = self._window()
        self._windows[window.Name or ""] = window
        if self.own_window and window.NativeWindowHandle == self.own_window:
            # Tern's own terminal holds your commands and file paths: nothing in it is read or sent.
            return Snapshot(window="Tern's own terminal")
        # A page that is still loading can fail the walk itself, not just one element: read it once more.
        for attempt in (1, 2):
            self._controls, elements = {}, []
            try:
                self._read(window, elements)
                break
            except Exception as error:
                if attempt == 1:
                    time.sleep(1.0)
                else:
                    print(f"(the window kept changing; I could only read part of it: {type(error).__name__})")
        return Snapshot(window=window.Name or "", elements=elements)

    def _read(self, window: auto.Control, elements: list[Element]) -> None:
        deadline = time.time() + 2.5
        for control, _depth in auto.WalkControl(window, maxDepth=25):
            if len(elements) >= MAX_ELEMENTS or time.time() > deadline:
                break
            try:
                role = control.ControlTypeName.removesuffix("Control")
                if role not in ACTIONABLE or control.IsOffscreen:
                    continue
                password = bool(control.IsPassword) if role == "Edit" else False
                name = " ".join((control.Name or "").split())
                value = "" if password else self._value(control, role)
                if not name and not value and role not in ("Edit", "Document"):
                    continue
                number = len(elements) + 1
                self._controls[number] = control
                elements.append(Element(id=number, role=role, name=name[:100], value=value[:2000],
                                        password=password))
            except Exception:
                continue  # elements vanish while we walk; skip them

    @staticmethod
    def _value(control: auto.Control, role: str) -> str:
        if role not in ("Edit", "Document", "ComboBox"):
            return ""
        for pattern_id, read in ((auto.PatternId.ValuePattern, lambda p: p.Value),
                                 (auto.PatternId.TextPattern, lambda p: p.DocumentRange.GetText(2000))):
            try:
                pattern = control.GetPattern(pattern_id)
                if pattern:
                    return read(pattern) or ""
            except Exception:
                continue
        return ""

    def focus(self, title: str) -> None:
        window = self._windows.get(title)
        if window is None:
            return
        try:
            window.SetActive(waitTime=0.3)
        except Exception as error:  # the next check notices the wrong window and refuses to type
            print(f"(could not return to {title!r}: {error})")

    def window_titles(self) -> list[str]:
        """The titles of the open windows, in front or not."""
        return [window.Name for window in auto.GetRootControl().GetChildren() if window.Name]

    def bring(self, title: str) -> None:
        for window in auto.GetRootControl().GetChildren():
            if window.Name == title:
                try:
                    window.SetActive(waitTime=0.3)
                except Exception:
                    pass  # it is open all the same; Windows just would not move it forward
                return

    def show_folder(self, path, seconds: float = 5.0) -> bool:
        """Is File Explorer showing exactly this folder? If so, bring that window to the front.

        The path is asked of Windows itself: two folders called `docs` have the same window title."""
        import comtypes.client

        wanted = os.path.normcase(os.path.normpath(str(path)))
        deadline = time.time() + seconds
        while True:
            try:
                windows = comtypes.client.CreateObject("Shell.Application", dynamic=True).Windows()
                for number in range(windows.Count):
                    try:
                        window = windows.Item(number)
                        shown = os.path.normcase(os.path.normpath(window.Document.Folder.Self.Path))
                        if shown == wanted:
                            try:
                                auto.ControlFromHandle(window.HWND).SetActive(waitTime=0.3)
                            except Exception:
                                pass
                            return True
                    except Exception:
                        continue  # a tab that is not a folder, or one that just closed
            except Exception:
                return False
            if time.time() > deadline:
                return False
            time.sleep(0.3)

    def _bring_up(self, title: str, seconds: float = 6.0) -> None:
        """Windows may start an app BEHIND the current window, so wait for it and activate it."""
        deadline = time.time() + seconds
        while title and time.time() < deadline:
            for window in auto.GetRootControl().GetChildren():
                if title.lower() in (window.Name or "").lower():
                    try:
                        window.SetActive(waitTime=0.5)
                    except Exception:
                        pass
                    return
            time.sleep(0.3)
        time.sleep(1.0)

    def highlight(self, control: auto.Control, seconds: float = 2.0) -> None:
        import tkinter as tk
        box = control.BoundingRectangle
        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True, "-transparentcolor", "white")
        width, height = box.width() + 12, box.height() + 12
        root.geometry(f"{width}x{height}+{box.left - 6}+{box.top - 6}")
        canvas = tk.Canvas(root, width=width, height=height, bg="white", highlightthickness=0)
        canvas.pack()
        canvas.create_rectangle(3, 3, width - 3, height - 3, outline="#e8462e", width=5)
        root.after(int(seconds * 1000), root.destroy)
        root.mainloop()

    def perform(self, step: Step, element: Element | None) -> None:
        control = self._controls.get(element.id) if element else None
        if step.kind == "volume":
            # the keyboard's own volume keys: 0xAF up, 0xAE down, 0xAD mute
            code, presses = {"up": (0xAF, 5), "down": (0xAE, 5), "mute": (0xAD, 1)}[step.text.strip().lower()]
            for _ in range(presses):
                ctypes.windll.user32.keybd_event(code, 0, 0, 0)
                ctypes.windll.user32.keybd_event(code, 0, 2, 0)
        elif step.kind == "wait":
            time.sleep(min(float(step.text or 1), 10))
        elif self.teach:  # guide mode never acts, not even to open an app
            if control is not None:
                self.highlight(control)
            else:
                print(f"(guide) you would {step.describe()}")
        elif step.kind == "open_app":
            name = step.text.strip().lower()
            # Only known apps: model output is never handed to a shell.
            if name not in APPS:
                raise ValueError(f"I can only open: {', '.join(sorted(APPS))}")
            if APPS[name] == "code":
                subprocess.Popen([vs_code()])
            else:
                subprocess.Popen(["cmd", "/c", "start", "", APPS[name]], shell=False)
            self._bring_up(WINDOW_TITLES.get(name, ""))
        elif step.kind == "click":
            self._click(control)
        elif step.kind == "double_click":
            control.DoubleClick(simulateMove=False)
        elif step.kind == "type":
            if control is not None:
                control.SetFocus()
            self._enter(step.text)
        elif step.kind == "keys":
            auto.SendKeys(to_sendkeys(step.text), waitTime=0.2)

    @staticmethod
    def _enter(text: str) -> None:
        """Paste the text in one piece: typed key by key, Windows 11 Notepad drops and repeats letters.

        Copied text is put back afterwards. A copied picture or file cannot be, and is replaced."""
        copied = auto.GetClipboardText()
        if not auto.SetClipboardText(text.replace("\r\n", "\n").replace("\n", "\r\n")):
            auto.SendKeys(escape(text), interval=0.02, waitTime=0.1)  # another program holds the clipboard
            return
        auto.SendKeys("{Ctrl}v", waitTime=0.8)  # the app reads the clipboard a moment after the keys
        if copied:
            auto.SetClipboardText(copied)

    @staticmethod
    def _click(control: auto.Control) -> None:
        # Ask the control to act (no mouse movement); fall back to a real click.
        for pattern_id, act in ((auto.PatternId.InvokePattern, lambda p: p.Invoke()),
                                (auto.PatternId.TogglePattern, lambda p: p.Toggle()),
                                (auto.PatternId.SelectionItemPattern, lambda p: p.Select()),
                                (auto.PatternId.ExpandCollapsePattern, lambda p: p.Expand())):
            try:
                pattern = control.GetPattern(pattern_id)
                if pattern:
                    act(pattern)
                    return
            except Exception:
                continue
        control.Click(simulateMove=False)
