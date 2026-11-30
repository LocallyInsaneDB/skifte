"""Switch animations - so Teams and Outlook don't visibly jump and redraw when you switch.

A cover goes over the Teams/Outlook screen showing live DWM thumbnails of both apps - the same thing
Alt+Tab and the taskbar previews use, drawn by Windows itself, no screenshots. At first the thumbnails sit
exactly where the real windows are, so the cover is invisible. The real windows are then moved and resized
underneath while the thumbnails animate, and the cover disappears once everything has settled.

Styles:
  glide   both apps slide and stretch to their new places
  bounce  the same with a little overshoot
  dip     fade to dark, rearrange, fade back in
  zoom    the old view shrinks away, the new one grows in
  slide   the old view slides off to the left, the new one comes in from the right
"""
import ctypes
from ctypes import wintypes as w

from PySide6.QtCore import QEasingCurve, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

import skifte_core as core

STYLES = (("none", "None"), ("glide", "Glide"), ("bounce", "Bounce"), ("dip", "Dip"), ("zoom", "Zoom"),
          ("slide", "Slide"))
SPEEDS = (("quick", "Quick", 0.6), ("normal", "Normal", 1.0), ("slow", "Slow", 1.6))
DURATION = {"glide": 280, "bounce": 420, "dip": 320, "zoom": 340, "slide": 360}  # ms at normal speed
# Apps stacked in one spot: the old one fades away completely while the new one arrives, so it takes longer.
IN_PLACE = {"glide": 620, "bounce": 680, "dip": 720, "zoom": 660, "slide": 660}
# ...and when in that time each one moves: (leaving from, to), (arriving from, to), as parts of the whole switch.
# Dip has a short dark moment between them; the others overlap a little so it never looks like a blackout.
SPANS = {"dip": ((0.0, 0.46), (0.54, 1.0)), "glide": ((0.0, 0.58), (0.32, 1.0)), "slide": ((0.0, 0.52), (0.4, 1.0)),
         "zoom": ((0.0, 0.52), (0.4, 1.0)), "bounce": ((0.0, 0.48), (0.42, 1.0))}
BG = QColor("#0E1114")
# Which way each style goes. Left/right/up/down = the way the motion travels: "left" means the new app comes in
# from the right and the old one leaves to the left. Glide and Bounce only take one when the apps share one spot -
# side by side, they move each app straight to its new place.
MOVES = (("left", "Left"), ("right", "Right"), ("up", "Up"), ("down", "Down"))
DIRECTIONS = {"glide": MOVES, "slide": MOVES, "bounce": (("pop", "Pop"),) + MOVES,
              "zoom": (("in", "Grow in"), ("out", "Shrink in")), "dip": ()}
DEFAULT_DIR = {"glide": "left", "slide": "left", "bounce": "pop", "zoom": "in"}
VEC = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


class DWM_THUMBNAIL_PROPERTIES(ctypes.Structure):
    _fields_ = [("dwFlags", w.DWORD), ("rcDestination", core.RECT), ("rcSource", core.RECT),
                ("opacity", ctypes.c_ubyte), ("fVisible", w.BOOL), ("fSourceClientAreaOnly", w.BOOL)]


TNP_RECTDESTINATION, TNP_OPACITY, TNP_VISIBLE, TNP_SOURCECLIENTAREAONLY = 0x1, 0x4, 0x8, 0x10
_dwm = core.dwmapi
_dwm.DwmRegisterThumbnail.argtypes = [core.HWND, core.HWND, ctypes.POINTER(ctypes.c_void_p)]
_dwm.DwmRegisterThumbnail.restype = ctypes.c_long
_dwm.DwmUnregisterThumbnail.argtypes = [ctypes.c_void_p]
_dwm.DwmUnregisterThumbnail.restype = ctypes.c_long
_dwm.DwmUpdateThumbnailProperties.argtypes = [ctypes.c_void_p, ctypes.POINTER(DWM_THUMBNAIL_PROPERTIES)]
_dwm.DwmUpdateThumbnailProperties.restype = ctypes.c_long
_dwm.DwmFlush.argtypes = []
_dwm.DwmFlush.restype = ctypes.c_long
_gdi = ctypes.WinDLL("gdi32")
_gdi.CreateRectRgn.argtypes = [ctypes.c_int] * 4
_gdi.CreateRectRgn.restype = ctypes.c_void_p
_gdi.CombineRgn.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
_gdi.CombineRgn.restype = ctypes.c_int
_gdi.DeleteObject.argtypes = [ctypes.c_void_p]
_gdi.DeleteObject.restype = w.BOOL
core.user32.SetWindowRgn.argtypes = [core.HWND, ctypes.c_void_p, w.BOOL]
core.user32.SetWindowRgn.restype = ctypes.c_int
RGN_OR = 2


