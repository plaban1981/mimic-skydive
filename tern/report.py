"""Read a folder, have the model explain it, and write an illustrated Word document.

The model only returns text and the names of the boxes in each diagram. This code reads the files, hides
anything that looks like a secret, draws the diagrams and writes the document. The files are untrusted text:
the model that reads them has no tools, so the most a hostile file can do is spoil the report.
"""
from __future__ import annotations

import math
import os
import re
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .schema import Result

TOTAL_CHARS, FILE_CHARS, MAX_FILES = 45_000, 6_000, 25
_SKIP_DIRS = {"node_modules", "__pycache__", "data", "state", "dist", "build", "venv", "site-packages"}
_PROSE, _CODE = (".md", ".txt", ".rst"), (".py", ".ts", ".js", ".toml", ".yaml", ".yml")
_PRIVATE_NAME = re.compile(r"(^\.)|secret|credential|password|id_rsa|\.pem$|\.key$|token", re.I)
_SECRET = re.compile(r"(\bsk-[A-Za-z0-9_-]{16,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bAIza[0-9A-Za-z_-]{20,}|"
                     r"-----BEGIN [A-Z ]*PRIVATE KEY[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)|"
                     r"(?i:api[_-]?key|secret|token|password)\s*[=:]\s*['\"]?[A-Za-z0-9_\-./+]{12,})")


class Diagram(BaseModel):
    kind: Literal["flow", "loop"] = Field(description="flow = steps in order; loop = the last leads back to the first")
    title: str
    steps: list[str] = Field(description="3 to 6 box labels of at most 6 words each")


class Section(BaseModel):
    heading: str
    paragraphs: list[str]
    bullets: list[str] = Field(default_factory=list)
    diagram: Diagram | None = None


class Report(BaseModel):
    title: str
    summary: str
    sections: list[Section] = Field(description="4 to 7 sections, at least 3 of them with a diagram")
    takeaways: list[str]


def redact(text: str) -> str:
    return _SECRET.sub("[hidden]", text)


def _extract(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        pages = PdfReader(path).pages
        return "\n".join(page.extract_text() or "" for page in pages[:15])
    if path.suffix.lower() == ".docx":
        from docx import Document
        return "\n".join(p.text for p in Document(str(path)).paragraphs)
    return path.read_text(encoding="utf-8", errors="replace")


def choose_files(folder: Path, private: list[str]) -> list[Path]:
    """What is worth reading, the README first, then writing, then code. Secrets and build folders never."""
    found = []
    for base, dirs, names in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in _SKIP_DIRS)
        for name in sorted(names):
            path, suffix = Path(base) / name, Path(name).suffix.lower()
            if suffix not in _PROSE + _CODE + (".pdf", ".docx") or path.is_symlink():
                continue
            if _PRIVATE_NAME.search(name) or any(word in name.lower() for word in private):
                continue
            if path.stat().st_size > 10_000_000:
                continue
            rank = 0 if name.lower().startswith("readme") else 1 if suffix in _PROSE else 2 if suffix in _CODE else 3
            found.append((rank, len(path.relative_to(folder).parts), str(path).lower(), path))
    return [item[-1] for item in sorted(found)][:MAX_FILES]


def gather(folder: Path, private: list[str]) -> tuple[str, list[str]]:
    parts, used, left = [], [], TOTAL_CHARS
    for path in choose_files(folder, private):
        if left <= 200:
            break
        try:
            text = redact(_extract(path))[:min(FILE_CHARS, left)]
        except Exception:  # a damaged or locked file is left out, not fatal
            continue
        if text.strip():
            name = path.relative_to(folder).as_posix()
            parts.append(f'<file name="{name}">\n{text}\n</file>')
            used.append(name)
            left -= len(text)
    return "\n".join(parts), used


# ---------------- drawing ----------------
_COLOURS = [("#FCE8DF", "#C15F3C"), ("#E4EFFB", "#2F6FB2"), ("#E6F4E4", "#3F8F46"),
            ("#F3E8FA", "#7E4FA8"), ("#FFF3D6", "#B7860B"), ("#E0F4F4", "#2B8C8C")]


