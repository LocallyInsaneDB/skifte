"""The island - a dynamic-island style capsule at the top of a screen (by default the main one).

Compact: the watched apps' icons with their unread badges. It opens up for a few seconds when something
new comes in (what counts is set per app on Skifte's Island page) or when you switch apps, then shrinks back.
It ignores the mouse completely - hovering and clicks go straight through to whatever is underneath. Where it
sits and how big it is are set in Skifte's window. Screen shares and recordings don't see it
(WDA_EXCLUDEFROMCAPTURE on our own window).

The window is always exactly the capsule - it is resized on every animation frame - so it never sits
invisibly over things you want to click.

preview=True makes the same island as a plain child widget (Skifte's Island page shows it that way), drawn by
exactly the same code.
"""
from PySide6.QtCore import QEasingCurve, QPoint, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

import skifte_core as core

DISPLAY = "Bahnschrift"
INK = QColor(0, 0, 0, 246)
SUB = QColor("#A1A1A6")
RED = QColor("#FF453A")
GREEN = QColor("#30D158")
AMBER = QColor("#FFB340")
CH = 32    # compact height (at size 1.0)
ROW = 46   # one line when open
SIZES = (("small", "Small", 0.85), ("normal", "Normal", 1.0), ("large", "Large", 1.2))


def scale_of(code):
    return next((f for c, _l, f in SIZES if c == code), 1.0)


