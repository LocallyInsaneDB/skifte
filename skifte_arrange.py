"""Arrange - where Teams and Outlook go, separately for "Teams is chosen" and "Outlook is chosen".

A *scene* is where both apps sit when one of them is chosen (hotkey, island, Show button). There are two
scenes - one per app - so e.g. the chosen app can take the top two-thirds and the other the strip below.

ArrangeCanvas draws the target screen (area above the taskbar, at the screen's real proportions) with one box
per app. Interactive: drag a box to move it; drag an edge or corner to resize it any direction - up, down or
sideways. Edges snap to halves, thirds, quarters and the other box (Alt = free). An edge both boxes share
moves both. Double-click a box for full size and back. The chosen app is always drawn in front, because that
is what you'll see; the selected box's frame and handles are drawn on top even when it's behind.
Not interactive: the small thumbnails in Skifte's window - click one to open the group's settings on Where they go.
ArrangeDialog(embedded=True) is what the group settings window (skifte_app.GroupSettings) shows on its last two tabs.

Boxes are fractions (left, top, right, bottom) of the screen minus the taskbar, measured on the visible
window edges - what skifte_core.show_on() places.
"""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QPushButton, QStackedWidget, QVBoxLayout)
from PySide6.QtWidgets import QWidget

from skifte_motion import (BG, DIRECTIONS, DURATION, IN_PLACE, SPEEDS, STYLES, describe_direction, direction_for,
                           in_place_frame, moving_frame, toggle_frame, toggle_share, uses_direction)

# same palette as skifte_app
GRAPHITE, PAPER, SLATE, RULE, GOOD = "#1E2327", "#F4F5F1", "#566059", "#BCC2BA", "#2FD08E"
DISPLAY = "Bahnschrift"
APP_COLOURS = {"teams": "#5B5FC7", "outlook": "#0F6CBD"}  # the apps' own icon colours
SPARE_COLOURS = ("#C9783C", "#3FA796", "#B85C8E", "#6E8B3D", "#4F7FD0", "#A08A3C", "#8A6FD1")


def colour_for(key):
    """A steady colour for an app that has none of its own."""
    if key in APP_COLOURS:
        return APP_COLOURS[key]
    h = 0
    for ch in key:
        h = (h * 31 + ord(ch)) & 0xFFFF
    return SPARE_COLOURS[h % len(SPARE_COLOURS)]
FULL = (0.0, 0.0, 1.0, 1.0)
SNAPS = (0.0, 0.25, 1 / 3, 0.5, 2 / 3, 0.75, 1.0)
EDGE = 8  # px from a box edge that grabs the edge instead of moving the box
CURSORS = {"L": Qt.SizeHorCursor, "R": Qt.SizeHorCursor, "T": Qt.SizeVerCursor, "B": Qt.SizeVerCursor,
           "LT": Qt.SizeFDiagCursor, "RB": Qt.SizeFDiagCursor, "RT": Qt.SizeBDiagCursor, "LB": Qt.SizeBDiagCursor,
           "M": Qt.SizeAllCursor}
IDX = {"L": 0, "T": 1, "R": 2, "B": 3}
OPPOSITE = {"L": "R", "R": "L", "T": "B", "B": "T"}


def is_full(b, tol=0.01):
    return all(abs(x - y) <= tol for x, y in zip(b, FULL))


def describe(box, work_px):
    """'1080×936 · top' - the size it will really be, and roughly where."""
    if is_full(box):
        return "Full size"
    l, t, r, b = box
    w, h = round((r - l) * work_px[0]), round((b - t) * work_px[1])
    full_w, full_h = l < 0.01 and r > 0.99, t < 0.01 and b > 0.99
    if full_w:
        where = "top" if t < 0.01 else "bottom" if b > 0.99 else "middle"
    elif full_h:
        where = "left" if l < 0.01 else "right" if r > 0.99 else "middle"
    else:
        cx, cy = (l + r) / 2, (t + b) / 2
        where = ("top" if cy < 0.4 else "bottom" if cy > 0.6 else "middle") + \
                (" left" if cx < 0.4 else " right" if cx > 0.6 else "")
    return f"{w}×{h} · {where}"


