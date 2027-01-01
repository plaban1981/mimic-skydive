"""Repairing your own Python script, one careful step at a time.

Find the error, have the model propose a fix, show you the changed lines, and wait for your yes. Then keep a
copy of the old file, write the new one and run it. The script and its error are untrusted text: the model
that reads them has no tools, and nothing it writes reaches your disk before you have agreed to it.
"""
from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import Path

from pydantic import BaseModel, Field

from .report import redact
from .schema import Result
from .scripts import Scripts, error_file, find, last_error, syntax_error

MAX_CHARS = 20_000
# imports that let a program reach beyond its own sums: worth saying out loud before you agree
_POWERS = re.compile(r"^\s*(?:from|import)\s+(os|subprocess|shutil|socket|requests|urllib|http|ctypes)\b", re.M)


class Fix(BaseModel):
    explanation: str = Field(description="one short sentence saying what was wrong, fit to be spoken")
    code: str = Field(description="the whole corrected file")


class Repairs:
    def __init__(self, files, scripts: Scripts, brain, budget, private: list[str], say=print):
        self.files, self.scripts, self.brain, self.budget = files, scripts, brain, budget
        self.private, self.say = private, say
        self._asked: tuple[str, str, Path, bytes, str] | None = None  # place, name, path, old bytes, new code

    def preview(self, place: str, name: str) -> str:
        """Prepare the fix and describe it for the question. Nothing is written."""
        self._asked = None
        script = find(self.files, place, name)
        if any(word in script.name.lower() for word in self.private):
            raise ValueError("that file name looks private, so I will not read it")
        old = script.read_bytes()
        source = old.decode("utf-8-sig").replace("\r\n", "\n")
        if len(source) > MAX_CHARS:
            raise ValueError(f"{script.name} is too long for me to repair safely")
        error = syntax_error(script, old) or last_error(self.files, script)
        if not error:
            raise ValueError(f"I see no error for {script.name}. Run it first, then ask me to fix it")
        if redact(source) != source:
            raise ValueError(f"{script.name} seems to hold a key or password, so I did not send it anywhere")
        if over := self.budget.over():
            raise ValueError(over)
        fix, usd = self.brain.fix_script(script.name, source, redact(error))
        self.budget.add(usd)
        code = fix.code.replace("\r\n", "\n").rstrip("\n") + "\n" if fix else ""
        if not code.strip() or code == source.rstrip("\n") + "\n" or syntax_error(script, code.encode("utf-8")):
            raise ValueError(f"I could not work out a sound fix for {script.name}")
        changed = list(difflib.unified_diff(source.splitlines(), code.splitlines(), "now", "fixed", lineterm="", n=1))
        self.say("Proposed change:\n" + "\n".join(changed))
        added = sorted(set(_POWERS.findall(code)) - set(_POWERS.findall(source)))
        warning = f" Careful: it adds import {', '.join(added)}." if added else ""
        self._asked = (place, name, script, old, code)
        return (f"{script}: {fix.explanation.strip()} The changed lines are in the window.{warning} "
                "I will keep a copy, apply the fix and run it")

    def apply(self) -> Result:
        asked, self._asked = self._asked, None  # one yes, one change
        if asked is None:
            raise PermissionError("you have not been shown a fix")
        place, name, script, old, code = asked
        if hashlib.sha256(script.read_bytes()).digest() != hashlib.sha256(old).digest():
            raise PermissionError(f"{script.name} changed after I showed you the fix, so I left it alone")
        copy, number = script.with_name(script.name + ".before-fix"), 2
        while copy.exists():
            copy, number = script.with_name(f"{script.name}.before-fix{number}"), number + 1
        copy.write_bytes(old)
        script.write_text(code, encoding="utf-8")
        error_file(self.files, script).unlink(missing_ok=True) if self.files.log else None
        self.scripts.preview(place, name)  # your yes covered running the file just written
        self.scripts.run()
        return Result("verified", f"I fixed {script.name} and started it. The old version is saved as {copy.name}. "
                                  "If it fails again, ask me to fix it again.")
