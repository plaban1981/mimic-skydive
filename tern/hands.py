"""One pair of hands for the agent: the desktop, the browser and the file tools.

The graph does not care which one it is using. It reads "the screen", and this class decides which screen
that is: the browser after a web step, the desktop after an app is opened.
"""
from __future__ import annotations

from .schema import Element, Result, Snapshot, Step
from .scripts import Scripts

WEB = ("goto", "draft_email")
FILES = ("make_folder", "open_folder", "find_files", "sort_folder", "undo_sort")
REPOS = ("open_repo", "read_repo", "clone_repo", "write_report")
CODE = ("run_script", "fix_script")


class Hands:
    def __init__(self, desktop, browser, files, mine=None, repos=None, reports=None):
        self.desktop, self.browser, self.files = desktop, browser, files
        self.repos, self.reports = repos, reports
        self.repairs = None
        self.scripts = Scripts(files)
        self.mine = mine  # set: web addresses open in your everyday browser, read like any other window
        self.on_web = False

    @property
    def teach(self) -> bool:
        return getattr(self.desktop, "teach", False)

    def _bridge(self) -> bool:
        """Is the browser your own Chrome, connected through the extension?"""
        return getattr(self.browser, "connected", None) is not None

    def preview(self, step: Step) -> str:
        """What a step would change, for the approval question."""
        if step.kind == "run_script":
            return self.scripts.preview(step.place, step.text)
        if step.kind == "fix_script":
            return self.repairs.preview(step.place, step.text)
        if step.kind == "write_report":
            return self.reports.preview(step.place, step.text)
        return self.files.preview_sort(step.place, step.text) if step.kind == "sort_folder" else ""

    def snapshot(self) -> Snapshot:
        if self._bridge():
            if not self.browser.connected():
                self.on_web = False
            elif "Google Chrome" in self.desktop.front_title():
                self.on_web = True  # you are looking at Chrome, so that is "the screen", read from inside
        return self.browser.snapshot() if self.on_web else self.desktop.snapshot()

    def focus(self, title: str) -> None:
        if self.on_web:
            self.browser.focus()
        else:
            self.desktop.focus(title)

    def _confirm_folder(self, result: Result) -> Result:
        """Asking Windows is not proof: look for the window before saying it is open."""
        show = getattr(self.desktop, "show_folder", None)
        if result.proof != "unproven" or show is None or not show(self.files.last):
            return result
        return Result("verified", f"{self.files.last.name} is open in File Explorer.", routine=True)

    def perform(self, step: Step, element: Element | None) -> Result | None:
        if self.teach:  # guide mode never acts
            if step.kind in WEB + FILES + REPOS + CODE + ("volume",) or self.on_web:
                print(f"(guide) you would {step.describe()}")
                if self.on_web and element is not None:
                    self.browser.highlight(element)  # circle it, and leave the click to you
                return None
            return self.desktop.perform(step, element)
        if step.kind in WEB:
            # your own browser from outside: chosen, or the extension is not connected right now
            if self.mine is not None and not (self._bridge() and self.browser.connected()):
                self.on_web = False
                return self.mine.perform(step, element)
            self.on_web = True
            return self.browser.perform(step, element)
        if step.kind == "run_script":
            return self.scripts.run()
        if step.kind == "fix_script":
            return self.repairs.apply()
        if step.kind == "write_report":
            return self.reports.write(step.place, step.text, step.subject)
        if step.kind == "open_repo":
            return self.repos.open(step.text)
        if step.kind == "read_repo":
            return self.repos.read(step.text)
        if step.kind == "clone_repo":
            return self.repos.clone(step.text, step.place)
        if step.kind == "make_folder":
            return self.files.make_folder(step.place, step.text)
        if step.kind == "open_folder":
            return self._confirm_folder(self.files.open_folder(step.place, step.text))
        if step.kind == "find_files":
            return self.files.find(step.text)
        if step.kind == "sort_folder":
            return self.files.sort_folder(step.place, step.text)
        if step.kind == "undo_sort":
            return self.files.undo_sort()
        if step.kind == "volume":
            return self.desktop.perform(step, element)
        if step.kind == "open_app":
            self.on_web = False
        return (self.browser if self.on_web else self.desktop).perform(step, element)
