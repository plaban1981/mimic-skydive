"""Lesson 3: folders and files, as typed tools instead of a shell.

A shell can do anything, so a wrong or hijacked model could too. These functions can only do what they
say, and only inside the user's own folders.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from .schema import Result

PLACES = ("desktop", "documents", "downloads", "pictures", "music", "videos")
_SHELL_NAMES = {"desktop": "Desktop", "documents": "Personal", "pictures": "My Pictures", "music": "My Music",
                "videos": "My Video", "downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.I)
MAX_FOUND = 10
CATEGORIES = {
    "Images": "jpg jpeg png gif bmp webp heic svg tif tiff",
    "Documents": "pdf doc docx txt md rtf odt",
    "Spreadsheets": "xls xlsx csv ods",
    "Presentations": "ppt pptx odp",
    "Archives": "zip rar 7z tar gz",
    "Audio": "mp3 wav m4a flac aac ogg",
    "Videos": "mp4 mkv mov avi wmv webm",
    "Installers": "exe msi msix",
}
_CATEGORY = {ext: name for name, extensions in CATEGORIES.items() for ext in extensions.split()}


def _aloud(name: str) -> str:
    """loop-engineering and loop_engineering sound the same unless the difference is said."""
    marks = [word for mark, word in (("-", "hyphen"), ("_", "underscore")) if mark in name]
    return f"{name} (with {' and '.join(marks)})" if marks else name


def _listed(text: str) -> Result:
    return Result("verified", text, detail=text)


def known_folders() -> dict[str, Path]:
    """Where Windows really keeps them: OneDrive often moves Desktop and Documents."""
    found = {place: Path.home() / place.title() for place in PLACES}
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
        for place, value in _SHELL_NAMES.items():
            try:
                found[place] = Path(os.path.expandvars(winreg.QueryValueEx(key, value)[0]))
            except OSError:
                pass
    except (ImportError, OSError):
        pass
    # your own choice wins, e.g. TERN_DOCUMENTS_DIR=C:\\Users\\you\\Documents when OneDrive has taken it over
    for place in PLACES:
        chosen = os.environ.get(f"TERN_{place.upper()}_DIR", "").strip()
        if chosen:
            found[place] = Path(chosen)
    return found


def _alike(name: str) -> str:
    """loop-engineering, loop_engineering and "Loop Engineering" are the same words."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


