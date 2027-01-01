"""Opened folders and pages are confirmed by looking, and the words are kinder when they cannot be."""
import os

import pytest

from tern import web
from tern.hands import Hands
from tern.schema import Result, Snapshot, Step


class _Files:
    def __init__(self, target):
        self.last = None
        self.target = target
        self.folders = {}

    def open_folder(self, place, name=""):
        self.last = self.target
        return Result("unproven", f"I asked Windows to open {self.target}.")


class _Desktop:
    teach = False

    def __init__(self, appears):
        self.appears, self.asked = appears, []

    def show_folder(self, path):
        self.asked.append(path)
        return self.appears


@pytest.mark.parametrize("appears, verdict", [(True, "verified"), (False, "unproven")])
def test_an_opened_folder_is_looked_for(appears, verdict, tmp_path):
    desktop = _Desktop(appears)
    hands = Hands(desktop, None, _Files(tmp_path))
    result = hands.perform(Step(kind="open_folder", place="documents", text="x"), None)
    assert result.proof == verdict
    assert desktop.asked == [tmp_path]


class _Windows:
    """The front window stays the terminal; the browser opens behind it."""

    def __init__(self, before, after):
        self.lists, self.brought = [before, after], []

    def snapshot(self):
        return Snapshot(window="Tern's own terminal")

    def window_titles(self):
        return self.lists.pop(0) if len(self.lists) > 1 else self.lists[0]

    def bring(self, title):
        self.brought.append(title)


def test_a_page_that_opens_behind_is_still_found_and_brought_forward():
    page = "GitHub - Google Chrome"
    desktop = _Windows(["Command Prompt"], ["Command Prompt", page])
    browser = web.MyBrowser(desktop, opener=lambda url: None, wait=0, settle=0)
    result = browser.perform(Step(kind="goto", text="github.com"), None)
    assert "I opened github.com" in str(result) and desktop.brought == [page]


@pytest.mark.parametrize("titles", [["GitHub - Google Chrome"], ["github notes - Notepad"]])
def test_an_old_tab_or_another_program_proves_nothing(titles):
    before = titles if "Chrome" in titles[0] else []
    desktop = _Windows(before, titles)
    browser = web.MyBrowser(desktop, opener=lambda url: None, wait=0, settle=0)
    assert "Please check" in str(browser.perform(Step(kind="goto", text="github.com"), None))
    assert not desktop.brought
