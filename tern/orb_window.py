"""The Tern Orb: a glass sphere with ribbons of light, floating at the top of the screen with a caption.

It never takes the keyboard. Drag the orb to move it. Run by orb.py; reads JSON lines on stdin.
"""
from __future__ import annotations

import json
import math
import sys
import threading

from PySide6.QtCore import QObject, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget

# state -> label, three ribbon colours, how fast they flow
LOOK = {
    "waiting": ("", ("#2dd4bf", "#0ea5a4", "#5eead4"), 0.35),
    "listening": ("Listening", ("#22d3ee", "#34d399", "#818cf8"), 1.0),
    "working": ("Working", ("#a78bfa", "#6366f1", "#f472b6"), 2.4),
    "asking": ("Needs your OK", ("#fbbf24", "#fb923c", "#fde68a"), 0.9),
    "speaking": ("Tern", ("#fb7185", "#f97316", "#fbbf24"), 1.4),
    "done": ("Done", ("#34d399", "#22c55e", "#a7f3d0"), 0.7),
    "check": ("Please check", ("#fbbf24", "#f59e0b", "#fde68a"), 0.7),
    "failed": ("That did not work", ("#f87171", "#ef4444", "#fca5a5"), 0.7),
}
REPLIES = ("speaking", "done", "check", "failed")  # Tern's answer: left up long enough to read
WIDTH, ORB_AREA, PAD, MAX_CAPTION = 560, 132, 18, 420