def _lerp(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _scale(r, s):
    cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
    hw, hh = (r[2] - r[0]) * s / 2, (r[3] - r[1]) * s / 2
    return (cx - hw, cy - hh, cx + hw, cy + hh)


def _shift(r, dx, dy=0.0):
    return (r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy)


def _along(r, f, d):
    """r moved by f of its own size the way d points."""
    dx, dy = VEC.get(d, (0, 0))
    return _shift(r, dx * f * (r[2] - r[0]), dy * f * (r[3] - r[1]))


def _part(v, span):
    return min(1.0, max(0.0, (v - span[0]) / (span[1] - span[0])))


def _smooth(x):
    """Eases in and out - fades start and end gently, so nothing pops."""
    return x * x * (3 - 2 * x)


_OUT_CUBIC = QEasingCurve(QEasingCurve.OutCubic)
_OUT_BACK = QEasingCurve(QEasingCurve.OutBack)
_OUT_BACK.setOvershoot(1.4)
_IN_QUAD = QEasingCurve(QEasingCurve.InQuad)
_IN_CUBIC = QEasingCurve(QEasingCurve.InCubic)
_MOVE_BACK = QEasingCurve(QEasingCurve.OutBack)
_MOVE_BACK.setOvershoot(1.1)


def direction_for(style, d=None):
    """The direction to use: d if the style has it, else the style's own default (None for Dip)."""
    codes = [c for c, _ in DIRECTIONS.get(style, ())]
    return d if d in codes else DEFAULT_DIR.get(style)


def uses_direction(style, in_place):
    return bool(DIRECTIONS.get(style)) and (in_place or style not in ("glide", "bounce"))


def describe_direction(style, d, in_place, single=False):
    """In words, for the editor. single: a group of one app, which the hotkey hides and brings back."""
    d = direction_for(style, d)
    if single:
        return describe_toggle(style, d)
    if style == "none":
        return "No animation - the apps just switch."
    if style == "dip":
        return "Fades to dark, then the new app fades in. Dip has no direction."
    if not uses_direction(style, in_place):
        return (f"Side by side, {style.title()} moves each app straight to its new place, so there's no direction "
                "to pick. Stack them in one spot (Arrange page) to give it one.")
    if style == "zoom":
        return ("The old app shrinks away; the new one grows into place." if d == "in" else
                "The old app swells and fades; the new one settles down into place.")
    if d == "pop":
        return "The old app shrinks away; the new one pops up with a little bounce."
    came = {"left": "the right", "right": "the left", "up": "below", "down": "above"}[d]
    went = {"left": "to the left", "right": "to the right", "up": "upwards", "down": "downwards"}[d]
    extra = " and overshoots a touch" if style == "bounce" else ""
    return f"The new app comes in from {came}{extra}; the old one leaves {went}."


def describe_toggle(style, d):
    if style == "none":
        return "No animation - it just hides and comes back."
    if style == "dip":
        return "It fades away when hidden and fades back in when shown. Dip has no direction."
    if style == "zoom":
        return ("It shrinks away when hidden and grows back into place when shown." if d == "in" else
                "It swells and fades when hidden and settles back into place when shown.")
    if d == "pop":
        return "It shrinks away when hidden and pops back up with a little bounce when shown."
    came = {"left": "the right", "right": "the left", "up": "below", "down": "above"}[d]
    went = {"left": "to the left", "right": "to the right", "up": "upwards", "down": "downwards"}[d]
    return f"It leaves {went} when hidden and comes back in from {came} when shown."


def toggle_share(style, hide):
    """How much of the full one-spot switch hiding (its leaving part) or showing (its arriving part) takes."""
    spans = SPANS.get(style, SPANS["dip"])
    return spans[0][1] if hide else 1 - spans[1][0]


def toggle_frame(style, d, v, rect, hide):
    """One app on its own at v (0..1): (rect, opacity) as it leaves (hide) or arrives (show)."""
    spans = SPANS.get(style, SPANS["dip"])
    if hide:
        return in_place_frame(style, d, v * spans[0][1], rect, None)[0]
    return in_place_frame(style, d, spans[1][0] + v * (1 - spans[1][0]), None, rect)[1]


def in_place_frame(style, d, v, old, new):
    """One spot, at v (0..1) of the whole switch: ((rect, opacity), (rect, opacity)) for the app leaving and the one
    arriving on top. The old one eases out until it's completely gone; opacity always fades smoothly, only the
    movement has character. Used by the real switch and by the editor's preview."""
    spans = SPANS.get(style, SPANS["dip"])
    a, b = _part(v, spans[0]), _part(v, spans[1])
    fa, fb = _smooth(a), _smooth(b)
    d = direction_for(style, d)
    ro, rn = old, new
    if old:
        if style == "zoom":
            ro = _scale(old, 1 + (0.05 if d == "out" else -0.05) * fa)
        elif style == "bounce":
            ro = _scale(old, 1 - 0.05 * fa) if d == "pop" else _along(old, 0.04 * fa, d)
        elif style == "slide":
            ro = _along(old, 0.08 * _IN_QUAD.valueForProgress(a), d)
        elif style == "glide":
            ro = _along(old, 0.04 * fa, d)
    if new:
        m = _OUT_CUBIC.valueForProgress(b)
        if style == "zoom":
            rn = _scale(new, (1.05 - 0.05 * m) if d == "out" else (0.95 + 0.05 * m))
        elif style == "bounce":
            k = _OUT_BACK.valueForProgress(b)
            rn = _scale(new, 0.92 + 0.08 * k) if d == "pop" else _along(new, -0.07 * (1 - k), d)
        elif style == "slide":
            rn = _along(new, -0.08 * (1 - m), d)
        elif style == "glide":
            rn = _along(new, -0.06 * (1 - m), d)
    return (ro, int(255 * (1 - fa))), (rn, int(255 * fb))


def out_step(style, d, r, e, span):
    """Apps changing places: one app's old view on the way out (e 0..1). span = (width, height) of the screen."""
    d, op = direction_for(style, d), int(255 * (1 - e))
    if style == "zoom":
        return _scale(r, 1 + (0.08 if d == "out" else -0.08) * e), op
    if style == "slide":
        dx, dy = VEC.get(d, (-1, 0))
        return _shift(r, 0.2 * span[0] * dx * e, 0.2 * span[1] * dy * e), op
    return r, op


def in_step(style, d, r, e, span):
    """...and its new view on the way in."""
    d, op = direction_for(style, d), int(255 * min(1.0, e))
    if style == "zoom":
        return _scale(r, (1.06 - 0.06 * e) if d == "out" else (0.94 + 0.06 * e)), op
    if style == "slide":
        dx, dy = VEC.get(d, (-1, 0))
        return _shift(r, -0.2 * span[0] * dx * (1 - e), -0.2 * span[1] * dy * (1 - e)), op
    return r, op


# apps changing places, as one timeline for the preview: out until OUT_END, a dark moment, in from IN_START
OUT_END, IN_START = 0.40, 0.47


def moving_frame(style, d, v, old, new, span):
    """Apps changing places, at v (0..1): (rect, opacity) for one app going from old to new - what the real switch
    does in its phases (Glide/Bounce move at once; the others go out, the windows move, then come in)."""
    if style in ("glide", "bounce"):
        e = (_MOVE_BACK if style == "bounce" else _OUT_CUBIC).valueForProgress(v)
        if old and new:
            return _lerp(old, new, e), 255
        if new:
            return new, int(255 * min(1.0, e))
        return old, int(255 * (1 - min(1.0, e)))
    if v < OUT_END:
        return out_step(style, d, old, _IN_CUBIC.valueForProgress(v / OUT_END), span) if old else (None, 0)
    if v < IN_START:
        return None, 0
    e = _OUT_CUBIC.valueForProgress((v - IN_START) / (1 - IN_START))
    return in_step(style, d, new, e, span) if new else (None, 0)


class SwitchCover(QWidget):
    """One reusable cover. run() returns False if it can't animate - then just move the windows."""

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.busy = False
        self.thumbs = []
        self.phase = ""
        self.anim = QVariantAnimation(self)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.valueChanged.connect(self._frame)
        self.anim.finished.connect(self._phase_done)
        self.curve = QEasingCurve(QEasingCurve.OutCubic)
        self.on_done = None
        self.top = self.leaving = self.toggle = None
        self.leaves, self.tops = [], []  # hiding / showing: the windows going away / coming back

    def anchor(self):
        """While a switch runs: the cover, which windows raised under it have to stay below."""
        return int(self.winId()) if self.busy and self.isVisible() else 0

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), BG)
        p.end()

    # ---- running ----
    def run(self, style, screen, qgeom, hwnds, move, speed=1.0, on_done=None, region=None, in_place=False,
            direction=None):
        """hwnds: back window first, chosen last. move(): moves the real windows (called once, under the cover)."""
        if style not in DURATION or self.busy:
            return False
        self.busy, self.style, self.move_fn, self.on_done = True, style, move, on_done
        self.direction = direction_for(style, direction)
        self.toggle = None
        self.in_place = bool(in_place)
        self.total = max(120, int((IN_PLACE if self.in_place else DURATION)[style] * speed))
        self.work = screen.work
        self.setGeometry(qgeom)
        me = int(self.winId())
        W, H = self.work[2] - self.work[0], self.work[3] - self.work[1]
        core.user32.SetWindowPos(me, None, self.work[0], self.work[1], W, H, core.SWP_NOZORDER | core.SWP_NOACTIVATE)
        self.width_px, self.height_px = W, H
        self._clip_to(me, region)
        # Stand-ins in the order the windows really are on screen (bottom first), so the cover starts out looking
        # exactly like the screen - nothing seems to switch before the animation does.
        z = [x.hwnd for x in core.list_app_windows()]  # top of the stack first
        rank = lambda h: z.index(h) if h in z else len(z)
        self.thumbs, self.top = [], None
        for h in sorted([h for h in hwnds if h], key=rank, reverse=True):
            t = self._register(me, h)
            if t:
                self.thumbs.append(t)
                self._set(t, t["old"], 255 if t["old"] else 0)
        if not self.thumbs:
            self._cleanup()
            return False
        chosen = hwnds[-1] if hwnds else 0
        self.top = self._register(me, chosen) if chosen else None  # the chosen one again, above all: shown as it comes in
        if self.top:
            self._set(self.top, None, 0)
        self.show()
        core.user32.SetWindowPos(me, None, self.work[0], self.work[1], W, H, core.SWP_NOZORDER | core.SWP_NOACTIVATE)
        QApplication.processEvents()
        _dwm.DwmFlush()  # the cover is on screen before anything moves
        # the one on top now - in one spot it's the only one you can see, so it's the only one that leaves
        self.leaving = self.thumbs[-1]
        if self.in_place:  # nothing moves, the new one just goes on top - do it now, under the cover
            self._move()
            self._start("swap", self.total, QEasingCurve.Linear)
        elif style in ("glide", "bounce"):
            self._move()
            curve = QEasingCurve.OutBack if style == "bounce" else QEasingCurve.OutCubic
            self._start("move", self.total, curve)
        else:
            self._start("out", int(self.total * 0.42), QEasingCurve.InCubic)
        return True

    def run_toggle(self, hide, style, screen, qgeom, h, act, speed=1.0, on_done=None, region=None, direction=None):
        """A group that hides and shows (one app, or several together). h: its window, or a list of them, bottom
        first. hide: they ease out over whatever is behind them, then act() hides them. Else act() brings them back
        to their spots first (under the cover) and they ease in. Behind them the cover shows stand-ins for the
        desktop and every window there, in their real order - so it fades into the real screen, not into dark."""
        if style not in DURATION or self.busy:
            return False
        hs = [x for x in (h if isinstance(h, (list, tuple)) else [h]) if x]
        if not hs:
            return False
        self.busy, self.style, self.move_fn, self.on_done = True, style, act, on_done
        self.direction = direction_for(style, direction)
        self.in_place, self.toggle = True, "hide" if hide else "show"
        self.total = max(120, int(IN_PLACE[style] * toggle_share(style, hide) * speed))
        self.work = screen.work
        self.setGeometry(qgeom)
        me = int(self.winId())
        W, H = self.work[2] - self.work[0], self.work[3] - self.work[1]
        core.user32.SetWindowPos(me, None, self.work[0], self.work[1], W, H, core.SWP_NOZORDER | core.SWP_NOACTIVATE)
        self.width_px, self.height_px = W, H
        self._clip_to(me, region)
        self.thumbs, self.top, self.leaving, self.leaves, self.tops = [], None, None, [], []
        desk = core.user32.FindWindowW("Progman", None)  # the desktop: wallpaper and icons
        if desk:
            t = self._register(me, desk)
            if t:
                t["old"] = core.window_rect(desk)
                self.thumbs.append(t)
                self._set(t, t["old"], 255)
        spots = region or []

        def over(r):
            return any(r[0] < b[2] and b[0] < r[2] and r[1] < b[3] and b[1] < r[3] for b in spots)

        for x in reversed(core.list_app_windows()):  # bottom of the stack first
            if core.user32.IsIconic(x.hwnd) or (not hide and x.hwnd in hs) or not over(core.frame_rect(x.hwnd)):
                continue
            t = self._register(me, x.hwnd)
            if t:
                self.thumbs.append(t)
                self._set(t, t["old"], 255)
                if x.hwnd in hs:
                    self.leaves.append(t)
        if hide and not self.leaves:
            self._cleanup()
            return False
        if not hide:
            for x in hs:  # they come in above everything - where they'll be
                t = self._register(me, x)
                if t:
                    self._set(t, None, 0)
                    self.tops.append(t)
        self.show()
        core.user32.SetWindowPos(me, None, self.work[0], self.work[1], W, H, core.SWP_NOZORDER | core.SWP_NOACTIVATE)
        QApplication.processEvents()
        _dwm.DwmFlush()
        if not hide:
            self._move()  # back in their spots, under the cover
            if not any(t["new"] for t in self.tops):
                self._cleanup()
                return True
        self._start("toggle", self.total, QEasingCurve.Linear)
        return True

    def _register(self, me, h):
        th = ctypes.c_void_p()
        if not h or _dwm.DwmRegisterThumbnail(me, h, ctypes.byref(th)) != 0 or not th.value:
            return None
        # where you see it: the thumbnail is the visible window, without the invisible resize border
        return {"h": h, "th": th, "old": None if core.user32.IsIconic(h) else core.frame_rect(h), "new": None}

    def _clip_to(self, me, region):
        """Cover only where the group's windows are and are going - every other window stays as it is."""
        if not region:
            core.user32.SetWindowRgn(me, None, False)
            return
        ox, oy = self.work[0], self.work[1]
        W, H = self.work[2] - ox, self.work[3] - oy
        rgn = _gdi.CreateRectRgn(0, 0, 0, 0)
        for l, t, r, b in region:
            l, t, r, b = max(0, l - ox), max(0, t - oy), min(W, r - ox), min(H, b - oy)
            if r > l and b > t:
                part = _gdi.CreateRectRgn(int(l), int(t), int(r), int(b))
                _gdi.CombineRgn(rgn, rgn, part, RGN_OR)
                _gdi.DeleteObject(part)
        core.user32.SetWindowRgn(me, rgn, False)  # Windows owns the region from here

    def _start(self, phase, ms, curve):
        self.phase = phase
        self.curve = QEasingCurve(curve)
        if curve == QEasingCurve.OutBack:
            self.curve.setOvershoot(1.1)
        self.anim.stop()
        self.anim.setDuration(max(60, ms))
        self.anim.start()

    def _all(self):
        return self.thumbs + ([self.top] if self.top else []) + self.tops

    def _move(self):
        try:
            self.move_fn()
        finally:
            for t in self._all():
                h = t["h"]
                t["new"] = None if (not core.user32.IsWindow(h) or core.user32.IsIconic(h)) else core.frame_rect(h)

    def _phase_done(self):
        if self.phase == "toggle":
            if self.toggle == "hide":
                for t in self.leaves:
                    self._set(t, None, 0)
                self._move()  # now really hide them - nothing to see, the stand-ins are gone already
            self.phase = "hold"
            QTimer.singleShot(40, self._finish)
            return
        if self.phase == "out":
            for t in self._all():
                self._set(t, t["old"], 0)
            self._move()
            self.phase = "wait"
            QTimer.singleShot(70, lambda: self._start("in", int(self.total * 0.58), QEasingCurve.OutCubic))
        elif self.phase in ("in", "move", "cross", "swap"):
            self.phase = "hold"
            QTimer.singleShot(40, self._finish)  # one more frame for the real windows to catch up

    def _finish(self):
        self._cleanup()
        done, self.on_done = self.on_done, None
        if done:
            done()

    def _cleanup(self):
        for t in self._all():
            _dwm.DwmUnregisterThumbnail(t["th"])
        self.thumbs, self.top, self.leaving, self.toggle, self.leaves, self.tops = [], None, None, None, [], []
        self.hide()
        self.busy = False
        self.phase = ""

    # ---- frames ----
    def _frame(self, v):
        v = float(v)
        if self.toggle:
            for t in (self.leaves if self.toggle == "hide" else self.tops):
                r = t["old"] if self.toggle == "hide" else t["new"]
                if r:
                    self._set(t, *toggle_frame(self.style, self.direction, v, r, self.toggle == "hide"))
            return
        e = self.curve.valueForProgress(v)
        chosen = self.top["h"] if self.top else 0
        if self.in_place:
            self._frame_in_place(v)
            return
        if self.phase == "cross":  # in one spot: the chosen app fades in over the old view (Bounce: with a pop)
            t = self.top
            if t and t["new"]:
                if self.style == "bounce":
                    self._set(t, _scale(t["new"], 0.95 + 0.05 * e), int(255 * min(1.0, v * 1.8)))
                else:
                    self._set(t, t["new"], int(255 * min(1.0, e)))
            return
        for t in self.thumbs:
            old, new = t["old"], t["new"]
            if t["h"] == chosen and self.top and self.phase in ("move", "in"):
                self._set(t, None, 0)  # its copy on top carries it from here
                continue
            if self.phase == "move":
                self._glide(t, e)
            elif self.phase == "out" and old:
                self._set(t, *self._out(old, e))
            elif self.phase == "in" and new:
                self._set(t, *self._in(new, e))
        if self.top and self.phase == "move":
            self._glide(self.top, e)
        elif self.top and self.phase == "in" and self.top["new"]:
            self._set(self.top, *self._in(self.top["new"], e))

    def _frame_in_place(self, v):
        """One spot: the old app eases out until it's completely gone, the new one eases in on top."""
        for t in self.thumbs:
            if t is not self.leaving:
                self._set(t, None, 0)  # under the one that's leaving: never let it show through
        old = self.leaving["old"] if self.leaving else None
        new = self.top["new"] if self.top else None
        (ro, oo), (rn, on) = in_place_frame(self.style, self.direction, v, old, new)
        if old:
            self._set(self.leaving, ro, oo)
        if new:
            self._set(self.top, rn, on)

    def _glide(self, t, e):
        old, new = t["old"], t["new"]
        if old and new:
            self._set(t, _lerp(old, new, e), 255)
        elif new:
            self._set(t, new, int(255 * min(1.0, e)))
        elif old:
            self._set(t, old, int(255 * (1 - min(1.0, e))))

    def _out(self, r, e):
        return out_step(self.style, self.direction, r, e, (self.width_px, self.height_px))

    def _in(self, r, e):
        return in_step(self.style, self.direction, r, e, (self.width_px, self.height_px))

    def _set(self, t, rect, opacity):
        p = DWM_THUMBNAIL_PROPERTIES()
        p.dwFlags = TNP_VISIBLE | TNP_OPACITY | (TNP_RECTDESTINATION if rect else 0)
        p.fVisible = bool(rect) and opacity > 0
        p.opacity = max(0, min(255, int(opacity)))
        if rect:
            ox, oy = self.work[0], self.work[1]
            p.rcDestination = core.RECT(int(round(rect[0] - ox)), int(round(rect[1] - oy)),
                                        int(round(rect[2] - ox)), int(round(rect[3] - oy)))
        _dwm.DwmUpdateThumbnailProperties(t["th"], ctypes.byref(p))
