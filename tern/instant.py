"""Commands simple enough to need no model (an idea Freefall uses for speed).

Only a whole command matches. Anything longer goes to the model. The steps produced here pass the same
safety gate and the same verification as any other step.
"""
from __future__ import annotations

import re

from .schema import Step
from .web import SITES

TITLES = {"notepad": "Notepad", "calc": "Calculator", "calculator": "Calculator", "paint": "Paint",
          "chrome": "Chrome", "edge": "Edge",
          "code": "Visual Studio Code", "vscode": "Visual Studio Code", "vs code": "Visual Studio Code",
          "visual studio code": "Visual Studio Code"}
_OPEN = re.compile(r"open (%s)" % "|".join(TITLES), re.I)
_PRESS = re.compile(r"press ((?:(?:ctrl|alt|shift)\+)*(?:enter|tab|esc|home|end|up|down|left|right|f\d{1,2}|[a-z0-9]))", re.I)
_TYPE = re.compile(r'type "([^"]+)"', re.I)


_SITE = re.compile(r"(?:open|go to)(?: up)?(?: the| my)? (%s|[a-z0-9-]+(?:\.[a-z]{2,})+)(?: account| website| site| page)?"
                   % "|".join(SITES)
                   + r"(?: (?:in|on|using)(?: the| my)?(?: google)? chrome)?", re.I)
_FOLDER = re.compile(r'(?:create|make)(?: a| me a)?(?: new)? folder (?:called|named) "?([\w][\w .-]*?)"?'
                     r"(?: (?:on|in)(?: the| my)? (desktop|documents|downloads|pictures|music|videos)(?: folder)?)?", re.I)
_SORT = re.compile(r"(?:sort|organi[sz]e|tidy|clean up)(?: up)?(?: the| my)? (desktop|documents|downloads|pictures|music|videos)(?: folder)?", re.I)
_UNDO = re.compile(r"undo(?: the)?(?: last)? (?:sort|sorting|tidy)", re.I)
_CLONE = re.compile(r"clone(?: the| my)? ([\w .-]+?) (?:repo|repository)(?: from(?: my)? github)?"
                    r"(?: (?:to|into|in)(?: my)? (desktop|documents|downloads)(?: folder)?)?", re.I)
_REPO = re.compile(r"open(?: the| my)? ([\w .-]+?) (?:repo|repository)(?: (?:on|from)(?: my)? github)?", re.I)
_RUN = re.compile(r"(?:run|execute)(?: the| my)?(?: python)?(?: script| file)? ([\w-]+(?:\.| dot )py)(?: file| script)?"
                  r"(?: (?:in|from)(?: the| my)? ([\w .-]+?) folder)?", re.I)
_FIX = re.compile(r"(?:fix|repair)(?: the| my)?(?: python)?(?: script| file)? ([\w-]+(?:\.| dot )py)(?: file| script)?"
                  r"(?: (?:in|from)(?: the| my)? ([\w .-]+?) folder)?", re.I)
_THAT = re.compile(r"open (?:that|it|that folder|that directory|the folder)", re.I)
_OPEN_FOLDER = re.compile(r"(?:open|show me|take me to|go to)(?: the| my)? ([\w .-]+?) (?:folder|directory)"
                          r"(?: (?:in|on)(?: the| my)? (desktop|documents|downloads|pictures|music|videos)(?: folder)?)?", re.I)
_KEYS_SPOKEN = [(re.compile(pattern, re.I), keys) for pattern, keys in (
    (r"scroll(?: a bit)? down(?: a bit)?|page down", "pagedown"),
    (r"scroll(?: a bit)? up(?: a bit)?|page up", "pageup"),
    (r"(?:go to (?:the )?)?next tab", "ctrl+tab"),
    (r"(?:go to (?:the )?)?previous tab", "ctrl+shift+tab"),
    (r"(?:open (?:a )?)?new tab", "ctrl+t"),
    (r"close (?:this |the )?tab", "ctrl+w"),
    (r"zoom in", "ctrl+="),
    (r"zoom out", "ctrl+-"),
    (r"go back", "alt+left"),
)]
_AGAIN = re.compile(r"(?:again|once more|a bit more|a little more|scroll more)", re.I)
_VOLUME = re.compile(r"(?:turn )?(?:the )?(?:volume (up|down)|(mute)(?: the (?:sound|volume))?)", re.I)


def tidy(command: str) -> str:
    """Spoken sentences arrive with politeness and punctuation."""
    text = command.strip().rstrip(".!?").strip()
    text = re.sub(r"^(?:please|can you|could you)\s+", "", text, flags=re.I)
    text = re.sub(r"^opened\b", "open", text, flags=re.I)  # how "open" is often written down
    text = re.sub(r"^open his code$", "open VS Code", text, flags=re.I)  # how "VS Code" has come out
    return re.sub(r",?\s+please$", "", text, flags=re.I)


def again(command: str) -> bool:
    return bool(_AGAIN.fullmatch(tidy(command)))


def match(command: str) -> list[Step]:
    text = tidy(command)
    fixing = _FIX.fullmatch(text)
    if found := fixing or _RUN.fullmatch(text):
        name, folder = re.sub(r" dot py$", ".py", found.group(1), flags=re.I), found.group(2)
        if folder and folder.lower() in ("desktop", "documents", "downloads"):
            return [Step(kind="fix_script" if fixing else "run_script", text=name, place=folder.lower())]
        return [Step(kind="fix_script" if fixing else "run_script", text=f"{folder}/{name}" if folder else name,
                     place="documents")]
    if found := _CLONE.fullmatch(text):
        return [Step(kind="clone_repo", text=found.group(1).strip(), place=(found.group(2) or "documents").lower())]
    if found := _REPO.fullmatch(text):
        return [Step(kind="open_repo", text=found.group(1).strip())]
    for spoken, keys in _KEYS_SPOKEN:
        if spoken.fullmatch(text):
            return [Step(kind="keys", text=keys)]
    if _THAT.fullmatch(text):
        return [Step(kind="open_folder", place="last")]
    if (found := _OPEN_FOLDER.fullmatch(text)) and not re.search(r"\b(and|then)\b", found.group(1), re.I):
        return [Step(kind="open_folder", text=found.group(1).strip(), place=(found.group(2) or "documents").lower())]
    if found := _SITE.fullmatch(text):
        return [Step(kind="goto", text=found.group(1).lower())]
    if (found := _FOLDER.fullmatch(text)) and not re.search(r"\b(and|then)\b", found.group(1), re.I):
        return [Step(kind="make_folder", text=found.group(1).strip(), place=(found.group(2) or "desktop").lower())]
    if found := _SORT.fullmatch(text):
        return [Step(kind="sort_folder", place=found.group(1).lower())]
    if _UNDO.fullmatch(text):
        return [Step(kind="undo_sort")]
    if found := _VOLUME.fullmatch(text):
        return [Step(kind="volume", text=(found.group(1) or "mute").lower())]
    if found := _OPEN.fullmatch(text):
        app = found.group(1).lower()
        return [Step(kind="open_app", text=app, expect="window_contains", expect_value=TITLES[app])]
    if found := _PRESS.fullmatch(text):
        return [Step(kind="keys", text=found.group(1).lower())]
    if found := _TYPE.fullmatch(text):
        value = found.group(1)
        return [Step(kind="type", text=value, expect="value_contains", expect_value=value)]
    return []
