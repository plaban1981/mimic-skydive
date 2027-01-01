"""Running your own Python scripts. This is the one action that executes code, so it is narrow on purpose:

only a .py file inside your own folders, only after you have said yes to its full path, only if the file is
still the one you were asked about, in a window you can see, and without Tern's own keys in its environment.
No shell is involved, and no text from a model reaches the command line except the chosen file's path.

A script can do anything your Windows account can. Your yes is the real check.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from dotenv import dotenv_values

from .config import ROOT
from .files import Files
from .schema import Result

RUNNER = Path(__file__).with_name("run_script.py")
SETTLE = 1.0  # seconds to see that the window did not die at once
_SKIP = {"node_modules", "__pycache__", "venv", "env", "site-packages"}
_DEPTH = 3


def find(files: Files, place: str, spoken: str) -> Path:
    """'script', 'script dot py' or 'calculator/script.py' -> the one file meant."""
    text = re.sub(r"\s+dot\s+py\b", ".py", spoken.strip(), flags=re.I)
    parts = [p.strip() for p in re.split(r"[\\/]", text) if p.strip()]
    if not parts or any(p in (".", "..") for p in parts):
        raise ValueError("tell me the name of a Python file")
    *folders, name = parts
    if not Path(name).suffix:
        name += ".py"
    if Path(name).suffix.lower() != ".py":
        raise ValueError("I only run Python files, ending in .py")
    base = files.resolve(place or "documents")
    if folders:
        folder = files.resolve(place or "documents", "/".join(folders))
        if not folder.is_dir():
            folder = next(iter(files.similar_folders((place or "documents").lower(), folders[-1])), folder)
        found = [folder / name] if (folder / name).is_file() else []
    elif files.last and (files.last / name).is_file():  # the folder you are working in wins
        found = [files.last / name]
    else:
        found = []
        for here, inside, names in os.walk(base):
            deep = len(Path(here).relative_to(base).parts) >= _DEPTH
            inside[:] = [] if deep else [d for d in inside if d not in _SKIP and not d.startswith(".")]
            found += [Path(here) / n for n in names if n.lower() == name.lower()]
    found = [f for f in found if any(f.resolve().is_relative_to(b.resolve()) for b in files.folders.values())]
    if not found:
        raise FileNotFoundError(f"I found no {name} in {'/'.join(folders) or place or 'documents'}")
    if len(found) > 1:
        where = ", ".join(f.parent.name for f in found[:4])
        raise ValueError(f"there are several files called {name}, in: {where}. Say which folder")
    return found[0]


def syntax_error(script: Path, source: bytes) -> str:
    """Why Python cannot read this code, or ''. Reading it runs nothing."""
    try:
        compile(source, str(script), "exec")
        return ""
    except (SyntaxError, ValueError) as error:
        line = getattr(error, "lineno", None)
        return f"a mistake{f' on line {line}' if line else ''}: {getattr(error, 'msg', error)}"


def error_file(files: Files, script: Path) -> Path | None:
    """Where the runner writes what went wrong the last time this script ran."""
    if not files.log:
        return None
    key = hashlib.sha256(str(script.resolve()).lower().encode()).hexdigest()[:16]
    return files.log.parent / "script_errors" / f"{key}.txt"


def last_error(files: Files, script: Path) -> str:
    report = error_file(files, script)
    if report is None or not report.is_file() or report.stat().st_mtime < script.stat().st_mtime:
        return ""  # no failure, or the script was edited since
    return report.read_text(encoding="utf-8", errors="replace")


def _from_env_file() -> set[str]:
    return set(dotenv_values(ROOT / ".env"))


def _clean_environment() -> dict[str, str]:
    """The script gets your environment, not Tern's: no API key, no settings, no virtual environment."""
    hidden = _from_env_file() | {"VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"}
    if os.environ.get("TERN_SET_OPENBLAS"):
        hidden.add("OPENBLAS_NUM_THREADS")
    return {k: v for k, v in os.environ.items() if k not in hidden and not k.startswith("TERN_")}


class Scripts:
    def __init__(self, files: Files):
        self.files = files
        self._asked: tuple[Path, str, str] | None = None  # path, interpreter, fingerprint

    def _python(self, script: Path) -> str:
        stops = {b.resolve() for b in self.files.folders.values()}
        for folder in script.resolve().parents:
            own = folder / ".venv" / "Scripts" / "python.exe"
            if own.is_file():
                return str(own)
            if folder in stops:
                break
        return shutil.which("py") or shutil.which("python") or sys.executable

    def preview(self, place: str, name: str) -> str:
        """What will be run, for the question. Remembers it: nothing else can then be run."""
        script = find(self.files, place, name)
        python = self._python(script)
        source = script.read_bytes()
        if problem := syntax_error(script, source):
            raise ValueError(f"{script.name} has {problem}. Python cannot run it; ask me to fix {script.name}")
        self._asked = (script, python, hashlib.sha256(source).hexdigest())
        return f"{script} with {python}"

    def run(self) -> Result:
        asked, self._asked = self._asked, None  # one yes, one run
        if asked is None:
            raise PermissionError("you have not been asked about this script")
        script, python, fingerprint = asked
        if hashlib.sha256(script.read_bytes()).hexdigest() != fingerprint:
            raise PermissionError(f"{script.name} changed after I asked you, so I did not run it")
        report = error_file(self.files, script)
        process = subprocess.Popen([python, str(RUNNER), str(script), *([str(report)] if report else [])],
                                   cwd=script.parent,
                                   env=_clean_environment(), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 16))
        time.sleep(SETTLE)
        if process.poll() is not None:
            raise OSError("the window for the script closed at once")
        self.files.last = script.parent
        return Result("verified", f"I started {script.name} in its own window. I cannot see what it prints.")