class ArrangeCanvas(QWidget):
    changed = Signal()
    clicked = Signal()

    def __init__(self, apps, pixmaps, interactive=True, parent=None, thumb_height=84, colours=None):
        super().__init__(parent)
        self.colours = colours or {}
        self.apps = list(apps)                  # [(key, name)]
        self.names = dict(self.apps)
        self.pix = pixmaps or {}
        self.interactive = interactive
        self.thumb_height = thumb_height
        self.boxes = {k: FULL for k, _ in self.apps}
        self.order = [k for k, _ in self.apps]  # drawn in this order: the last one is in front
        self.pinned = None                      # the chosen app: always in front
        self.sel = self.order[-1]
        self.work_px = (1920, 1040)
        self.scale = 1.0
        self.drag = None
        self.guides = []
        self.before_full = {}
        self.setMouseTracking(interactive)
        if not interactive:
            self.setCursor(Qt.PointingHandCursor)

    # ---- state ----
    def set_screen(self, w, h, scale=1.0):
        self.work_px, self.scale = (max(1, w), max(1, h)), scale
        self.updateGeometry()
        self.update()

    def set_boxes(self, boxes):
        for k, b in boxes.items():
            if k in self.boxes:
                self.boxes[k] = tuple(b)
        self.before_full.clear()
        self.update()
        self.changed.emit()

    def set_pinned(self, key):
        """The chosen app of this scene: drawn in front and selected."""
        self.pinned = key
        self.order = [k for k in self.order if k != key] + [key]
        self.sel = key
        self.update()

    def select(self, key):
        self.sel = key
        self.update()
        self.changed.emit()

    def sizeHint(self):
        ratio = self.work_px[0] / self.work_px[1]
        if self.interactive:
            aw, ah = 520.0, 520.0 / ratio
            if ah > 500:
                ah, aw = 500.0, 500.0 * ratio
            return QSize(int(aw) + 32, int(ah) + 42)
        ah = float(self.thumb_height)
        return QSize(int(ah * ratio) + 12, int(ah) + 16)

    # ---- geometry ----
    def area(self):
        pad, bar = (16, 10) if self.interactive else (6, 4)
        W, H = self.width() - 2 * pad, self.height() - 2 * pad - bar
        ratio = self.work_px[0] / self.work_px[1]
        aw, ah = (H * ratio, H) if W / max(1, H) > ratio else (W, W / ratio)
        return QRectF((self.width() - aw) / 2, (self.height() - ah - bar) / 2, aw, ah)

    def to_rect(self, b):
        a = self.area()
        return QRectF(a.x() + b[0] * a.width(), a.y() + b[1] * a.height(),
                      (b[2] - b[0]) * a.width(), (b[3] - b[1]) * a.height())

    def min_size(self):
        """Teams and Outlook won't go much smaller than ~380×320 anyway."""
        return min(0.9, 380 * self.scale / self.work_px[0]), min(0.9, 320 * self.scale / self.work_px[1])

    def label_box(self, k):
        """Where k's icon and name go: its box, or the biggest part of it the box in front leaves showing."""
        l, t, r, b = self.boxes[k]
        for o in self.order[self.order.index(k) + 1:]:
            ol, ot, orr, ob = self.boxes[o]
            cx, cy = (l + r) / 2, (t + b) / 2
            if not (ol <= cx <= orr and ot <= cy <= ob):
                continue
            strips = [(l, t, min(r, ol), b), (max(l, orr), t, r, b), (l, t, r, min(b, ot)), (l, max(t, ob), r, b)]
            strips = [st for st in strips if st[2] - st[0] > 0.02 and st[3] - st[1] > 0.02]
            if strips:
                l, t, r, b = max(strips, key=lambda st: (st[2] - st[0]) * self.work_px[0] * (st[3] - st[1]) * self.work_px[1])
        return (l, t, r, b)

    # ---- drawing ----
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        a = self.area()
        pad, bar = (9, 10) if self.interactive else (4, 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(GRAPHITE))
        rad = 10 if self.interactive else 5
        p.drawRoundedRect(a.adjusted(-pad, -pad, pad, pad + bar), rad, rad)
        p.setBrush(QColor("#3A434A"))
        p.drawRect(a)
        p.setBrush(QColor("#2A3137"))
        p.drawRect(QRectF(a.x(), a.bottom(), a.width(), bar))  # the taskbar
        if self.interactive:
            p.setPen(QPen(QColor(255, 255, 255, 26), 1, Qt.DashLine))
            for f in (1 / 3, 0.5, 2 / 3):
                p.drawLine(QPointF(a.x() + f * a.width(), a.y()), QPointF(a.x() + f * a.width(), a.bottom()))
                p.drawLine(QPointF(a.x(), a.y() + f * a.height()), QPointF(a.right(), a.y() + f * a.height()))
        front = self.order[-1]
        for k in self.order:
            r = self.to_rect(self.boxes[k]).adjusted(1, 1, -1, -1)
            c = QColor(self.colours.get(k) or colour_for(k))
            c.setAlpha(235 if k == front else 205)
            p.setPen(QPen(QColor(255, 255, 255, 80), 1))
            p.setBrush(c)
            p.drawRoundedRect(r, 5 if self.interactive else 2, 5 if self.interactive else 2)
            self.draw_label(p, k, self.to_rect(self.label_box(k)).adjusted(1, 1, -1, -1))
        if self.guides:
            p.setPen(QPen(QColor(GOOD), 2))
            for axis, f in self.guides:
                if axis == "x":
                    x = a.x() + f * a.width()
                    p.drawLine(QPointF(x, a.y()), QPointF(x, a.bottom()))
                else:
                    y = a.y() + f * a.height()
                    p.drawLine(QPointF(a.x(), y), QPointF(a.right(), y))
        if self.interactive and self.sel:
            sr = self.to_rect(self.boxes[self.sel]).adjusted(1, 1, -1, -1)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(255, 255, 255, 235), 2, Qt.SolidLine if self.sel == front else Qt.DashLine))
            p.drawRoundedRect(sr, 5, 5)
            p.setPen(QPen(QColor(GRAPHITE), 1.5))
            p.setBrush(QColor(PAPER))
            for pt in self.handles(sr):
                p.drawRect(QRectF(pt.x() - 4, pt.y() - 4, 8, 8))
        p.end()

    def handles(self, r):
        xs, ys = (r.left(), r.center().x(), r.right()), (r.top(), r.center().y(), r.bottom())
        return [QPointF(x, y) for x in xs for y in ys if not (x == xs[1] and y == ys[1])]

    def draw_label(self, p, k, r):
        pix = self.pix.get(k)
        if not self.interactive:
            s = min(22.0, r.height() * 0.55, r.width() * 0.55)
            if pix and s >= 8:
                p.drawPixmap(QRectF(r.center().x() - s / 2, r.center().y() - s / 2, s, s), pix, QRectF(pix.rect()))
            return
        s = min(44.0, r.height() * 0.32, r.width() * 0.32)
        name_f = QFont(DISPLAY, 11)
        name_f.setBold(True)
        size_f = QFont("Segoe UI", 9)
        lines_h = QFontMetrics(name_f).height() + QFontMetrics(size_f).height()
        show_text = r.height() > s + lines_h + 10 and r.width() > 90
        total = s + (lines_h + 6 if show_text else 0)
        top = r.center().y() - total / 2
        if pix and s >= 12:
            p.drawPixmap(QRectF(r.center().x() - s / 2, top, s, s), pix, QRectF(pix.rect()))
        if show_text:
            y = top + s + 6
            p.setFont(name_f)
            p.setPen(QColor("#FFFFFF"))
            nh = QFontMetrics(name_f).height()
            name = self.names.get(k, k) + ("  (chosen)" if k == self.pinned else "")
            p.drawText(QRectF(r.x(), y, r.width(), nh), Qt.AlignHCenter | Qt.AlignVCenter, name)
            p.setFont(size_f)
            p.setPen(QColor(255, 255, 255, 200))
            p.drawText(QRectF(r.x(), y + nh, r.width(), QFontMetrics(size_f).height()),
                       Qt.AlignHCenter | Qt.AlignVCenter, describe(self.boxes[k], self.work_px))

    # ---- mouse ----
    def _hit_box(self, k, pos):
        r = self.to_rect(self.boxes[k])
        if not r.adjusted(-EDGE / 2, -EDGE / 2, EDGE / 2, EDGE / 2).contains(pos):
            return None
        edges = ""
        if abs(pos.x() - r.left()) <= EDGE:
            edges += "L"
        elif abs(pos.x() - r.right()) <= EDGE:
            edges += "R"
        if abs(pos.y() - r.top()) <= EDGE:
            edges += "T"
        elif abs(pos.y() - r.bottom()) <= EDGE:
            edges += "B"
        return edges or "M"

    def hit(self, pos):
        if self.sel:  # the selected box's edges win, even when it's behind the other one
            e = self._hit_box(self.sel, pos)
            if e and e != "M":
                return self.sel, e
        for k in reversed(self.order):
            e = self._hit_box(k, pos)
            if e:
                return k, e
        return None, None

    def links(self, key, edges):
        """Neighbours whose opposite edge sits on the edge being dragged: they follow it."""
        out = []
        if edges == "M":
            return out
        b = self.boxes[key]
        for e in edges:
            v = b[IDX[e]]
            if v < 0.005 or v > 0.995:
                continue
            for o in self.order:
                if o == key:
                    continue
                ob = self.boxes[o]
                if abs(ob[IDX[OPPOSITE[e]]] - v) > 0.004:
                    continue
                if e in "LR" and min(b[3], ob[3]) - max(b[1], ob[1]) > 0.01 or \
                        e in "TB" and min(b[2], ob[2]) - max(b[0], ob[0]) > 0.01:
                    out.append((o, e))
        return out

    def snap(self, v, axis, key):
        a = self.area()
        thr = 9 / (a.width() if axis == "x" else a.height())
        targets = list(SNAPS)
        for o, b in self.boxes.items():
            if o != key:
                targets += [b[0], b[2]] if axis == "x" else [b[1], b[3]]
        best = min(targets, key=lambda s: abs(s - v))
        return (best, True) if abs(best - v) <= thr else (v, False)

    def mousePressEvent(self, e):
        if not self.interactive:
            if e.button() == Qt.LeftButton:
                self.clicked.emit()
            return
        if e.button() != Qt.LeftButton:
            return
        k, edges = self.hit(e.position())
        if not k:
            return
        self.sel = k
        if not self.pinned:
            self.order.remove(k)
            self.order.append(k)
        self.drag = {"key": k, "edges": edges, "start": e.position(), "boxes": dict(self.boxes),
                     "links": self.links(k, edges)}
        self.update()
        self.changed.emit()

    def mouseMoveEvent(self, e):
        if not self.interactive:
            return
        pos = e.position()
        if not self.drag:
            k, edges = self.hit(pos)
            self.setCursor(CURSORS.get(edges, Qt.ArrowCursor) if k else Qt.ArrowCursor)
            return
        d, a = self.drag, self.area()
        key, edges = d["key"], d["edges"]
        dx, dy = (pos.x() - d["start"].x()) / a.width(), (pos.y() - d["start"].y()) / a.height()
        l, t, r, b = d["boxes"][key]
        free = bool(e.modifiers() & Qt.AltModifier)
        minw, minh = self.min_size()
        self.guides = []
        if edges == "M":
            w, h = r - l, b - t
            nl, nt = max(0.0, min(1 - w, l + dx)), max(0.0, min(1 - h, t + dy))
            if not free:
                nl = self.snap_span(nl, w, "x", key)
                nt = self.snap_span(nt, h, "y", key)
            new = (nl, nt, nl + w, nt + h)
        else:
            nl, nt, nr, nb = l, t, r, b
            if "L" in edges:
                nl = self.snap_edge(max(0.0, min(r - minw, l + dx)), "x", key, free, 0.0, r - minw)
            if "R" in edges:
                nr = self.snap_edge(max(l + minw, min(1.0, r + dx)), "x", key, free, l + minw, 1.0)
            if "T" in edges:
                nt = self.snap_edge(max(0.0, min(b - minh, t + dy)), "y", key, free, 0.0, b - minh)
            if "B" in edges:
                nb = self.snap_edge(max(t + minh, min(1.0, b + dy)), "y", key, free, t + minh, 1.0)
            new = (nl, nt, nr, nb)
            for o, edge in d["links"]:  # a shared edge moves both boxes
                ob = list(d["boxes"][o])
                ob[IDX[OPPOSITE[edge]]] = new[IDX[edge]]
                if ob[2] - ob[0] >= minw - 1e-6 and ob[3] - ob[1] >= minh - 1e-6:
                    self.boxes[o] = tuple(ob)
        self.boxes[key] = new
        self.update()
        self.changed.emit()

    def snap_edge(self, v, axis, key, free, lo, hi):
        if free:
            return v
        s, hit = self.snap(v, axis, key)
        if hit and lo - 1e-6 <= s <= hi + 1e-6:
            self.guides.append((axis, s))
            return s
        return v

    def snap_span(self, start, length, axis, key):
        s1, h1 = self.snap(start, axis, key)
        s2, h2 = self.snap(start + length, axis, key)
        cands = []
        if h1:
            cands.append((abs(s1 - start), s1, s1))
        if h2:
            cands.append((abs(s2 - (start + length)), s2 - length, s2))
        if not cands:
            return start
        _, new_start, line = min(cands)
        if 0 <= new_start <= 1 - length + 1e-6:
            self.guides.append((axis, line))
            return new_start
        return start

    def mouseReleaseEvent(self, _e):
        if self.drag:
            self.drag = None
            self.guides = []
            self.update()
            self.changed.emit()

    def mouseDoubleClickEvent(self, e):
        if not self.interactive:
            return
        k, _ = self.hit(e.position())
        if not k:
            return
        if is_full(self.boxes[k]) and k in self.before_full:
            self.boxes[k] = self.before_full.pop(k)
        else:
            self.before_full[k] = self.boxes[k]
            self.boxes[k] = FULL
        self.update()
        self.changed.emit()