class Files:
    def __init__(self, folders: dict[str, Path] | None = None, log: Path | None = None,
                 private: list[str] | None = None):
        self.folders = folders or known_folders()
        self.log = log  # where the last sort is written down, so it can be undone
        self.private = private or []  # file names with these words are never reported
        self._last: Path | None = None

    # The folder just made, cloned or opened: what "open that" means. Written down, so a restart keeps it.
    @property
    def last(self) -> Path | None:
        if self._last is None and self.log:
            try:
                self._last = Path(self.log.with_name("last_folder.txt").read_text(encoding="utf-8"))
            except OSError:
                pass
        return self._last

    @last.setter
    def last(self, folder: Path) -> None:
        self._last = folder
        if self.log:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            self.log.with_name("last_folder.txt").write_text(str(folder), encoding="utf-8")

    def resolve(self, place: str, name: str = "") -> Path:
        """'documents' + 'reports/2027' -> a path that cannot leave Documents."""
        wanted = (place or "desktop").strip().lower().removeprefix("my ")
        base = self.folders.get({"personal": "documents", "home": "documents"}.get(wanted, wanted))
        if base is None:
            raise ValueError(f"I can only use these places: {', '.join(PLACES)}")
        target = base
        for part in [p.strip() for p in re.split(r"[\\/]", name) if p.strip()]:
            if part in (".", "..") or _BAD.search(part) or _RESERVED.fullmatch(part) or part.endswith("."):
                raise ValueError(f"{part!r} is not a usable folder name")
            target = target / part
        if not target.resolve().is_relative_to(base.resolve()):  # a link that points elsewhere
            raise ValueError("that path leads outside your own folders")
        return target

    def similar_folders(self, place: str, name: str) -> list[Path]:
        """Folders called roughly this, however it was said: "loop engineering" finds loop-engineering."""
        words = [w for w in re.split(r"[^a-z0-9]+", name.lower())
                 if w and w not in ("the", "my", "a", "folder", "directory", "repo", "repository")]
        base = self.folders.get(place) or self.folders["documents"]
        if not words or not base.is_dir():
            return []
        top = [d for d in base.iterdir() if d.is_dir() and not d.name.startswith(".")]
        deeper = []
        for folder in top:
            try:
                deeper += [d for d in folder.iterdir() if d.is_dir() and not d.name.startswith(".")]
            except OSError:
                pass
        for level in (top, deeper):  # something directly in the place wins over something further down
            squashed = [(re.sub(r"[^a-z0-9]", "", d.name.lower()), d) for d in level]
            found = [d for s, d in squashed if s == "".join(words)] or [d for s, d in squashed
                                                                        if all(w in s for w in words)]
            if found:
                return found
        return []

    def make_folder(self, place: str, name: str) -> Result:
        if not name.strip():
            raise ValueError("the folder needs a name")
        target = self.resolve(place, name)
        if target.is_dir():
            return Result("unproven", f"The folder {name} already exists in {place or 'desktop'}.")
        self.last = target
        target.mkdir(parents=True)
        if not target.is_dir():
            raise OSError("the folder was not created")
        return Result("verified", f"I created {name} in {place or 'desktop'}.", routine=True)

    # Which of several look-alike folders you meant, kept so that you are asked only once.
    def _choices(self) -> dict:
        if not self.log:
            return {}
        try:
            return json.loads(self.log.with_name("folder_choices.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _remember(self, target: Path) -> None:
        """Only for a folder that answers a question asked earlier: the last one you name wins."""
        choices, key = self._choices(), _alike(target.name)
        if self.log and (str(target) in getattr(self, "_asked", []) or key in choices):
            choices[key] = str(target)
            self.log.parent.mkdir(parents=True, exist_ok=True)
            self.log.with_name("folder_choices.json").write_text(json.dumps(choices), encoding="utf-8")

    def open_folder(self, place: str, name: str = "") -> Result:
        if place == "last":
            if self.last is None:
                return Result("ask", "I have not made or opened a folder yet. Which one do you mean?")
            target = self.last
        else:
            target = self.resolve(place or "documents", name)
        if target.is_dir():
            self._remember(target)
        else:
            found = self.similar_folders((place or "documents").lower(), name)
            if not found:
                raise FileNotFoundError(f"there is no folder like {name!r} in {place or 'documents'}")
            chosen = self._choices().get(_alike(found[0].name)) if len(found) > 1 else None
            if chosen in [str(d) for d in found]:
                self.last = Path(chosen)
            if len(found) > 1 and self.last not in found:
                self._asked = [str(d) for d in found]
                names = " or ".join(_aloud(d.name) for d in found[:4])
                return Result("ask", f"There are several like that: {names}. Which one?")
            target = self.last if len(found) > 1 else found[0]  # your choice, or the one you just used
        self.last = target
        os.startfile(target)  # a folder, never a file: opening a file could run a program
        return Result("unproven", f"I asked Windows to open {target}.")

    def find(self, words: str) -> Result:
        wanted = [w for w in words.lower().split() if w]
        if not wanted:
            raise ValueError("tell me some words from the file name")
        found: list[str] = []
        for place, base in self.folders.items():
            for folder, dirs, names in os.walk(base):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
                for name in dirs:  # folders too: "where is my project" usually means a folder
                    squashed = re.sub(r"[^a-z0-9]", "", name.lower())
                    if all(w in squashed for w in wanted) and not any(p in name.lower() for p in self.private):
                        found.append(f"folder {name} ({place})")
                for name in names:
                    low = name.lower()
                    if all(w in low for w in wanted) and not any(p in low for p in self.private):
                        found.append(f"{name} ({place})")
                if len(found) >= MAX_FOUND:
                    return _listed(f"The first {MAX_FOUND} matches: {'; '.join(found[:MAX_FOUND])}.")
        if not found:
            return _listed(f"I found nothing with {words!r} in its name.")
        return _listed(f"I found: {'; '.join(found)}.")

    # ---------- sorting: loose files into one folder per kind, never overwriting, always undoable ----------
    def _plan_sort(self, place: str, name: str) -> list[tuple[Path, Path]]:
        folder = self.resolve(place, name)
        if not folder.is_dir():
            raise FileNotFoundError(f"there is no folder {name!r} in {place or 'desktop'}")
        moves = []
        for item in sorted(folder.iterdir()):
            category = _CATEGORY.get(item.suffix.lower().lstrip("."))
            # folders, shortcuts and unknown kinds stay where they are: moving them could break something
            if not category or not item.is_file() or item.is_symlink() or item.name.startswith((".", "~$")):
                continue
            target, number = folder / category / item.name, 2
            while target.exists():
                target, number = folder / category / f"{item.stem} ({number}){item.suffix}", number + 1
            moves.append((item, target))
        return moves

    def preview_sort(self, place: str, name: str = "") -> str:
        counts: dict[str, int] = {}
        for _, target in self._plan_sort(place, name):
            counts[target.parent.name] = counts.get(target.parent.name, 0) + 1
        return ", ".join(f"{number} to {category}" for category, number in sorted(counts.items())) or "nothing to move"

    def sort_folder(self, place: str, name: str = "") -> Result:
        moves, done = self._plan_sort(place, name), []
        if not moves:
            return Result("verified", f"There were no loose files to sort in {name or place}.")
        try:
            for source, target in moves:
                target.parent.mkdir(exist_ok=True)
                source.rename(target)  # fails rather than overwrite
                done.append([str(source), str(target)])
        finally:  # even a half-finished sort can be undone
            if self.log and done:
                self.log.parent.mkdir(parents=True, exist_ok=True)
                self.log.write_text(json.dumps(done, ensure_ascii=False), encoding="utf-8")
        return Result("verified", f"I sorted {len(done)} files in {name or place}. Say undo the sort to put them back.")

    def undo_sort(self) -> Result:
        try:
            done = json.loads(self.log.read_text(encoding="utf-8"))
        except (AttributeError, OSError, ValueError):
            return Result("unproven", "There is no sort to undo.")
        back = 0
        for source, target in done:
            if Path(target).is_file() and not Path(source).exists():
                Path(target).rename(source)
                back += 1
        self.log.unlink()
        for folder in {Path(target).parent for _, target in done}:
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        proof = "verified" if back == len(done) else "unproven"
        return Result(proof, f"I put back {back} of {len(done)} files.")