class Island(QWidget):
    clicked = Signal(str)
    menu_requested = Signal(QPoint)
    moved = Signal()

    def __init__(self, parent=None, preview=False):
        if preview:
            super().__init__(parent)
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
        else:
            super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                             Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint |
                             Qt.WindowTransparentForInput)  # the mouse goes straight through it
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.preview = preview
        self.icons = {}       # app key -> QPixmap
        self.items = []       # compact chips: key, emoji, count, new, front
        self.status = []      # what hovering shows: key, title, sub, count
        self.lines = []       # what the open island shows right now
        self.mode = "compact"  # compact | flash | hover | held
        self.t = 0.0          # 0 = compact, 1 = open
        self.s = 1.0          # size
        self.anchor = QPoint(0, 0)  # top-centre of the capsule
        self.hovering = self.dragging = False
        self.hover_key = None
        self._press = self._press_anchor = None
        self.hidden_from_capture = False
        self._fonts()
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(300)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._step)
        self.collapse_timer = QTimer(self, singleShot=True, timeout=self.collapse)

    def _fonts(self):
        def font(family, pt, bold=False):
            f = QFont(family)
            f.setPointSizeF(pt * self.s)
            f.setBold(bold)
            return f
        self.f_badge = font(DISPLAY, 9, True)
        self.f_title = font(DISPLAY, 11, True)
        self.f_sub = font("Segoe UI", 9)
        self.f_emoji = font("Segoe UI Emoji", 12)

    def set_scale(self, s):
        if abs(s - self.s) > 1e-6:
            self.s = s
            self._fonts()
            self._apply()

    # ---- what it shows ----
    def set_anchor(self, pt):
        if pt != self.anchor:
            self.anchor = QPoint(pt)
            self._apply()

    def set_items(self, items, status):
        changed = items != self.items or status != self.status
        self.items, self.status = items, status
        if self.mode == "hover":
            self.lines = status
        if changed:
            self._apply()

    def flash(self, lines, secs=4.0):
        """Open up with these lines for a few seconds (new message, new mail, switched app)."""
        self.lines = lines
        self.mode = "flash"
        self._animate(1.0)
        self.collapse_timer.start(int(secs * 1000))

    def hold_open(self, lines):
        """Stay open with these lines (the preview of what news looks like)."""
        self.collapse_timer.stop()
        self.anim.stop()
        self.lines, self.mode, self.t = lines, "held", 1.0
        self._apply()

    def is_open(self):
        return self.mode != "compact"

    def collapse(self):
        if self.dragging:
            self.collapse_timer.start(800)
            return
        self.mode = "compact"
        self._animate(0.0)

    # ---- size and animation ----
    @staticmethod
    def badge_text(n):
        return "" if not n else str(n) if n < 100 else "99+"

    def badge_w(self, count, new=True):
        if not (count or new):
            return 0
        txt = self.badge_text(count)
        s = self.s
        return max(16 * s, QFontMetrics(self.f_badge).horizontalAdvance(txt) + 10 * s) if txt else 10 * s

    def chip_w(self, it):
        bw = self.badge_w(it["count"], it["new"])
        return 30 * self.s + (bw + 3 * self.s if bw else 0)

    def compact_size(self):
        s = self.s
        w = 16 * s + sum(self.chip_w(it) for it in self.items) + 4 * s * max(0, len(self.items) - 1)
        return max(84 * s, w), CH * s

    def open_size(self):
        if not self.lines:
            return self.compact_size()
        s = self.s
        ft, fs = QFontMetrics(self.f_title), QFontMetrics(self.f_sub)
        tw = 0
        for ln in self.lines:
            bw = self.badge_w(ln.get("count", 0), False)
            tw = max(tw, ft.horizontalAdvance(ln["title"]) + (bw + 10 * s if bw else 0),
                     fs.horizontalAdvance(ln.get("sub", "")))
        return min(470 * s, max(280 * s, 70 * s + tw + 22 * s)), 14 * s + ROW * s * len(self.lines)

    def _geometry(self):
        cw, chh = self.compact_size()
        ow, oh = self.open_size()
        w, h = cw + (ow - cw) * self.t, chh + (oh - chh) * self.t
        return QRectF(self.anchor.x() - w / 2, self.anchor.y(), w, h).toRect()

    def _apply(self):
        g = self._geometry()
        if g != self.geometry():
            self.setGeometry(g)
        self.update()

    def _animate(self, to):
        self.anim.stop()
        self.anim.setStartValue(float(self.t))
        self.anim.setEndValue(float(to))
        self.anim.start()

    def _step(self, v):
        self.t = float(v)
        self._apply()

    # ---- drawing ----
    def chip_rects(self, r):
        s = self.s
        total = sum(self.chip_w(it) for it in self.items) + 4 * s * max(0, len(self.items) - 1)
        x, out = r.center().x() - total / 2, []
        for it in self.items:
            w = self.chip_w(it)
            out.append((QRectF(x, r.center().y() - 13 * s, w, 26 * s), it))
            x += w + 4 * s
        return out

    def line_rects(self, r):
        s = self.s
        out, y = [], r.y() + 7 * s
        for ln in self.lines:
            out.append((QRectF(r.x() + 8 * s, y, r.width() - 16 * s, ROW * s), ln))
            y += ROW * s
        return out

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rad = (1 - self.t) * r.height() / 2 + self.t * min(24.0 * self.s, r.height() / 2)
        p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        p.setBrush(INK)
        p.drawRoundedRect(r, rad, rad)
        if self.t < 0.5:
            p.setOpacity(1 - self.t * 2)
            self._paint_compact(p, r)
        else:
            p.setOpacity(self.t * 2 - 1)
            self._paint_open(p, r)
        p.end()

    def _icon(self, p, key, emoji, rect):
        pix = self.icons.get(key)
        if pix:
            p.drawPixmap(rect, pix, QRectF(pix.rect()))
        else:
            p.setFont(self.f_emoji)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(rect, Qt.AlignCenter, emoji)

    def _badge(self, p, x, cy, count, new, colour=RED):
        bw = self.badge_w(count, new)
        if not bw:
            return
        s = self.s
        txt = self.badge_text(count)
        bh = (16 if txt else 10) * s
        b = QRectF(x, cy - bh / 2, bw, bh)
        p.setPen(Qt.NoPen)
        p.setBrush(colour)
        p.drawRoundedRect(b, bh / 2, bh / 2)
        if txt:
            p.setFont(self.f_badge)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(b, Qt.AlignCenter, txt)

    def _paint_compact(self, p, r):
        base, s = p.opacity(), self.s
        for cr, it in self.chip_rects(r):
            if self.hover_key == it["key"]:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 30))
                p.drawRoundedRect(cr, 13 * s, 13 * s)
            p.setOpacity(base * (1.0 if (it["new"] or it["front"]) else 0.5))
            self._icon(p, it["key"], it.get("emoji", ""), QRectF(cr.x() + 5 * s, cr.center().y() - 10 * s, 20 * s, 20 * s))
            p.setOpacity(base)
            # a number, or a dot - amber when it's Skifte's own news (asked for attention, title changed)
            self._badge(p, cr.x() + 28 * s, cr.center().y(), it["count"], it["new"],
                        AMBER if it.get("note") and not it["count"] else RED)
            if it["front"]:
                p.setPen(Qt.NoPen)
                p.setBrush(GREEN)
                p.drawEllipse(QRectF(cr.x() + 13 * s, cr.bottom() - 3 * s, 4 * s, 4 * s))

    def _paint_open(self, p, r):
        s = self.s
        ft, fs = QFontMetrics(self.f_title), QFontMetrics(self.f_sub)
        for lr, ln in self.line_rects(r):
            if self.hover_key == ln["key"] and self.mode == "hover":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 22))
                p.drawRoundedRect(lr, 14 * s, 14 * s)
            self._icon(p, ln["key"], ln.get("emoji", ""), QRectF(lr.x() + 8 * s, lr.center().y() - 15 * s, 30 * s, 30 * s))
            bw = self.badge_w(ln.get("count", 0), False)
            x = lr.x() + 50 * s
            avail = lr.right() - 10 * s - x - (bw + 10 * s if bw else 0)
            p.setFont(self.f_title)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(QRectF(x, lr.y() + 4 * s, avail, 20 * s), Qt.AlignLeft | Qt.AlignVCenter,
                       ft.elidedText(ln["title"], Qt.ElideRight, int(avail)))
            p.setFont(self.f_sub)
            p.setPen(SUB)
            p.drawText(QRectF(x, lr.y() + 23 * s, lr.right() - 10 * s - x, 18 * s), Qt.AlignLeft | Qt.AlignVCenter,
                       fs.elidedText(ln.get("sub", ""), Qt.ElideRight, int(lr.right() - 10 * s - x)))
            if bw:
                self._badge(p, lr.right() - 8 * s - bw, lr.y() + 14 * s, ln["count"], False)

    def key_at(self, pos):
        r = QRectF(self.rect())
        rects = self.line_rects(r) if self.t >= 0.5 else self.chip_rects(r)
        for rr, it in rects:
            if rr.contains(pos):
                return it["key"]
        return None

    # ---- mouse ----
    def showEvent(self, e):
        super().showEvent(e)
        if not self.hidden_from_capture and not self.preview:
            self.hidden_from_capture = core.exclude_from_capture(int(self.winId()))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press, self._press_anchor, self.dragging = e.globalPosition().toPoint(), QPoint(self.anchor), False
        elif e.button() == Qt.RightButton:
            self.menu_requested.emit(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._press is not None and e.buttons() & Qt.LeftButton:
            d = e.globalPosition().toPoint() - self._press
            if self.dragging or d.manhattanLength() > 5:
                self.dragging = True
                self.anchor = self._press_anchor + d
                self._apply()

    def mouseReleaseEvent(self, e):
        if self._press is None:
            return
        if self.dragging:
            self.dragging = False
            self.moved.emit()
        else:
            key = self.key_at(e.position())
            if key:
                self.clicked.emit(key)
        self._press = None