class AnimPreview(QWidget):
    """The group's screen in miniature, switching between its apps over and over with the chosen animation -
    the same steps (skifte_motion) the real switch takes, at the real speed."""

    def __init__(self, apps, pixmaps, colours=None, parent=None):
        super().__init__(parent)
        self.apps = list(apps)
        self.keys = [k for k, _ in self.apps]
        self.names = dict(self.apps)
        self.pix = pixmaps or {}
        self.colours = colours or {}
        self.work_px = (1920, 1040)
        self.scenes, self.stack = {}, False
        self.style, self.dir, self.speed = "glide", None, 1.0
        self.cur, self.nxt, self.v = self.keys[-1], None, None  # v None: resting between switches
        self.hidden = False  # a group that hides and shows: hidden right now
        self.toggles = len(self.keys) == 1  # its hotkey hides and shows it (always so for one app)
        self.anim = QVariantAnimation(self)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.valueChanged.connect(self._tick)
        self.anim.finished.connect(self._landed)
        self.rest = QTimer(self)
        self.rest.setSingleShot(True)
        self.rest.timeout.connect(self.play_next)

    def set_screen(self, w, h):
        self.work_px = (max(1, w), max(1, h))
        self.updateGeometry()

    def sizeHint(self):
        ratio = self.work_px[0] / self.work_px[1]
        aw, ah = 520.0, 520.0 / ratio
        if ah > 500:
            ah, aw = 500.0, 500.0 * ratio
        return QSize(int(aw) + 32, int(ah) + 42)

    def configure(self, style, d, scenes, stack, speed):
        """New settings: start over with them right away."""
        self.style, self.dir, self.scenes, self.stack, self.speed = style, d, scenes, bool(stack), speed
        self.anim.stop()
        self.nxt, self.v, self.hidden = None, None, False
        self.update()
        if self.isVisible():
            self.rest.start(250)

    def scene_for(self, chosen):
        sc = self.scenes.get(chosen) or {}
        if self.stack:
            box = tuple(sc.get(chosen, FULL))
            return {k: box for k in self.keys}
        return {k: tuple(sc.get(k, FULL)) for k in self.keys}

    def in_place(self, chosen):
        return len({tuple(round(x, 3) for x in b) for b in self.scene_for(chosen).values()}) == 1

    def play_next(self):
        if not self.isVisible():
            return
        if self.toggles:  # hide it, then bring it back
            if self.style not in DURATION:
                self.hidden = not self.hidden
                self.update()
                self.rest.start(1100)
                return
            self.nxt = "show" if self.hidden else "hide"
            self.anim.setDuration(max(120, int(IN_PLACE[self.style] * toggle_share(self.style, self.nxt == "hide")
                                               * self.speed)))
            self.anim.start()
            return
        nxt = self.keys[(self.keys.index(self.cur) + 1) % len(self.keys)]
        if self.style not in DURATION:  # None: they just switch
            self.cur = nxt
            self.update()
            self.rest.start(1300)
            return
        self.nxt = nxt
        table = IN_PLACE if self.in_place(nxt) else DURATION
        # apps changing places also wait a moment in the dark while the real windows move
        extra = 0 if self.in_place(nxt) or self.style in ("glide", "bounce") else 70
        self.anim.setDuration(max(120, int(table[self.style] * self.speed)) + extra)
        self.anim.start()

    def _tick(self, v):
        self.v = float(v)
        self.update()

    def _landed(self):
        if self.toggles:
            self.hidden = self.nxt == "hide"
        elif self.nxt:
            self.cur = self.nxt
        self.nxt, self.v = None, None
        self.update()
        self.rest.start(1100)

    def showEvent(self, e):
        super().showEvent(e)
        self.rest.start(300)

    def hideEvent(self, e):
        self.anim.stop()
        self.rest.stop()
        self.nxt, self.v = None, None
        super().hideEvent(e)

    # ---- drawing ----
    def area(self):
        pad, bar = 16, 10
        W, H = self.width() - 2 * pad, self.height() - 2 * pad - bar
        ratio = self.work_px[0] / self.work_px[1]
        aw, ah = (H * ratio, H) if W / max(1, H) > ratio else (W, W / ratio)
        return QRectF((self.width() - aw) / 2, (self.height() - ah - bar) / 2, aw, ah)

    def rect_of(self, b):
        a = self.area()
        return (a.x() + b[0] * a.width(), a.y() + b[1] * a.height(),
                a.x() + b[2] * a.width(), a.y() + b[3] * a.height())

    def draw_app(self, p, k, r, op):
        if not r or op <= 0:
            return
        q = QRectF(r[0], r[1], r[2] - r[0], r[3] - r[1]).adjusted(1, 1, -1, -1)
        p.setOpacity(max(0.0, min(1.0, op / 255)))
        p.setPen(QPen(QColor(255, 255, 255, 80), 1))
        p.setBrush(QColor(self.colours.get(k) or colour_for(k)))
        p.drawRoundedRect(q, 5, 5)
        s = min(44.0, q.height() * 0.3, q.width() * 0.3)
        pix = self.pix.get(k)
        name_f = QFont(DISPLAY, 11)
        name_f.setBold(True)
        nh = QFontMetrics(name_f).height()
        show_name = q.height() > s + nh + 14 and q.width() > 90
        top = q.center().y() - (s + (nh + 6 if show_name else 0)) / 2
        if pix and s >= 12:
            p.drawPixmap(QRectF(q.center().x() - s / 2, top, s, s), pix, QRectF(pix.rect()))
        if show_name:
            p.setFont(name_f)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(QRectF(q.x(), top + s + 6, q.width(), nh), Qt.AlignHCenter | Qt.AlignVCenter,
                       self.names.get(k, k))
        p.setOpacity(1.0)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        a = self.area()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(GRAPHITE))
        p.drawRoundedRect(a.adjusted(-9, -9, 9, 19), 10, 10)
        p.setBrush(QColor("#3A434A"))
        p.drawRect(a)
        p.setBrush(QColor("#2A3137"))
        p.drawRect(QRectF(a.x(), a.bottom(), a.width(), 10))  # the taskbar
        old_sc = self.scene_for(self.cur)
        if self.toggles:  # they leave and come back over what's behind them (no dark cover)
            order = [x for x in self.keys if x != self.cur] + [self.cur]  # the front one on top
            spots = {k: self.rect_of(old_sc[k]) for k in order}
            if self.v is None or not self.nxt:
                if not self.hidden:
                    for k in order:
                        self.draw_app(p, k, spots[k], 255)
            else:
                clip = QPainterPath()
                clip.setFillRule(Qt.WindingFill)
                for r in spots.values():
                    clip.addRect(QRectF(r[0], r[1], r[2] - r[0], r[3] - r[1]))
                p.save()
                p.setClipPath(clip)
                for k in order:
                    self.draw_app(p, k, *toggle_frame(self.style, self.dir, self.v, spots[k], self.nxt == "hide"))
                p.restore()
            p.end()
            return
        if self.v is None or not self.nxt:  # resting: what the screen looks like, the chosen app in front
            for k in [x for x in self.keys if x != self.cur] + [self.cur]:
                self.draw_app(p, k, self.rect_of(old_sc[k]), 255)
            p.end()
            return
        new_sc = self.scene_for(self.nxt)
        # the cover: dark wherever the group's apps are and are going - like on the real screen
        cover = QPainterPath()
        cover.setFillRule(Qt.WindingFill)
        for sc in (old_sc, new_sc):
            for b in sc.values():
                r = self.rect_of(b)
                cover.addRect(QRectF(r[0], r[1], r[2] - r[0], r[3] - r[1]))
        p.save()
        p.setClipPath(cover)
        p.fillRect(a, BG)
        if self.in_place(self.nxt):
            (ro, oo), (rn, on) = in_place_frame(self.style, self.dir, self.v, self.rect_of(old_sc[self.cur]),
                                                self.rect_of(new_sc[self.nxt]))
            self.draw_app(p, self.cur, ro, oo)
            self.draw_app(p, self.nxt, rn, on)
        else:
            span = (a.width(), a.height())
            for k in [x for x in self.keys if x != self.nxt] + [self.nxt]:  # the chosen one on top
                r, op = moving_frame(self.style, self.dir, self.v, self.rect_of(old_sc[k]), self.rect_of(new_sc[k]),
                                     span)
                self.draw_app(p, k, r, op)
        p.restore()
        p.end()


