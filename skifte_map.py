"""The screen map - all your monitors laid out the way Windows has them (like Display settings), to scale.

pick mode:   click a monitor to choose it (a group's screen). The chosen one is outlined, with the group's app
             icons in its corner.
layout mode: the windows of a saved startup layout drawn on the monitors, in their stacking order (the top
             window last). Click one to select it, double-click to leave it out of (or put it back into) the
             layout, drag it onto another monitor to move it there.
place mode:  like pick, but the group's arrangement (its grid of boxes) is drawn on the chosen monitor and can be
             dragged onto any other monitor - or click a monitor to send it there.
choose mode: the windows open now; click one to put its app in (or take it out of) a group. Chosen apps are
             outlined with their place in the group.
"""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QWidget

GRAPHITE, PAPER, GOOD, SCREEN, BAR, FAINT = "#1E2327", "#F4F5F1", "#2FD08E", "#3A434A", "#2A3137", "#8C968F"
DISPLAY = "Bahnschrift"


class ScreenMap(QWidget):
    screenPicked = Signal(str)       # pick mode: a monitor's id
    entrySelected = Signal(int)      # layout mode: an entry's index
    entryMoved = Signal(int, str)    # layout mode: entry dropped on another monitor
    entryToggled = Signal(int)       # layout mode: double-click

    def __init__(self, mode="pick", height=90, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.h = height
        self.screens = []
        self.selected = ""
        self.marks = []
        self.entries = []
        self.sel = -1
        self.hover = ""
        self.drag = None
        self.grid = {}  # place mode: {key: ((l, t, r, b) as fractions of the work area, "#colour")}
        self.setMinimumHeight(height)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor if mode in ("pick", "place") else Qt.ArrowCursor)

    # ---- data ----
    def set_screens(self, screens, selected=""):
        self.screens = list(screens)
        self.selected = selected
        self.updateGeometry()
        self.update()

    def set_marks(self, pixmaps):
        self.marks = [p for p in pixmaps if p]
        self.update()

    def set_grid(self, grid):
        self.grid = dict(grid)
        self.update()

    def set_entries(self, entries):
        self.entries = list(entries)
        if not any(e["i"] == self.sel for e in self.entries):
            self.sel = -1
        self.update()

    def select(self, i):
        self.sel = i
        self.update()

    def sizeHint(self):
        b = self._bounds()
        if not b:
            return QSize(300, self.h)
        return QSize(int(self.h * b.width() / max(1, b.height())) + 12, self.h)

    # ---- geometry ----
    def _bounds(self):
        if not self.screens:
            return None
        l = min(s.rect[0] for s in self.screens)
        t = min(s.rect[1] for s in self.screens)
        r = max(s.rect[2] for s in self.screens)
        b = max(s.rect[3] for s in self.screens)
        return QRectF(l, t, r - l, b - t)

    def _xf(self):
        b = self._bounds()
        if not b:
            return 1.0, 0.0, 0.0
        pad = 6
        k = min((self.width() - 2 * pad) / b.width(), (self.height() - 2 * pad) / b.height())
        ox = (self.width() - b.width() * k) / 2 - b.left() * k
        oy = (self.height() - b.height() * k) / 2 - b.top() * k
        return k, ox, oy

    def to_view(self, r):
        k, ox, oy = self._xf()
        return QRectF(r[0] * k + ox, r[1] * k + oy, (r[2] - r[0]) * k, (r[3] - r[1]) * k)

    def screen_at(self, pos):
        for s in self.screens:
            if self.to_view(s.rect).adjusted(-2, -2, 2, 2).contains(pos):
                return s
        return None

    def entry_at(self, pos):
        for e in reversed(self.entries):  # the top window is drawn last
            if self.to_view(e["rect"]).contains(pos):
                return e
        return None

    # ---- drawing ----
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        small = self.height() < 130
        for s in self.screens:
            r = self.to_view(s.rect)
            work = self.to_view(s.work)
            pickish = self.mode in ("pick", "place")
            chosen = pickish and s.id == self.selected
            drop = bool(self.drag and self.drag.get("moving") and s.id == self.drag.get("over"))
            hot = pickish and (s.id == self.hover or drop) and not chosen
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(GRAPHITE))
            p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 4, 4)
            p.setBrush(QColor("#46515A" if hot else SCREEN))
            p.drawRect(work)
            p.setBrush(QColor(BAR))
            p.drawRect(QRectF(r.left(), work.bottom(), r.width(), r.bottom() - work.bottom()))
            if chosen:
                p.setPen(QPen(QColor(GOOD), 2.5))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 4, 4)
            if pickish or not self.entries:
                f = QFont(DISPLAY, max(7, min(20, int(r.height() * 0.32))))
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor(GOOD if chosen else PAPER if not small else FAINT))
                p.drawText(r, Qt.AlignCenter, str(s.number))
            else:
                f = QFont(DISPLAY, 8)
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor(FAINT))
                p.drawText(r.adjusted(4, 2, -4, -2), Qt.AlignLeft | Qt.AlignTop, str(s.number))
            if drop:
                p.setPen(QPen(QColor(GOOD), 2, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r.adjusted(-2, -2, 2, 2), 4, 4)
            if self.mode == "place" and chosen and self.grid:
                self._paint_grid(p, work)
            if chosen and self.marks and self.mode != "place":
                sz = max(10.0, min(18.0, r.height() * 0.28))
                for n, pm in enumerate(self.marks[:4]):
                    p.drawPixmap(QRectF(r.left() + 3 + n * (sz + 2), r.bottom() - sz - 3, sz, sz), pm, QRectF(pm.rect()))
        if self.mode in ("layout", "choose"):
            self._paint_entries(p)
        p.end()

    def _grid_rect(self):
        s = next((x for x in self.screens if x.id == self.selected), None)
        return self.to_view(s.work) if s else None

    def _paint_grid(self, p, work):
        """The group's boxes on the chosen screen; while dragging they follow the pointer."""
        moving = bool(self.drag and self.drag.get("moving"))
        area = QRectF(work)
        if moving:
            area.translate(self.drag["dx"], self.drag["dy"])
            p.setClipping(False)
        for k, (b, colour) in self.grid.items():
            r = QRectF(area.left() + b[0] * area.width(), area.top() + b[1] * area.height(),
                       (b[2] - b[0]) * area.width(), (b[3] - b[1]) * area.height()).adjusted(1, 1, -1, -1)
            col = QColor(colour)
            col.setAlpha(215 if moving else 190)
            p.setBrush(col)
            p.setPen(QPen(QColor(GOOD if moving else "#FFFFFF"), 1.5 if moving else 1))
            p.drawRoundedRect(r, 2, 2)

    def _paint_entries(self, p):
        fm_font = QFont("Segoe UI", 8)
        for e in self.entries:
            r = self.to_view(e["rect"])
            if self.drag and self.drag.get("moving") and self.drag["i"] == e["i"]:
                r.translate(self.drag["dx"], self.drag["dy"])
            col = QColor(e.get("colour") or "#6B7580")
            chosen = self.mode == "choose" and e.get("order")
            col.setAlpha(235 if chosen else 120 if self.mode == "choose" else 225 if e["include"] else 55)
            p.setBrush(col)
            sel = e["i"] == self.sel or chosen
            pen = QPen(QColor(GOOD) if sel else QColor(255, 255, 255, 120 if e["include"] else 70), 2.5 if chosen else 2 if sel else 1)
            if not e["include"]:
                pen.setStyle(Qt.DashLine)
            p.setPen(pen)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), 3, 3)
            pix = e.get("pix")
            s = min(20.0, r.height() * 0.45, r.width() * 0.45)
            if pix and s >= 9:
                p.setOpacity(1.0 if e["include"] else 0.4)
                text_room = r.height() > s + 22 and r.width() > 70
                y = r.center().y() - s / 2 - (7 if text_room else 0)
                p.drawPixmap(QRectF(r.center().x() - s / 2, y, s, s), pix, QRectF(pix.rect()))
                if text_room:
                    p.setFont(fm_font)
                    p.setPen(QColor("#FFFFFF"))
                    p.drawText(QRectF(r.left() + 3, y + s + 2, r.width() - 6, 14), Qt.AlignHCenter,
                               QFontMetrics(fm_font).elidedText(e["name"], Qt.ElideRight, int(r.width() - 6)))
                p.setOpacity(1.0)
            if chosen:
                b = QRectF(r.left() + 4, r.top() + 4, 18, 18)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(GOOD))
                p.drawEllipse(b)
                f = QFont(DISPLAY, 9)
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor(GRAPHITE))
                p.drawText(b, Qt.AlignCenter, str(e["order"]))
            if e.get("state") == "min" and r.width() > 30:
                p.setFont(fm_font)
                p.setPen(QColor(PAPER))
                p.drawText(r.adjusted(3, 0, -3, -2), Qt.AlignRight | Qt.AlignBottom, "min")

    # ---- mouse ----
    def mouseMoveEvent(self, ev):
        pos = ev.position()
        if self.mode == "place" and self.drag and ev.buttons() & Qt.LeftButton:
            dx, dy = pos.x() - self.drag["x"], pos.y() - self.drag["y"]
            if self.drag.get("moving") or abs(dx) + abs(dy) > 4:
                t = self.screen_at(pos)
                self.drag.update(moving=True, dx=dx, dy=dy, over=t.id if t else "")
                self.setCursor(Qt.ClosedHandCursor)
                self.update()
            return
        if self.mode in ("pick", "place"):
            s = self.screen_at(pos)
            sid = s.id if s else ""
            if sid != self.hover:
                self.hover = sid
                self.setToolTip(f"Screen {s.number} - {s.name}, {s.w}×{s.h}" if s else "")
                self.update()
            if self.mode == "place":
                g = self._grid_rect()
                self.setCursor(Qt.OpenHandCursor if g and g.contains(pos) else Qt.PointingHandCursor)
            return
        if self.drag and ev.buttons() & Qt.LeftButton:
            dx, dy = pos.x() - self.drag["x"], pos.y() - self.drag["y"]
            if self.drag.get("moving") or abs(dx) + abs(dy) > 4:
                self.drag.update(moving=True, dx=dx, dy=dy)
                self.setCursor(Qt.ClosedHandCursor)
                self.update()
            return
        e = self.entry_at(pos)
        if self.mode == "choose":
            self.setCursor(Qt.PointingHandCursor if e else Qt.ArrowCursor)
            self.setToolTip((f"{e['name']} - {e.get('title', '')}\nClick to "
                             f"{'take it out of' if e.get('order') else 'put it in'} the group") if e else "")
            return
        self.setCursor(Qt.OpenHandCursor if e else Qt.ArrowCursor)
        self.setToolTip(f"{e['name']} - {e.get('title', '')}\nDrag it to another screen; double-click to "
                        f"{'leave it out' if e['include'] else 'put it back'}" if e else "")

    def leaveEvent(self, _e):
        if self.hover:
            self.hover = ""
            self.update()

    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        pos = ev.position()
        if self.mode == "place":
            g = self._grid_rect()
            if g and g.contains(pos):  # grab the grid: drag it to any screen
                self.drag = {"x": pos.x(), "y": pos.y(), "dx": 0, "dy": 0, "over": ""}
                return
        if self.mode in ("pick", "place"):
            s = self.screen_at(pos)
            if s:
                self.selected = s.id
                self.update()
                self.screenPicked.emit(s.id)
            return
        e = self.entry_at(pos)
        if e and self.mode == "choose":
            self.entryToggled.emit(e["i"])
            return
        if e:
            self.sel = e["i"]
            self.drag = {"i": e["i"], "x": pos.x(), "y": pos.y(), "dx": 0, "dy": 0}
            self.entrySelected.emit(e["i"])
            self.update()

    def mouseReleaseEvent(self, ev):
        d, self.drag = self.drag, None
        self.setCursor(Qt.PointingHandCursor if self.mode in ("pick", "place") else Qt.ArrowCursor)
        if d and self.mode == "place":
            t = self.screen_at(ev.position())
            if d.get("moving") and t and t.id != self.selected:
                self.selected = t.id
                self.screenPicked.emit(t.id)
            self.update()
            return
        if not d or not d.get("moving"):
            self.update()
            return
        e = next((x for x in self.entries if x["i"] == d["i"]), None)
        r = self.to_view(e["rect"]).translated(d["dx"], d["dy"]) if e else None
        target = self.screen_at(r.center()) if r else None
        if e and target and target.id != e.get("screen_id"):
            self.entryMoved.emit(e["i"], target.id)
        self.update()

    def mouseDoubleClickEvent(self, ev):
        if self.mode != "layout":
            return
        e = self.entry_at(ev.position())
        if e:
            self.entryToggled.emit(e["i"])