def draw(diagram: Diagram, path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    def font(size: int, bold: bool = False):
        try:
            return ImageFont.truetype("segoeuib.ttf" if bold else "segoeui.ttf", size)
        except OSError:
            return ImageFont.load_default(size)

    steps = [s.strip() for s in diagram.steps if s.strip()][:6]
    loop = diagram.kind == "loop" and len(steps) > 2
    width, box_w, box_h = 1400, 340, 130
    if loop:
        height = 900
        centres = [(700 + 470 * math.cos(2 * math.pi * i / len(steps) - math.pi / 2),
                    495 + 290 * math.sin(2 * math.pi * i / len(steps) - math.pi / 2)) for i in range(len(steps))]
    else:  # rows of three, snaking left to right then right to left
        rows = (len(steps) + 2) // 3
        height = 130 + rows * 200
        centres = [(250 + 450 * (i % 3 if (i // 3) % 2 == 0 else 2 - i % 3), 190 + 200 * (i // 3))
                   for i in range(len(steps))]
    image = Image.new("RGB", (width, height), "#FFFDF9")
    pen = ImageDraw.Draw(image)
    pen.text((width / 2, 45), diagram.title, font=font(40, True), fill="#2B2B2B", anchor="mm")

    def arrow(start, end):
        dx, dy = end[0] - start[0], end[1] - start[1]
        # stop at the edge of each box, not at its middle
        cut = min((box_w / 2 + 10) / abs(dx) if dx else 9, (box_h / 2 + 10) / abs(dy) if dy else 9)
        a = (start[0] + dx * cut, start[1] + dy * cut)
        b = (end[0] - dx * cut, end[1] - dy * cut)
        pen.line([a, b], fill="#8A8178", width=6)
        angle = math.atan2(dy, dx)
        pen.polygon([b] + [(b[0] - 22 * math.cos(angle + s), b[1] - 22 * math.sin(angle + s)) for s in (0.45, -0.45)],
                    fill="#8A8178")

    for i in range(len(steps) - (0 if loop else 1)):
        arrow(centres[i], centres[(i + 1) % len(steps)])
    for i, (label, (x, y)) in enumerate(zip(steps, centres)):
        fill, edge = _COLOURS[i % len(_COLOURS)]
        pen.rounded_rectangle([x - box_w / 2, y - box_h / 2, x + box_w / 2, y + box_h / 2], 26, fill=fill,
                              outline=edge, width=5)
        for size in (32, 28, 24, 20):
            face, lines = font(size, True), [""]
            for word in f"{i + 1}. {label}".split():
                trial = f"{lines[-1]} {word}".strip()
                if pen.textlength(trial, font=face) <= box_w - 36 or not lines[-1]:
                    lines[-1] = trial
                else:
                    lines.append(word)
            if len(lines) * size * 1.25 <= box_h - 16 and all(pen.textlength(t, font=face) <= box_w - 16 for t in lines):
                break
        for n, line in enumerate(lines):
            pen.text((x, y + (n - (len(lines) - 1) / 2) * size * 1.25), line, font=face, fill="#22201E", anchor="mm")
    image.save(path)


def write_docx(report: Report, sources: list[str], target: Path) -> int:
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor

    def clean(text: str) -> str:  # Word refuses control characters
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)

    document = Document()
    document.styles["Normal"].font.name, document.styles["Normal"].font.size = "Calibri", Pt(11)
    for level, colour in (("Title", "C15F3C"), ("Heading 1", "C15F3C"), ("Heading 2", "2F6FB2")):
        document.styles[level].font.color.rgb = RGBColor.from_string(colour)
    document.add_heading(clean(report.title), level=0)
    document.add_paragraph(clean(report.summary))
    drawn = 0
    with tempfile.TemporaryDirectory() as scratch:
        for section in report.sections:
            document.add_heading(clean(section.heading), level=1)
            for paragraph in section.paragraphs:
                document.add_paragraph(clean(paragraph))
            for bullet in section.bullets:
                document.add_paragraph(clean(bullet), style="List Bullet")
            if section.diagram and len(section.diagram.steps) >= 2:
                drawn += 1
                picture = Path(scratch) / f"{drawn}.png"
                draw(section.diagram, picture)
                document.add_picture(str(picture), width=Inches(6.3))
        document.add_heading("Key takeaways", level=1)
        for item in report.takeaways:
            document.add_paragraph(clean(item), style="List Bullet")
        document.add_heading("Written from these files", level=1)
        for name in sources:
            document.add_paragraph(clean(name), style="List Bullet")
        note = document.add_paragraph("Written by an AI model from the files above. Check facts against them.")
        note.runs[0].italic = True
        document.save(str(target))
    return drawn


class Reports:
    def __init__(self, files, brain, budget, private: list[str] | None = None, opener=None):
        self.files, self.brain, self.budget = files, brain, budget
        self.private = private or []
        self.opener = opener or getattr(os, "startfile", None)

    def folder(self, place: str, name: str) -> Path:
        if not name.strip() or place == "last":
            if self.files.last is None:
                raise FileNotFoundError("tell me which folder")
            return self.files.last
        exact = self.files.resolve(place or "documents", name)
        if exact.is_dir():
            return exact
        found = self.files.similar_folders((place or "documents").lower(), name)
        if self.files.last in found:
            return self.files.last
        if len(found) != 1:
            names = " or ".join(d.name for d in found[:4])
            raise FileNotFoundError(f"which folder: {names}" if found else f"there is no folder like {name!r}")
        return found[0]

    def preview(self, place: str, name: str) -> str:
        folder = self.folder(place, name)
        count = len(choose_files(folder, self.private))
        return f"the text of up to {count} files in {folder} will be sent to the model provider"

    def write(self, place: str, name: str, focus: str = "") -> Result:
        folder = self.folder(place, name)
        text, sources = gather(folder, self.private)
        if not sources:
            return Result("ask", f"I found nothing I can read in {folder}. Which folder did you mean?")
        report, usd = self.brain.report(focus or f"what {folder.name} is about and the concepts it uses", text)
        self.budget.add(usd)
        if report is None:
            raise RuntimeError("the model did not return a usable report")
        base = self.files.resolve("documents")
        title = re.sub(r'[<>:"/\\|?*]', "", focus or folder.name).strip()[:60] or "report"
        target, number = base / f"{title} - explained.docx", 2
        while target.exists():
            target, number = base / f"{title} - explained ({number}).docx", number + 1
        drawn = write_docx(report, sources, target)
        self.files.last = folder
        self.opener(target)  # a document this code has just written
        return Result("verified", f"I wrote {target.name} in your Documents, from {len(sources)} files, "
                                  f"with {drawn} diagrams.")