def _seg(labels, parent_layout):
    """Segmented buttons; returns (frame, QButtonGroup)."""
    box = QFrame()
    box.setObjectName("segbox")
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    group = QButtonGroup(box)
    for i, label in enumerate(labels):
        b = QPushButton(label)
        b.setObjectName("seg")
        b.setCheckable(True)
        if i == 0:
            b.setStyleSheet("border-left: none;")
        group.addButton(b, i)
        lay.addWidget(b)
    parent_layout.addWidget(box)
    return box, group


class ArrangeDialog(QDialog):
    """Every scene of one group: where all its apps go when each one is chosen."""

    def __init__(self, parent, screen_label, work_px, scale, apps, pixmaps, scenes, start, on_try, on_capture,
                 colours=None, title="Arrange", stack=False, anim=("glide", None), speed=1.0, on_try_anim=None,
                 page="arrange", hides=False, embedded=False):
        super().__init__(parent)
        self.embedded = embedded  # inside the group's settings window: no page switch or Save of its own
        if embedded:
            self.setWindowFlags(Qt.Widget)
        self.anim_style = anim[0] if anim and anim[0] in dict(STYLES) else "glide"
        self.anim_dirs = dict((anim[1] if anim else None) or {})  # {style: direction} - each style remembers its own
        self.speed, self.on_try_anim = speed, on_try_anim
        self.setWindowTitle(title)
        self.setObjectName("root")
        self.apps = list(apps)
        self.keys = [k for k, _ in self.apps]
        self.names = dict(self.apps)
        self.scenes = {c: {k: tuple(b) for k, b in scenes[c].items()} for c in self.keys}
        self.cur = start if start in self.keys else self.keys[0]
        self.on_try, self.on_capture = on_try, on_capture
        self.stack = bool(stack)
        self.hides = bool(hides) or len(self.keys) == 1  # the hotkey hides and shows the group
        self._syncing = False
        self.pair_only = []  # controls that only make sense when the apps sit in different spots
        two = len(self.keys) == 2

        root = QVBoxLayout(self)
        root.setContentsMargins(*((0, 0, 0, 0) if embedded else (22, 18, 22, 18)))
        root.setSpacing(12)
        pages_row = QHBoxLayout()
        seg_box, self.page_seg = _seg(["Arrange", "Animation"], pages_row)
        seg_box.setVisible(not embedded)
        self.page_seg.idClicked.connect(self.show_page)
        pages_row.addStretch(1)
        root.addLayout(pages_row)  # embedded: there but hidden (the settings window has its own tabs)
        self.pages = QStackedWidget()
        arrange_page = QWidget()
        arr = QVBoxLayout(arrange_page)
        arr.setContentsMargins(0, 0, 0, 0)
        arr.setSpacing(12)
        top = QHBoxLayout()
        _, self.tabs = _seg([f"When {n} is chosen" for _, n in self.apps], top)
        self.tabs.idClicked.connect(lambda i: self.switch(self.keys[i]))
        top.addSpacing(16)
        self.chk_stack = QCheckBox("Stack them in one spot - switching just flips which one is in front")
        self.chk_stack.setChecked(self.stack)
        self.chk_stack.toggled.connect(self.stack_toggled)
        top.addWidget(self.chk_stack)
        top.addStretch(1)
        arr.addLayout(top)

        body = QHBoxLayout()
        body.setSpacing(20)
        self.canvas = ArrangeCanvas(self.apps, pixmaps, interactive=True, colours=colours)
        self.canvas.set_screen(*work_px, scale)
        self.canvas.setFixedSize(self.canvas.sizeHint())
        self.canvas.changed.connect(self.update_info)
        body.addWidget(self.canvas, 0, Qt.AlignTop)

        side = QVBoxLayout()
        side.setSpacing(8)
        t = QLabel(screen_label)
        t.setObjectName("appline")
        t.setWordWrap(True)
        side.addWidget(t)
        hint = QLabel("Each choice has its own arrangement - pick one at the top. The chosen app is in front.\n\n"
                      "Drag a box to move it. Drag an edge or corner to resize it - up, down or sideways. It snaps "
                      "to halves, thirds and the other boxes; hold Alt to place it freely. A shared edge moves both. "
                      "Double-click a box for full size.")
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        side.addWidget(hint)
        self.hint, self.hint_text = hint, hint.text()
        edit_row = QHBoxLayout()
        lab = QLabel("Editing")
        lab.setObjectName("sub")
        edit_row.addWidget(lab)
        picker_box, self.picker = _seg([n for _, n in self.apps], edit_row)
        self.picker.idClicked.connect(lambda i: self.canvas.select(self.keys[i]))
        edit_row.addStretch(1)
        side.addLayout(edit_row)
        self.pair_only += [lab, picker_box]

        q = QLabel("Quick layouts")
        q.setObjectName("cardtitle")
        side.addWidget(q)
        grid = QGridLayout()
        grid.setSpacing(6)
        presets = [
            ("Full size", lambda c, o: {k: FULL for k in [c] + o}),
            ("Stacked", lambda c, o: {c: (0, 0, 1, .5), **self.share(o, (0, .5, 1, 1), across=True)}),
            ("Stacked, chosen bigger", lambda c, o: {c: (0, 0, 1, 2 / 3), **self.share(o, (0, 2 / 3, 1, 1), across=True)}),
            ("Side by side", lambda c, o: {c: (0, 0, .5, 1), **self.share(o, (.5, 0, 1, 1), across=False)}),
            ("Side by side, chosen bigger", lambda c, o: {c: (0, 0, 2 / 3, 1), **self.share(o, (2 / 3, 0, 1, 1), across=False)}),
        ]
        one_spot = {"Stacked": "Top half", "Stacked, chosen bigger": "Top two-thirds", "Side by side": "Left half",
                    "Side by side, chosen bigger": "Left two-thirds"}
        self.preset_btns = []
        for i, (label, fn) in enumerate(presets):
            btn = QPushButton(label)
            btn.clicked.connect(lambda _=False, fn=fn: self.preset(fn))
            grid.addWidget(btn, i // 2, i % 2)
            self.preset_btns.append((btn, label, one_spot.get(label, label)))
        btn = QPushButton("Swap the two boxes" if two else "Rotate the boxes")
        btn.clicked.connect(self.swap_boxes)
        grid.addWidget(btn, len(presets) // 2, len(presets) % 2)
        self.pair_only.append(btn)
        side.addLayout(grid)
        if two:
            self.b_mirror = QPushButton("")
            self.b_mirror.setToolTip("Same layout as the other choice, with the two apps' places swapped -\n"
                                     "whichever app you choose gets the big spot")
            self.b_mirror.clicked.connect(lambda: self.mirror_from(self.other(self.cur)))
            side.addWidget(self.b_mirror)
            self.b_same = QPushButton("")
            self.b_same.setToolTip("Every app exactly where the other choice puts it")
            self.b_same.clicked.connect(lambda: self.same_as(self.other(self.cur)))
            side.addWidget(self.b_same)
            self.pair_only += [self.b_mirror, self.b_same]
        else:
            row = QHBoxLayout()
            lab = QLabel("Copy from")
            lab.setObjectName("sub")
            row.addWidget(lab)
            self.copy_box = QComboBox()
            row.addWidget(self.copy_box, 1)
            side.addLayout(row)
            row = QHBoxLayout()
            self.pair_only += [lab, self.copy_box]
            b = QPushButton("Same places")
            b.setToolTip("Every app exactly where that choice puts it")
            b.clicked.connect(lambda: self.same_as(self.copy_box.currentData()))
            row.addWidget(b)
            self.pair_only.append(b)
            b = QPushButton("Swap places")
            b.setToolTip("That choice's layout, with this app taking the chosen app's spot")
            b.clicked.connect(lambda: self.mirror_from(self.copy_box.currentData()))
            row.addWidget(b)
            self.pair_only.append(b)
            side.addLayout(row)
        btn = QPushButton("Use where they are now")
        btn.setToolTip("Copy the real windows on that screen into this arrangement")
        btn.clicked.connect(self.capture)
        side.addWidget(btn)
        side.addStretch(1)
        self.info = QLabel("")
        self.info.setWordWrap(True)
        side.addWidget(self.info)
        body.addLayout(side, 1)
        arr.addLayout(body)
        self.pages.addWidget(arrange_page)
        self.pages.addWidget(self.build_anim_page(screen_label, pixmaps, colours))
        root.addWidget(self.pages)

        row = QHBoxLayout()
        self.b_try = QPushButton("")
        self.b_try.setToolTip("Moves the real windows now, without saving")
        self.b_try.clicked.connect(lambda: self.on_try(self.current(), self.cur))
        row.addWidget(self.b_try)
        self.note = QLabel("")
        self.note.setObjectName("sub")
        row.addWidget(self.note, 1)
        if not embedded:
            b_cancel = QPushButton("Cancel")
            b_cancel.clicked.connect(self.reject)
            row.addWidget(b_cancel)
            b_save = QPushButton("Save")
            b_save.setObjectName("primary")
            b_save.setDefault(True)
            b_save.clicked.connect(self.accept)
            row.addWidget(b_save)
        root.addLayout(row)
        self.canvas.changed.connect(self.keep_stacked)
        self.switch(self.cur)
        self.stack_toggled(self.stack)
        self.chk_stack.setVisible(len(self.keys) > 1 and not embedded)  # embedded: chosen on the Hotkey page
        if len(self.keys) == 1:  # one app: only where it goes when it's shown
            for wdg in self.pair_only:
                wdg.setVisible(False)
            for btn, _pair, spot in self.preset_btns:
                btn.setText(spot)
            self.tabs.button(0).parentWidget().setVisible(False)
            self.hint.setText("Where the app goes when its hotkey shows it. Drag the box, or its edges and corners - "
                              "or pick a quick layout. Double-click for full size.")
            self.b_try.setText("Try it on the screen")
        self.show_page(1 if page == "animation" else 0)

    # ---- animation page ----
    def build_anim_page(self, screen_label, pixmaps, colours):
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(20)
        self.preview = AnimPreview(self.apps, pixmaps, colours)
        self.preview.toggles = self.hides
        self.preview.set_screen(*self.canvas.work_px)
        self.preview.setFixedSize(self.canvas.sizeHint())
        lay.addWidget(self.preview, 0, Qt.AlignTop)
        side = QVBoxLayout()
        side.setSpacing(8)
        t = QLabel(screen_label)
        t.setObjectName("appline")
        t.setWordWrap(True)
        side.addWidget(t)
        hint = QLabel("How the apps switch when you press the group's hotkey. The preview on the left switches "
                      "between them over and over, the way the real windows will.")
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        side.addWidget(hint)
        q = QLabel("Style")
        q.setObjectName("cardtitle")
        side.addWidget(q)
        row = QHBoxLayout()
        _, self.style_seg = _seg([label for _, label in STYLES], row)
        self.style_seg.idClicked.connect(lambda i: self.style_picked(STYLES[i][0]))
        row.addStretch(1)
        side.addLayout(row)
        self.dir_title = QLabel("Direction")
        self.dir_title.setObjectName("cardtitle")
        side.addWidget(self.dir_title)
        self.dir_group = QButtonGroup(self)
        self.dir_group.setExclusive(True)
        self.dir_btns = {}
        tips = {"left": "Travels left - comes in from the right", "right": "Travels right - comes in from the left",
                "up": "Travels up - comes in from below", "down": "Travels down - comes in from above",
                "pop": "Pops up in place with a little bounce", "in": "Grows into place",
                "out": "Shrinks into place"}

        def dir_btn(code, text):
            b = QPushButton(text)
            b.setObjectName("dir")
            b.setCheckable(True)
            b.setToolTip(tips[code])
            b.clicked.connect(lambda _=False, code=code: self.dir_picked(code))
            self.dir_group.addButton(b)
            self.dir_btns[code] = b
            return b

        self.dir_pad = QWidget()
        grid = QGridLayout(self.dir_pad)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        for code, text, r, c in (("up", "\u2191", 0, 1), ("left", "\u2190", 1, 0), ("pop", "Pop", 1, 1),
                                 ("right", "\u2192", 1, 2), ("down", "\u2193", 2, 1)):
            grid.addWidget(dir_btn(code, text), r, c)
        pad_row = QHBoxLayout()
        pad_row.addWidget(self.dir_pad)
        pad_row.addStretch(1)
        side.addLayout(pad_row)
        self.zoom_row = QWidget()
        zr = QHBoxLayout(self.zoom_row)
        zr.setContentsMargins(0, 0, 0, 0)
        zr.setSpacing(6)
        for code, text in (("in", "Grow in"), ("out", "Shrink in")):
            zr.addWidget(dir_btn(code, text))
        zr.addStretch(1)
        side.addWidget(self.zoom_row)
        self.dir_desc = QLabel("")
        self.dir_desc.setObjectName("sub")
        self.dir_desc.setWordWrap(True)
        side.addWidget(self.dir_desc)
        side.addStretch(1)
        self.b_try_anim = QPushButton("Try it on the screen")
        self.b_try_anim.setToolTip("Switches the real windows there and back with this animation\n"
                                   "(where they go is the saved arrangement)")
        self.b_try_anim.clicked.connect(lambda: self.on_try_anim and self.on_try_anim(self.anim_style,
                                                                                    self.anim_direction()))
        tr = QHBoxLayout()
        tr.addWidget(self.b_try_anim)
        tr.addStretch(1)
        side.addLayout(tr)
        spd = next((label for _c, label, f in SPEEDS if abs(f - self.speed) < 0.01), "Normal")
        note = QLabel(f"Speed: {spd} - the same for every group, under Skifte's Settings tab.")
        note.setObjectName("faint")
        side.addWidget(note)
        holder = QWidget()
        side.setContentsMargins(0, 0, 0, 0)
        holder.setLayout(side)
        holder.setMaximumWidth(560)
        lay.addWidget(holder, 1)
        return page

    def show_page(self, i):
        self.page_seg.button(i).setChecked(True)
        self.pages.setCurrentIndex(i)
        self.b_try.setVisible(i == 0)
        if i == 1:
            self.refresh_anim()

    def anim_direction(self):
        return direction_for(self.anim_style, self.anim_dirs.get(self.anim_style))

    def style_picked(self, code):
        self.anim_style = code
        self.refresh_anim()

    def dir_picked(self, code):
        self.anim_dirs[self.anim_style] = code
        self.refresh_anim()

    def refresh_anim(self):
        style, d = self.anim_style, self.anim_direction()
        codes = [c for c, _ in STYLES]
        self.style_seg.button(codes.index(style)).setChecked(True)
        scenes = self.result()
        in_place = self.stack or all(len({tuple(round(x, 3) for x in b) for b in sc.values()}) == 1
                                     for sc in scenes.values())
        has = uses_direction(style, in_place)
        own = [c for c, _ in DIRECTIONS.get(style, ())]
        self.dir_title.setVisible(has)
        self.dir_pad.setVisible(has and style != "zoom")
        self.zoom_row.setVisible(has and style == "zoom")
        self.dir_btns["pop"].setVisible(style == "bounce")
        if d in self.dir_btns:
            self.dir_btns[d].setChecked(True)
        for c, b in self.dir_btns.items():
            b.setEnabled(c in own)
        self.dir_desc.setText(describe_direction(style, d, in_place, single=self.hides))
        self.b_try_anim.setEnabled(style != "none" and bool(self.on_try_anim))
        self.preview.configure(style, d, scenes, self.stack, self.speed)

    # ---- one spot ----
    def stack_toggled(self, on):
        self.stack = bool(on)
        for w in self.pair_only:
            w.setVisible(not self.stack)
        for btn, pair_label, spot_label in self.preset_btns:
            btn.setText(spot_label if self.stack else pair_label)
        self.hint.setText("All the apps share one spot, and switching flips which one is in front. Drag the box, or "
                          "its edges and corners, to place that spot - or pick a quick layout. Double-click for full "
                          "size." if self.stack else self.hint_text)
        if self.stack:
            self.keep_stacked()

    def keep_stacked(self):
        """In one spot: whatever box the chosen app gets, every app gets, in every choice."""
        if not self.stack or self._syncing:
            return
        box = tuple(self.canvas.boxes[self.cur])
        self._syncing = True
        try:
            for c in self.keys:
                self.scenes[c] = {k: box for k in self.keys}
            self.canvas.set_boxes(self.scenes[self.cur])
        finally:
            self._syncing = False

    # ---- scenes ----
    @staticmethod
    def share(keys, area, across):
        """Split an area evenly between some apps - side by side (across) or stacked."""
        l, t, r, b = area
        n = max(1, len(keys))
        out = {}
        for i, k in enumerate(keys):
            if across:
                out[k] = (l + (r - l) * i / n, t, l + (r - l) * (i + 1) / n, b)
            else:
                out[k] = (l, t + (b - t) * i / n, r, t + (b - t) * (i + 1) / n)
        return out

    def other(self, k):
        return next(x for x in self.keys if x != k)

    def others(self, k):
        return [x for x in self.keys if x != k]

    def current(self):
        return {k: tuple(round(x, 4) for x in v) for k, v in self.canvas.boxes.items()}

    def result(self):
        self.scenes[self.cur] = self.current()
        return {c: dict(sc) for c, sc in self.scenes.items()}

    def switch(self, key):
        if key != self.cur:
            self.scenes[self.cur] = self.current()
        self.cur = key
        self.tabs.button(self.keys.index(key)).setChecked(True)
        self.canvas.set_pinned(key)
        self.canvas.set_boxes(self.scenes[key])
        if len(self.keys) == 2:
            o = self.names[self.other(key)]
            self.b_mirror.setText(f"Mirror “{o} is chosen” (swap places)")
            self.b_same.setText(f"Same as “{o} is chosen”")
        else:
            self.copy_box.clear()
            for k in self.others(key):
                self.copy_box.addItem(f"“{self.names[k]} is chosen”", k)
        self.b_try.setText(f"Try “{self.names[key]} is chosen” on the screen")
        self.note.setText("")
        self.update_info()

    def preset(self, fn):
        self.canvas.set_boxes(fn(self.cur, self.others(self.cur)))

    def swap_boxes(self):
        ks = [self.cur] + self.others(self.cur)
        bx = dict(self.canvas.boxes)
        self.canvas.set_boxes({k: bx[ks[(i + 1) % len(ks)]] for i, k in enumerate(ks)})

    def mirror_from(self, src):
        """src's layout, with this choice's app and src's app trading places."""
        if not src or src == self.cur:
            return
        boxes = dict(self.scenes[src])
        boxes[self.cur], boxes[src] = boxes[src], boxes[self.cur]
        self.canvas.set_boxes(boxes)

    def same_as(self, src):
        if src and src != self.cur:
            self.canvas.set_boxes(dict(self.scenes[src]))

    def capture(self):
        got, msg = self.on_capture()
        if got:
            self.canvas.set_boxes(got)
        self.note.setText(msg)

    def update_info(self):
        self.picker.button(self.keys.index(self.canvas.sel)).setChecked(True)
        c = self.cur
        lines = [f"<b>When {self.names[c]} is chosen</b>"]
        for k in [c] + self.others(c):
            lines.append(f"{self.names[k]}: {describe(self.canvas.boxes[k], self.canvas.work_px)}"
                         + (" <span style='color:#566059'>(in front)</span>" if k == c else ""))
        self.info.setText("<br>".join(lines))