class Window(QWidget):
    def __init__(self, emit=lambda event: None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.emit = emit
        self.state, self.caption = "waiting", ""
        self.level, self.t, self.flow = 0.0, 0.0, 0.0
        self.buttons: dict[str, QRectF] = {}
        self._drag = None
        self.title_font = QFont("Segoe UI", 11, QFont.DemiBold)
        self.body_font = QFont("Segoe UI", 12)
        self.timer = QTimer(self, interval=33, timeout=self.tick)
        self.linger = QTimer(self, singleShot=True, timeout=self.clear)
        screen = QApplication.primaryScreen().availableGeometry()
        # bottom-right, out of the way of what you asked for; captions open upward and the orb stays put
        self.setGeometry(screen.right() - WIDTH - 8, screen.bottom() - ORB_AREA - 8, WIDTH, ORB_AREA)

    # ---------------- what Tern tells us ----------------
    def handle(self, message: dict) -> None:
        if "level" in message:
            self.level = max(float(message["level"]), self.level * 0.6)
        elif "ghost" in message:
            self.ghost(bool(message["ghost"]))
        elif "state" in message:
            state = message["state"] if message["state"] in LOOK else "working"
            caption = str(message.get("caption", "")).strip()
            self.linger.stop()
            if state == "waiting" and not caption and self.state in REPLIES:
                # leave the reply up long enough to read it
                self.linger.start(min(20000, 3000 + 55 * len(self.caption)))
                caption = self.caption
            self.state, self.caption = state, caption[-MAX_CAPTION:]
            self.ghost(False)
            self.relayout()

    def clear(self) -> None:
        self.caption = ""
        self.relayout()

    def ghost(self, on: bool) -> None:
        if sys.platform != "win32" or QApplication.platformName() != "windows":
            return
        import ctypes
        user32, handle = ctypes.windll.user32, int(self.winId())
        style = user32.GetWindowLongW(handle, -20)
        flags = 0x00080000 | 0x08000000  # layered, never activated
        wanted = style | flags | 0x20 if on else (style | flags) & ~0x20
        if wanted != style:
            user32.SetWindowLongW(handle, -20, wanted)

    # ---------------- layout ----------------
    def card_height(self) -> int:
        if not self.caption:
            return 0
        box = QFontMetrics(self.body_font).boundingRect(QRect(0, 0, WIDTH - 4 * PAD, 2000), Qt.TextWordWrap,
                                                         self.caption)
        return box.height() + 2 * PAD + 20 + (46 if self.state == "asking" else 0)

    def relayout(self) -> None:
        card = self.card_height()
        bottom = self.y() + self.height()
        self.setGeometry(self.x(), bottom - ORB_AREA - card, WIDTH, ORB_AREA + card)
        self.buttons = {}
        centre = WIDTH / 2
        if self.state == "asking" and card:
            y = card - PAD - 32
            self.buttons = {"yes": QRectF(centre - 92, y, 84, 32), "no": QRectF(centre + 8, y, 84, 32)}
        elif self.state == "working":
            self.buttons = {"stop": QRectF(centre + 58, card + ORB_AREA / 2 - 14, 28, 28)}
        self.update()

    def tick(self) -> None:
        speed = LOOK[self.state][2]
        self.t += 0.033
        if self.state == "speaking":  # no microphone while Tern talks: a gentle wave of its own
            self.level = 0.35 + 0.3 * abs(math.sin(self.t * 7) * math.sin(self.t * 2.3))
        else:
            self.level *= 0.86
        self.flow += 0.033 * speed * (1 + 2.5 * self.level)
        self.update()

    # ---------------- drawing ----------------
    def ribbon(self, centre: QPointF, radius: float, index: int) -> QPainterPath:
        """A closed soft shape that keeps folding over itself, like a ribbon turning inside glass."""
        path = QPainterPath()
        turn = self.flow * (0.7 + 0.25 * index) * (-1 if index == 1 else 1) + index * 2.1
        swell = 0.14 + 0.5 * self.level
        for step in range(61):
            a = 2 * math.pi * step / 60
            reach = radius * (0.62 + swell * 0.5 * math.sin(3 * a + turn * 2) + 0.16 * math.sin(2 * a - turn))
            squash = 0.45 + 0.35 * math.sin(turn * 0.8 + index)
            x, y = reach * math.cos(a), reach * squash * math.sin(a)
            tilt = turn * 0.6 + index * 1.05
            point = QPointF(centre.x() + x * math.cos(tilt) - y * math.sin(tilt),
                            centre.y() + x * math.sin(tilt) + y * math.cos(tilt))
            path.moveTo(point) if step == 0 else path.lineTo(point)
        path.closeSubpath()
        return path

    def orb(self, p: QPainter) -> None:
        colours = [QColor(c) for c in LOOK[self.state][1]]
        centre = QPointF(WIDTH / 2, self.card_height() + ORB_AREA / 2)
        base = 24 if self.state == "waiting" else 38
        radius = base * (1 + 0.03 * math.sin(self.t * 1.7) + 0.12 * self.level)
        p.setPen(Qt.NoPen)

        halo = QRadialGradient(centre, radius * 1.7)
        edge = QColor(colours[0])
        edge.setAlpha(int(60 + 150 * self.level))
        halo.setColorAt(0.5, edge)
        edge = QColor(edge)
        edge.setAlpha(0)
        halo.setColorAt(1.0, edge)
        p.setBrush(halo)
        p.drawEllipse(centre, radius * 1.7, radius * 1.7)

        glass = QPainterPath()
        glass.addEllipse(centre, radius, radius)
        deep = QRadialGradient(centre + QPointF(0, radius * 0.4), radius * 1.5)
        deep.setColorAt(0.0, QColor(30, 41, 79))
        deep.setColorAt(1.0, QColor(6, 8, 20))
        p.fillPath(glass, deep)

        p.save()
        p.setClipPath(glass)
        p.setCompositionMode(QPainter.CompositionMode_Screen)
        for index, colour in enumerate(colours):
            shade = QLinearGradient(centre.x() - radius, centre.y() - radius, centre.x() + radius, centre.y() + radius)
            first, second = QColor(colour), QColor(colours[(index + 1) % 3])
            first.setAlpha(165)
            second.setAlpha(60)
            shade.setColorAt(0.0, first)
            shade.setColorAt(1.0, second)
            shape = self.ribbon(centre, radius * 1.15, index)
            p.fillPath(shape, shade)
            p.strokePath(shape, QPen(QColor(colour.red(), colour.green(), colour.blue(), 190), 1.1))
        p.restore()

        shine = QRadialGradient(centre + QPointF(-radius * 0.35, -radius * 0.45), radius * 0.7)
        shine.setColorAt(0.0, QColor(255, 255, 255, 170))
        shine.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(shine)
        p.drawEllipse(centre, radius, radius)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 95), 1.2))
        p.drawEllipse(centre, radius, radius)

        if self.state == "listening" and self.level > 0.05:  # rings that leave the orb as you speak
            for ring in range(2):
                phase = (self.t * 1.3 + ring * 0.5) % 1.0
                colour = QColor(colours[0])
                colour.setAlpha(int(170 * (1 - phase) * min(1.0, self.level * 2)))
                p.setPen(QPen(colour, 1.6))
                p.drawEllipse(centre, radius + 24 * phase, radius + 24 * phase)

    def paintEvent(self, _) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self.orb(p)
        card = self.card_height()
        if card:
            box = QRectF(PAD, 2, WIDTH - 2 * PAD, card - 2)
            path = QPainterPath()
            path.addRoundedRect(box, 18, 18)
            p.fillPath(path, QColor(13, 17, 33, 236))
            p.setPen(QPen(QColor(255, 255, 255, 36), 1))
            p.drawPath(path)
            p.setFont(self.title_font)
            p.setPen(QColor(LOOK[self.state][1][0]))
            p.drawText(QRectF(2 * PAD, 10, WIDTH - 4 * PAD, 20), Qt.AlignLeft | Qt.AlignVCenter,
                       LOOK[self.state][0] or "Tern")
            p.setFont(self.body_font)
            p.setPen(QColor(232, 236, 244))
            p.drawText(QRectF(2 * PAD, 34, WIDTH - 4 * PAD, card), Qt.TextWordWrap, self.caption)
        for name, rect in self.buttons.items():
            p.setPen(Qt.NoPen)
            if name == "stop":
                p.setBrush(QColor(255, 255, 255, 235))
                p.drawEllipse(rect)
                p.setBrush(QColor(13, 17, 33))
                p.drawRoundedRect(rect.adjusted(9, 9, -9, -9), 2, 2)
                continue
            p.setBrush(QColor(255, 255, 255) if name == "yes" else QColor(255, 255, 255, 45))
            p.drawRoundedRect(rect, 16, 16)
            p.setFont(self.title_font)
            p.setPen(QColor(13, 17, 33) if name == "yes" else QColor(255, 255, 255))
            p.drawText(rect, Qt.AlignCenter, name.title())
        p.end()

    # ---------------- mouse ----------------
    def mousePressEvent(self, event) -> None:
        position = event.position()
        for name, rect in self.buttons.items():
            if rect.adjusted(-4, -4, 4, 4).contains(position):
                self.emit(name)
                self.buttons = {}
                self.update()
                return
        self._drag = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event) -> None:
        if self._drag is not None:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _) -> None:
        self._drag = None


class Feed(QObject):
    line = Signal(str)
    ended = Signal()


def main() -> int:
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    app = QApplication(sys.argv[:1])

    def emit(event: str) -> None:
        print(json.dumps({"event": event}), flush=True)

    window, feed = Window(emit), Feed()

    def take(line: str) -> None:
        try:
            window.handle(json.loads(line))
        except (ValueError, TypeError, KeyError):
            pass

    def read() -> None:
        for line in sys.stdin:
            feed.line.emit(line)
        feed.ended.emit()  # Tern has gone

    feed.line.connect(take)
    feed.ended.connect(app.quit)
    threading.Thread(target=read, daemon=True).start()
    window.show()
    window.ghost(False)
    window.timer.start()
    emit("ready")
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
