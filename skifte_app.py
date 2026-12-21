"""Skifte - groups of apps that share a screen, each group on its own hotkey (Teams and Outlook is the first),
arrangements per app, a dynamic-island strip that shows new activity, and saved startup layouts you can bring
back after a restart.

Window + tray app (PySide6). Start it with skifte.cmd (venv pythonw).
Settings and layouts live in %LOCALAPPDATA%\\Skifte. Nothing starts with Windows: pin Skifte.lnk instead.
"""
import copy
import json
import ctypes
import logging
import os
import sys
import time
from collections import Counter
from dataclasses import replace as dc_replace
from types import SimpleNamespace
from ctypes import wintypes as w
from logging.handlers import RotatingFileHandler

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import skifte_core as core  # noqa: E402
import skifte_pages as pages  # noqa: E402
from skifte_arrange import FULL, ArrangeCanvas, ArrangeDialog, _seg, colour_for, describe  # noqa: E402
from skifte_map import ScreenMap  # noqa: E402
import skifte_mouse as mouse  # noqa: E402
from skifte_island import Island, scale_of  # noqa: E402
from skifte_islandpage import IslandPage, can_trigger, default_triggers  # noqa: E402
from skifte_motion import SPEEDS, STYLES, SwitchCover  # noqa: E402
from skifte_haptics import Haptics  # noqa: E402

from PySide6.QtCore import QFileInfo, QPoint, QRectF, QSize, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtGui import (QActionGroup, QColor, QFont, QFontMetrics, QGuiApplication, QIcon, QKeySequence,  # noqa: E402
                           QLinearGradient, QPainter, QPalette, QPen, QPixmap)
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFrame, QHBoxLayout,  # noqa: E402
                               QFileIconProvider, QHeaderView, QInputDialog, QKeySequenceEdit, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QScrollArea,
                               QPlainTextEdit, QPushButton, QRadioButton, QStackedWidget, QSystemTrayIcon,
                               QToolTip,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

log = logging.getLogger("skifte")

DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Skifte")
LAYOUTS = os.path.join(DATA, "layouts")
CONFIG = os.path.join(DATA, "config.json")
DEFAULTS = {"island_screen": None, "island_pos": None, "screen": None, "hotkey": "Ctrl+Alt+Space", "pill": True, "pill_only_new": False, "pill_pos": None,
            "layout": "Startup", "start_missing": True, "front": "teams", "told_tray": False,
            "sizes": {"teams": {"mode": "max"}, "outlook": {"mode": "max"}},
            "keep_focus": True, "anim": "glide", "anim_speed": "normal", "groups": None, "apps": {},
            "mouse": True, "mouse_up": "Ctrl+Alt+Shift+PgUp", "mouse_down": "Ctrl+Alt+Shift+PgDown", "mouse_else": True,
            # the island: size, seconds it stays open for news, opens on switches, {app: {show, on, says}}, extra apps
            "island_size": "normal", "island_hold": 5, "island_on_switch": True, "island_watch": {}, "island_extra": []}
PAIR = {a.key: a for a in core.PAIR}

# The palette.
GROUND, PAPER, GRAPHITE, SLATE, RULE, HATCH = "#E5E7E2", "#F4F5F1", "#1E2327", "#566059", "#BCC2BA", "#9AA19A"
FAINT = "#5F6963"
GOOD, ALERT = "#2FD08E", "#FF6A5F"
INK_GREEN, INK_RED = "#12794F", "#C72F27"
PTEXT = "#F4F5F1"
DISPLAY = "Bahnschrift"

QSS = f"""
* {{ font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 10pt; color: {GRAPHITE}; }}
QWidget#root {{ background: {GROUND}; }}
QLabel {{ background: transparent; }}
QLabel#appname {{ font-family: {DISPLAY}; font-size: 26pt; font-weight: 600; }}
QLabel#cardtitle {{ font-family: {DISPLAY}; font-size: 12pt; font-weight: 600; border-top: 2px solid {GRAPHITE}; padding-top: 10px; }}
QLabel#sub {{ color: {SLATE}; }}
QLabel#faint {{ color: {FAINT}; }}
QLabel#emoji {{ font-family: "Segoe UI Emoji"; font-size: 20pt; }}
QLabel#appline {{ font-family: {DISPLAY}; font-size: 13pt; font-weight: 600; }}
QLabel#ok {{ color: {INK_GREEN}; font-weight: 600; }}
QLabel#bad {{ color: {INK_RED}; font-weight: 600; }}
QFrame#row {{ background: {PAPER}; border: 2px solid {RULE}; border-radius: 10px; }}
QFrame#rownew {{ background: {PAPER}; border: 2px solid {INK_RED}; border-radius: 10px; }}
QPushButton {{ background: transparent; border: 2px solid {GRAPHITE}; border-radius: 6px; padding: 7px 14px; font-weight: 600; }}
QPushButton:hover {{ background: rgba(30, 35, 39, 22); }}
QPushButton:pressed {{ background: rgba(30, 35, 39, 44); }}
QPushButton:disabled {{ color: {HATCH}; border-color: {HATCH}; }}
QPushButton#primary {{ background: {GRAPHITE}; color: {PAPER}; }}
QPushButton#primary:hover {{ background: #343B41; }}
QPushButton#primary:disabled {{ background: {HATCH}; border-color: {HATCH}; color: {PAPER}; }}
QPushButton#seg {{ background: {PAPER}; border: none; border-left: 2px solid {GRAPHITE}; border-radius: 0; padding: 8px 16px; font-weight: 600; }}
QPushButton#seg:first {{ border-left: none; }}
QPushButton#seg:hover {{ background: #E3E5DF; }}
QPushButton#seg:checked {{ background: {GRAPHITE}; color: {PAPER}; }}
QFrame#segbox {{ background: {PAPER}; border: 2px solid {GRAPHITE}; border-radius: 7px; }}
QPushButton#dir {{ min-width: 46px; padding: 6px 10px; font-size: 12pt; }}
QPushButton#dir:checked {{ background: {GRAPHITE}; color: {PAPER}; }}
QPushButton#lmore {{ padding: 4px 0; font-size: 13pt; }}
QPushButton#lmore::menu-indicator {{ image: none; width: 0; }}
QComboBox {{ background: {PAPER}; border: 2px solid {GRAPHITE}; border-radius: 5px; padding: 6px 10px; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {PAPER}; border: 2px solid {GRAPHITE}; selection-background-color: {GRAPHITE}; selection-color: {PAPER}; outline: 0; padding: 4px; }}
QKeySequenceEdit QLineEdit {{ background: {PAPER}; border: 2px solid {GRAPHITE}; border-radius: 5px; padding: 6px 10px; font-family: {DISPLAY}; font-size: 12pt; }}
QKeySequenceEdit QLineEdit:disabled {{ color: {GRAPHITE}; border-color: {RULE}; }}
QTreeWidget {{ background: {PAPER}; border: 2px solid {GRAPHITE}; border-radius: 6px; padding: 4px; outline: 0; }}
QTreeWidget::item {{ padding: 4px 2px; }}
QTreeWidget::item:selected {{ background: #DADDD6; color: {GRAPHITE}; }}
QHeaderView::section {{ background: {PAPER}; border: none; border-bottom: 1px solid {RULE}; padding: 4px 6px; font-weight: 600; color: {SLATE}; }}
QPlainTextEdit {{ background: {PAPER}; border: 1px solid {RULE}; border-radius: 6px; font-family: "Cascadia Mono", Consolas; font-size: 9pt; }}
QMenu {{ background: {PAPER}; border: 2px solid {GRAPHITE}; border-radius: 6px; padding: 6px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: {GRAPHITE}; color: {PAPER}; }}
QMenu::item:disabled {{ color: {HATCH}; }}
QMenu::separator {{ height: 1px; background: {RULE}; margin: 5px 8px; }}
QToolTip {{ background: {PAPER}; color: {GRAPHITE}; border: 1px solid {GRAPHITE}; padding: 4px; }}
QScrollArea, QWidget#page {{ background: transparent; border: none; }}
QFrame#group {{ background: {PAPER}; border: 2px solid {RULE}; border-radius: 12px; }}
QFrame#group QFrame#row, QFrame#group QFrame#rownew {{ background: {GROUND}; }}
QLineEdit {{ background: {PAPER}; border: 2px solid {GRAPHITE}; border-radius: 5px; padding: 6px 10px; }}
QListWidget {{ background: {PAPER}; border: 2px solid {GRAPHITE}; border-radius: 6px; padding: 4px; outline: 0; }}
QListWidget::item {{ padding: 5px 4px; }}
QListWidget::item:selected {{ background: #DADDD6; color: {GRAPHITE}; }}
QFrame#chip {{ background: {GROUND}; border: 1px solid {RULE}; border-radius: 8px; }}
QFrame#chip:hover {{ border-color: {GRAPHITE}; }}
QFrame#chipnew {{ background: {GROUND}; border: 1px solid {INK_RED}; border-radius: 8px; }}
QLabel#chipname {{ font-weight: 600; }}
QLabel#count {{ color: {INK_RED}; font-weight: 700; }}
QPushButton#hotkey {{ font-family: {DISPLAY}; font-size: 11pt; background: {GROUND}; border: 2px solid {GRAPHITE}; }}
QPushButton#trig {{ background: {PAPER}; border: 1px solid {RULE}; border-radius: 12px; padding: 3px 11px; font-weight: 600; font-size: 9pt; color: {SLATE}; }}
QPushButton#trig:hover {{ border-color: {GRAPHITE}; }}
QPushButton#trig:checked {{ background: {GRAPHITE}; border-color: {GRAPHITE}; color: {PAPER}; }}
QPushButton#trig:disabled {{ color: {HATCH}; border-color: {RULE}; background: transparent; }}
QPushButton#more {{ padding: 4px 0; font-size: 13pt; }}
QLabel#mouse {{ font-family: "Segoe UI Emoji"; font-size: 12pt; }}
QPushButton#more::menu-indicator {{ image: none; width: 0; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {RULE}; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
"""


def make_icon(dot=False):
    """Two stacked windows on a graphite tile - green behind, paper in front; dot = something new."""
    icon = QIcon()
    for s in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        pm = QPixmap(s, s)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        tile = QRectF(s * 0.04, s * 0.04, s * 0.92, s * 0.92)
        g = QLinearGradient(tile.topLeft(), tile.bottomRight())
        g.setColorAt(0, QColor("#46515A"))
        g.setColorAt(1, QColor(GRAPHITE))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(tile, s * 0.22, s * 0.22)
        p.setBrush(QColor(GOOD))
        p.drawRoundedRect(QRectF(s * 0.36, s * 0.20, s * 0.44, s * 0.38), s * 0.07, s * 0.07)
        p.setPen(QPen(QColor(GRAPHITE), max(1.0, s * 0.045)))
        p.setBrush(QColor(PAPER))
        p.drawRoundedRect(QRectF(s * 0.20, s * 0.40, s * 0.46, s * 0.40), s * 0.07, s * 0.07)
        if dot:
            p.setPen(QPen(QColor(GRAPHITE), max(1.0, s * 0.04)))
            p.setBrush(QColor(ALERT))
            p.drawEllipse(QRectF(s * 0.60, s * 0.02, s * 0.38, s * 0.38))
        p.end()
        icon.addPixmap(pm)
    return icon


def layout_path(name):
    safe = "".join(c for c in name if c.isalnum() or c in " -_").strip() or "Startup"
    return os.path.join(LAYOUTS, safe + ".json")


# ---- the global hotkey: RegisterHotKey on a window that is never shown ---------------------------------
# The same window also hears the taskbar's news (RegisterShellHookWindow - the documented way a taskbar learns
# that a window flashes for attention; no hook into other programs, nothing watches input).
HSHELL_FLASH = 0x8006


class HotkeyHost(QWidget):
    pressed = Signal(int)
    flashed = Signal(int)  # a window's taskbar button started flashing

    def __init__(self):
        super().__init__(None, Qt.Tool)
        self.setAttribute(Qt.WA_DontShowOnScreen)
        self.shell_on = self.shell_seen = False  # set before the window exists: making it already sends messages
        self.shell_msg = 0
        self.active = {}
        self.hwnd = int(self.winId())
        self.shell_msg = core.user32.RegisterWindowMessageW("SHELLHOOK")
        self.shell_on = bool(self.shell_msg and core.user32.RegisterShellHookWindow(self.hwnd))

    def stop_shell(self):
        if self.shell_on:
            core.user32.DeregisterShellHookWindow(self.hwnd)
            self.shell_on = False

    def register(self, hid, text):
        self.unregister(hid)
        parsed = core.parse_hotkey(text)
        if not parsed:
            return "Use a key together with Ctrl, Alt, Shift or Win"
        if not core.user32.RegisterHotKey(self.hwnd, hid, parsed[0] | core.MOD_NOREPEAT, parsed[1]):
            return "Another app already uses that combination"
        self.active[hid] = text
        return ""

    def unregister(self, hid):
        if self.active.pop(hid, None) is not None:
            core.user32.UnregisterHotKey(self.hwnd, hid)

    def nativeEvent(self, event_type, message):
        try:
            msg = w.MSG.from_address(int(message))
            if msg.message == core.WM_HOTKEY:
                self.pressed.emit(int(msg.wParam))
                return True, 0
            if self.shell_on and msg.message == self.shell_msg:
                if not self.shell_seen:
                    self.shell_seen = True
                    log.info("taskbar news is arriving (first: code %#x)", int(msg.wParam))
                if int(msg.wParam) == HSHELL_FLASH and msg.lParam:
                    self.flashed.emit(int(msg.lParam))
                return False, 0
        except (TypeError, ValueError):
            pass
        return False, 0


# ---- the island (dynamic-island style notifications + switch strip) lives in skifte_island.py ----------


# ---- one app in a group card ---------------------------------------------------------------------------------
class AppChip(QFrame):
    """Icon, name and what's new. Click it to bring the app up."""

    def __init__(self, app, on_show, pix=None):
        super().__init__()
        self.key, self.on_show = app.key, on_show
        self.setObjectName("chip")
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 5, 10, 5)
        lay.setSpacing(8)
        ic = QLabel()
        if pix:
            shown = pix.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            shown.setDevicePixelRatio(2.0)
            ic.setPixmap(shown)
        else:
            ic.setText(app.emoji)
        ic.setFixedWidth(22)
        lay.addWidget(ic)
        name = QLabel(app.name)
        name.setObjectName("chipname")
        lay.addWidget(name)
        self.status = QLabel("")
        self.status.setObjectName("sub")
        lay.addWidget(self.status, 1)
        self.count = QLabel("")
        self.count.setObjectName("count")
        lay.addWidget(self.count)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.on_show(self.key)

    def set_size(self, text):
        self.setToolTip(f"{text}\nClick to bring it up")

    def set_state(self, text, new, running):
        self.status.setText(text)
        self.count.setText("●" if new else "")
        name = "chipnew" if new else "chip"
        if self.objectName() != name:
            self.setObjectName(name)
            self.style().unpolish(self)
            self.style().polish(self)


INK_AMBER = "#9A6200"   # "being worked on", readable on the paper colour
RESTORE_INK = {"done": INK_GREEN, "warn": INK_AMBER, "busy": INK_AMBER, "fail": INK_RED, "wait": FAINT}
RESTORE_DOT = {"done": GOOD, "warn": "#F2A81D", "busy": "#F2A81D", "fail": ALERT, "wait": HATCH}
RESTORE_ORDER = {"fail": 0, "warn": 1, "busy": 2, "wait": 3, "done": 4}


class RestoreRows(QWidget):
    """One line per window of the layout being restored: dot, icon, app, window title, and how far it is."""
    ROW = 30

    def __init__(self):
        super().__init__()
        self.rows = []   # (kind, app, title, words, pixmap or None)

    def set_rows(self, rows):
        self.rows = rows
        self.setMinimumHeight(max(1, len(rows)) * self.ROW)
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        bold = QFont(self.font())
        bold.setWeight(QFont.DemiBold)
        fm, fmb = QFontMetrics(self.font()), QFontMetrics(bold)
        w = self.width()
        for n, (kind, app, title, words, pix) in enumerate(self.rows):
            y = n * self.ROW
            mid = y + self.ROW / 2
            if n:
                p.setPen(QPen(QColor(RULE), 1))
                p.drawLine(12, y, w - 12, y)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(RESTORE_DOT[kind]))
            if kind == "wait":   # nothing has happened yet: a ring, not a dot
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(HATCH), 2))
            p.drawEllipse(QRectF(14, mid - 4.5, 9, 9))
            if pix is not None:
                p.drawPixmap(QRectF(34, mid - 9, 18, 18), pix, QRectF(pix.rect()))
            p.setFont(self.font())
            sw = fm.horizontalAdvance(words)
            p.setPen(QColor(RESTORE_INK[kind]))
            p.setFont(bold if kind in ("fail", "warn") else self.font())
            sw = (fmb if kind in ("fail", "warn") else fm).horizontalAdvance(words)
            p.drawText(QRectF(w - 14 - sw, y, sw, self.ROW), Qt.AlignVCenter | Qt.AlignLeft, words)
            room = w - 14 - sw - 16 - 62
            p.setFont(bold)
            p.setPen(QColor(GRAPHITE if kind != "wait" else SLATE))
            name = fmb.elidedText(app, Qt.ElideRight, max(40, min(190, room)))
            p.drawText(QRectF(62, y, room, self.ROW), Qt.AlignVCenter | Qt.AlignLeft, name)
            used = fmb.horizontalAdvance(name) + 12
            if room - used > 60 and title:
                p.setFont(self.font())
                p.setPen(QColor(SLATE))
                p.drawText(QRectF(62 + used, y, room - used, self.ROW), Qt.AlignVCenter | Qt.AlignLeft,
                           fm.elidedText(title, Qt.ElideRight, room - used))
        p.end()


class RestorePanel(QFrame):
    """What Restore is doing, under the Restore button: a headline with a count and a bar for the whole layout,
    then every window with its own state - the ones that need a look first, the finished ones last."""

    def __init__(self, pix_for):
        super().__init__()
        self.setObjectName("row")
        pol = self.sizePolicy()
        pol.setVerticalPolicy(type(pol).Policy.Maximum)   # as tall as what it shows, never stretched
        self.setSizePolicy(pol)
        self.pix_for = pix_for
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 10, 4, 6)
        v.setSpacing(6)
        top = QHBoxLayout()
        top.setContentsMargins(10, 0, 10, 0)
        self.head = QLabel("")
        self.head.setObjectName("appline")
        self.count = QLabel("")
        self.count.setObjectName("sub")
        top.addWidget(self.head, 1)
        top.addWidget(self.count)
        v.addLayout(top)
        self.bar = QFrame()
        self.bar.setFixedHeight(6)
        self.bar_frac, self.bar_colour = 0.0, GRAPHITE
        self.bar.paintEvent = self._paint_bar
        barrow = QHBoxLayout()
        barrow.setContentsMargins(10, 0, 10, 0)
        barrow.addWidget(self.bar)
        v.addLayout(barrow)
        self.foot = QLabel("")
        self.foot.setObjectName("sub")
        self.foot.setWordWrap(True)
        self.foot.setContentsMargins(10, 0, 10, 0)
        v.addWidget(self.foot)
        self.rows = RestoreRows()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.rows)
        self.rows.setObjectName("page")
        v.addWidget(self.scroll)
        self.idle()

    def _paint_bar(self, _ev):
        p = QPainter(self.bar)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.bar.rect())
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(RULE))
        p.drawRoundedRect(r, 3, 3)
        if self.bar_frac > 0:
            p.setBrush(QColor(self.bar_colour))
            p.drawRoundedRect(QRectF(0, 0, max(6.0, r.width() * min(1.0, self.bar_frac)), r.height()), 3, 3)
        p.end()

    def idle(self, note=""):
        """Before any restore: just a quiet line (or a note, like 'Sorted 9 windows by desktop')."""
        self.head.hide()
        self.count.hide()
        self.bar.hide()
        self.scroll.hide()
        self.foot.setText(note or "Press Restore and every window's progress shows here: started, placed, on its desktop.")
        self.foot.show()
        self.setMaximumHeight(16777215)

    def show_run(self, name, entries, states, finished, note=""):
        """entries: the layout's windows; states: (kind, words) for each, from Restorer.status."""
        total = len(entries)
        n_done = sum(1 for k, _w in states if k in ("done", "warn"))
        n_fail = sum(1 for k, _w in states if k == "fail")
        if not finished:
            self.head.setText(f"Restoring “{name}”…")
        elif n_fail:
            self.head.setText(f"“{name}” is back, except {n_fail} window{'s' if n_fail != 1 else ''}")
        else:
            self.head.setText(f"“{name}” is back")
        self.count.setText(f"{n_done} of {total} in place")
        self.bar_frac = (n_done / total) if total else 1.0
        self.bar_colour = GRAPHITE if not finished else INK_RED if n_fail and not n_done else INK_GREEN
        self.bar.update()
        order = sorted(range(total), key=lambda i: (RESTORE_ORDER[states[i][0]], i))
        self.rows.set_rows([(states[i][0], entries[i].get("app", "?"), entries[i].get("title", ""), states[i][1],
                             self.pix_for(entries[i])) for i in order])
        self.foot.setText(note)
        self.foot.setVisible(bool(note))
        for x in (self.head, self.count, self.bar, self.scroll):
            x.show()
        self.scroll.setFixedHeight(min(total, 5) * RestoreRows.ROW + 2)


def section(title, sub=None):
    box = QVBoxLayout()
    box.setSpacing(6)
    t = QLabel(title)
    t.setObjectName("cardtitle")
    box.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setObjectName("sub")
        s.setWordWrap(True)
        box.addWidget(s)
    return box


HK_BASE = 100  # hotkey ids: HK_BASE + the group's place in the list
HK_MOUSE_UP, HK_MOUSE_DOWN = 90, 91  # what the mouse's gesture up / down send


class PagesDialog(QDialog):
    """The pages a browser window in a startup layout opens with: one address per line, the first is in front."""

    def __init__(self, parent, e, open_now):
        super().__init__(parent)
        self.setWindowTitle(f"Pages - {e.get('app', 'Browser')}")
        self.setObjectName("root")
        b = e.get("browser") or {}
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        root.addLayout(section("Pages to open", "When Restore doesn't find this window open, it opens a new "
                                                "window with these pages, one tab each - the first one in front. "
                                                "One address per line."))
        self.chk = QCheckBox("Open these pages (off = just start the browser, as before)")
        self.chk.setChecked(bool(b.get("open", True)))
        root.addWidget(self.chk)
        self.text = QPlainTextEdit("\n".join(b.get("pages") or []))
        self.text.setPlaceholderText("https://example.com\nhttps://github.com")
        self.text.setMinimumSize(560, 160)
        root.addWidget(self.text, 1)
        known, tabs = len(b.get("pages") or []), int(b.get("tabs") or 0)
        if tabs > known:
            n = QLabel(f"This window had {tabs} tabs when the layout was saved. Skifte can only read the page in "
                       "front, so add the others here - or pick them from an open window below.")
            n.setObjectName("sub")
            n.setWordWrap(True)
            root.addWidget(n)
        row = QHBoxLayout()
        lab = QLabel("Add the page an open window shows")
        lab.setObjectName("sub")
        row.addWidget(lab)
        self.open_box = QComboBox()
        for title, url in open_now:
            self.open_box.addItem(f"{pages.site(url)} - {title[:50]}", url)
        row.addWidget(self.open_box, 1)
        add = QPushButton("Add")
        add.clicked.connect(self.add_open)
        row.addWidget(add)
        if not open_now:
            for wdg in (lab, self.open_box, add):
                wdg.setVisible(False)
        root.addLayout(row)
        row = QHBoxLayout()
        lab = QLabel("Profile")
        lab.setObjectName("sub")
        row.addWidget(lab)
        self.prof = QComboBox()
        for d, name in pages.profiles(e.get("exe", "")):
            self.prof.addItem(name if name == d else f"{name}  ({d})", d)
        i = self.prof.findData(b.get("profile", ""))
        if i >= 0:
            self.prof.setCurrentIndex(i)
        row.addWidget(self.prof)
        row.addStretch(1)
        root.addLayout(row)
        row = QHBoxLayout()
        row.addStretch(1)
        c = QPushButton("Cancel")
        c.clicked.connect(self.reject)
        row.addWidget(c)
        ok = QPushButton("Save")
        ok.setObjectName("primary")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        root.addLayout(row)

    def add_open(self):
        url = self.open_box.currentData()
        if url and url not in self.urls():
            self.text.appendPlainText(url)

    def urls(self):
        out = []
        for line in self.text.toPlainText().splitlines():
            u = pages.clean_url(line)
            if u and u not in out:
                out.append(u)
        return out

    def value(self, old):
        b = dict(old or {})
        b.update(open=self.chk.isChecked(), pages=self.urls(), profile=self.prof.currentData() or b.get("profile", ""))
        return b


class AppsPage(QWidget):
    """Group settings, page Apps: your screens with the windows open now on the left - click a window to put its
    app in the group - and the name, the order and the group's screen on the right."""

    def __init__(self, parent, candidates, chosen, name, screens, screen_id, windows, err):
        super().__init__(parent)
        self.err = err
        self.apps = {k: (app, pix) for k, app, pix, _d in candidates}
        self.open_keys = {core.app_key_for(x) for x in windows}
        self.order = [k for k in chosen if k in self.apps]
        self.screens = screens
        self.windows = windows
        self.name_touched = bool(name)
        self.builtin = {a.key for a in core.PAIR}
        self.counts = Counter(core.app_key_for(x) for x in windows)
        self.desktops, cur = core.list_desktops()
        self.desk_ids = ["all"] + [d for d, _n in self.desktops]
        self.desk = cur if cur in self.desk_ids else "all"
        self.on_change = lambda: None
        body = QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(20)

        left = QVBoxLayout()
        left.setSpacing(6)
        drow = QHBoxLayout()
        lab = QLabel("Desktop")
        lab.setObjectName("sub")
        drow.addWidget(lab)
        _, self.desk_group = _seg(["All desktops"] + [n for _d, n in self.desktops], drow)
        self.desk_group.button(self.desk_ids.index(self.desk)).setChecked(True)
        self.desk_group.idClicked.connect(self.desk_picked)
        drow.addStretch(1)
        left.addLayout(drow)
        self.big = ScreenMap("choose", 380)
        self.big.set_screens(screens)
        self.big.setMinimumWidth(560)
        self.big.entryToggled.connect(self.toggle_entry)
        left.addWidget(self.big, 1)
        hint = QLabel("The windows open now, on your screens as they're laid out. Click a window to put it in the "
                      "group, click again to take it out; the numbers are the order the hotkey goes through them. A "
                      "program with several windows open (Edge, say) joins with just the window you click.")
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        left.addWidget(hint)
        body.addLayout(left, 3)

        side = QVBoxLayout()
        side.setSpacing(8)
        side.addLayout(section("Name"))
        self.name = QLineEdit(name)
        self.name.textEdited.connect(lambda *_: setattr(self, "name_touched", True))
        side.addWidget(self.name)
        side.addLayout(section("Apps, in order"))
        self.list = QListWidget()
        self.list.setIconSize(QSize(20, 20))
        self.list.setMaximumHeight(150)
        side.addWidget(self.list)
        row = QHBoxLayout()
        for label, tip, fn in (("Up", "Earlier in the order", lambda: self.shift(-1)),
                               ("Down", "Later in the order", lambda: self.shift(1)),
                               ("Match\u2026", "What title Skifte looks for to find this window", self.edit_match),
                               ("Take out", "Take the selected app out of the group", self.remove_selected)):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(lambda *_, fn=fn: fn())
            row.addWidget(b)
        row.addStretch(1)
        side.addLayout(row)
        tip = QLabel("Single browser windows are found by the site in their title, other programs' windows by "
                     "their name (ScreenConnect: the computer). Tip: name the window in Edge "
                     "(right-click the tab bar \u2192 Name window) and use that name as its match - Edge keeps "
                     "window names after a restart (not for InPrivate windows).")
        tip.setObjectName("faint")
        tip.setWordWrap(True)
        side.addWidget(tip)
        self.add_row = QHBoxLayout()
        self.add_box = QComboBox()
        self.add_row.addWidget(self.add_box, 1)
        self.add_btn = QPushButton("Add")
        self.add_btn.setToolTip("Add an app that isn't open right now")
        self.add_btn.clicked.connect(lambda *_: self.add_closed())
        self.add_row.addWidget(self.add_btn)
        side.addLayout(self.add_row)
        note = QLabel("Which screen the group goes on is chosen under Where they go.")
        note.setObjectName("faint")
        note.setWordWrap(True)
        side.addWidget(note)
        side.addStretch(1)
        body.addLayout(side, 2)
        self.screen_id = screen_id
        self.refresh()

    # ---- what's chosen ----
    def member_key(self, x):
        """What clicking this window adds: the whole program, or - when it has several windows open - just this one."""
        ak = core.app_key_for(x)
        if ak in self.order or ak in self.builtin or self.counts[ak] < 2:
            if ak not in self.apps:
                self.apps[ak] = (core.app_for_window(x), None)
            return ak
        for k in self.order + [k for k in self.apps if k.startswith("win:")]:  # this very window, seen already
            a = self.apps.get(k, (None, None))[0]
            if a and a.hwnd == x.hwnd:
                return k
        m = core.member_for_window(x)
        # Two windows with the same title (two ScreenConnect sessions to one computer) are still two windows:
        # the second gets its own key and is told apart by its handle.
        live, key, n = {w.hwnd for w in self.windows}, m.key, 1
        while key in self.apps and self.apps[key][0].hwnd != x.hwnd and self.apps[key][0].hwnd in live:
            n += 1
            key = f"{m.key}-{n}"
        if n > 1:
            m = dc_replace(m, key=key, name=f"{m.name} ({n})")
        if key in self.apps:  # known from before, its window since closed: it's this one now
            a, pix = self.apps[key]
            self.apps[key] = (dc_replace(a, hwnd=x.hwnd), pix)
        else:
            self.apps[key] = (m, self.apps.get(ak, (None, None))[1])
        return key

    def desk_picked(self, i):
        self.desk = self.desk_ids[i] if i < len(self.desk_ids) else "all"
        self.refresh()

    def entries(self):
        out = []
        for n, x in reversed(list(enumerate(self.windows))):  # bottom of the stack first
            if self.desk != "all" and x.desktop not in (self.desk, "*"):
                continue
            key = self.member_key(x)
            app, pix = self.apps[key]
            scr = core.screen_of_rect(self.screens, x.normal if x.state == "min" else x.rect)
            out.append({"i": n, "key": key, "name": app.name, "title": x.title, "include": True, "state": x.state,
                        "rect": tuple(scr.work if x.state == "max" and scr else x.normal if x.state == "min" else x.rect),
                        "screen_id": scr.id if scr else "", "colour": colour_for(key), "pix": pix,
                        "order": self.order.index(key) + 1 if key in self.order else 0})
        return out

    def refresh(self):
        self.big.set_entries(self.entries())
        self.open_keys = {self.member_key(x) for x in self.windows} | {core.app_key_for(x) for x in self.windows}
        sel = self.list.currentRow()
        self.list.clear()
        for n, k in enumerate(self.order):
            app, pix = self.apps[k]
            match = f"   \u00b7 finds \u201c{app.title_has}\u201d" if app.title_has else ""
            it = QListWidgetItem(QIcon(pix) if pix else QIcon(),
                                 f"{n + 1}   {app.name}{match}" + ("" if k in self.open_keys else "   (not open)"))
            it.setData(Qt.UserRole, k)
            self.list.addItem(it)
        if 0 <= sel < self.list.count():
            self.list.setCurrentRow(sel)
        self.add_box.clear()
        for k, (app, _pix) in self.apps.items():
            if k not in self.order and k not in self.open_keys:
                self.add_box.addItem(app.name, k)
        has_closed = self.add_box.count() > 0
        self.add_box.setVisible(has_closed)
        self.add_btn.setVisible(has_closed)
        if not self.name_touched:
            self.name.setText(" ⇄ ".join(self.apps[k][0].name for k in self.order))
        self.err.setText("")
        self.on_change()

    def toggle_entry(self, i):
        key = next((e["key"] for e in self.entries() if e["i"] == i), None)
        if not key:
            return
        if key in self.order:
            self.order.remove(key)
        else:
            self.order.append(key)
        self.refresh()

    def shift(self, step):
        row = self.list.currentRow()
        if row < 0:
            return
        new = row + step
        if 0 <= new < len(self.order):
            self.order[row], self.order[new] = self.order[new], self.order[row]
            self.refresh()
            self.list.setCurrentRow(new)

    def edit_match(self):
        row = self.list.currentRow()
        if not 0 <= row < len(self.order):
            self.err.setText("Pick a window in the list first.")
            return
        k = self.order[row]
        app, pix = self.apps[k]
        if not (app.title_has or app.hwnd):
            self.err.setText(f"{app.name} is the whole program - only single windows have a match.")
            return
        text, ok = QInputDialog.getText(self, "Match", "Find this window by a title that contains:", text=app.title_has)
        if ok and text.strip():
            self.apps[k] = (dc_replace(app, title_has=text.strip()), pix)
            self.refresh()

    def remove_selected(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.order):
            self.order.pop(row)
            self.refresh()

    def add_closed(self):
        k = self.add_box.currentData()
        if k and k not in self.order:
            self.order.append(k)
            self.refresh()

    def problem(self):
        if not self.order:
            return ("Put at least one app in the group - click its window on the Apps page. "
                    "With one app, the hotkey hides it and brings it back.")
        return ""

    def defs(self):
        return {k: self.apps[k][0] for k in self.order}

    def name_of(self, k):
        return self.apps[k][0].name

    def pixmaps(self):
        return {k: p for k, (_a, p) in self.apps.items() if p}

    def values(self):
        name = self.name.text().strip() or " ⇄ ".join(self.apps[k][0].name for k in self.order)
        return list(self.order), name, self.screen_id


# What a group's hotkey does - one choice instead of three switches that met in odd ways.
MODES = [
    ("flip", "Flip between them \u2013 each in its own spot",
     "Press it and the next app comes to the front. Each app can have its own place and size for every choice "
     "- set that under Where they go."),
    ("spot", "Flip between them \u2013 all in one spot",
     "The apps share one place on the screen. Pressing it only changes which one is on top."),
    ("hide", "Hide and show them all together",
     "Press it to tuck every app in the group away; press again and they all come back."),
]


def group_mode(g):
    if g and g.get("hide"):
        return "hide"
    return "spot" if g and g.get("stack") else "flip"


class GroupSettings(QDialog):
    """Everything about one group in one window: Apps | Hotkey | Where they go | Animation, one Save."""
    PAGES = ("apps", "hotkey", "arrange", "animation")

    def __init__(self, main, g, candidates, windows, page="apps", start_app=None):
        super().__init__(main if isinstance(main, QWidget) else None)
        self.main, self.g = main, g
        self.setWindowTitle(f"{g['name']} - group settings" if g else "New group")
        self.setObjectName("root")
        self.start_app = start_app
        self.scenes = main.scenes_of(g) if g else {}
        self.anim = ((g or {}).get("anim") or "glide", dict((g or {}).get("anim_dir") or {}))
        self.editor, self.ed_sig = None, None
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        nav = QHBoxLayout()
        _, self.nav = _seg(["Apps", "Hotkey", "Where they go", "Animation"], nav)
        self.nav.idClicked.connect(lambda i: self.show_page(self.PAGES[i]))
        nav.addStretch(1)
        root.addLayout(nav)
        self.err = QLabel("")
        self.err.setObjectName("bad")
        self.err.setWordWrap(True)
        self.pages = QStackedWidget()
        sid = main.target_screen(g).id  # found by id, then by display name (Windows renumbers ids at times)
        self.apps_page = AppsPage(self, candidates, list(g["apps"]) if g else [], g["name"] if g else "",
                                  main.screens, sid, windows, self.err)
        self.pages.addWidget(self.apps_page)
        self.pages.addWidget(self.build_hotkey_page(g))
        self.ed_holder = QWidget()
        self.ed_lay = QVBoxLayout(self.ed_holder)
        self.ed_lay.setContentsMargins(0, 0, 0, 0)
        self.ed_lay.setSpacing(8)
        self.where_row = self.build_where(main.screens, sid)
        self.ed_lay.addWidget(self.where_row)
        self.pages.addWidget(self.ed_holder)
        root.addWidget(self.pages, 1)
        row = QHBoxLayout()
        row.addWidget(self.err, 1)
        b = QPushButton("Cancel")
        b.clicked.connect(self.reject)
        row.addWidget(b)
        b = QPushButton("Save" if g else "Add group")
        b.setObjectName("primary")
        b.setDefault(True)
        b.clicked.connect(self.check)
        row.addWidget(b)
        root.addLayout(row)
        self.apps_page.on_change = self.apps_changed
        self.apps_changed()
        self.resize(1120, 800)
        self.show_page(page if page in self.PAGES else "apps")

    # ---- page: hotkey ----
    def build_hotkey_page(self, g):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        v.addLayout(section("Hotkey", "Click the box and press the keys you want. Leave it empty and the group "
                                      "switches only with the mouse gesture and the card's buttons."))
        row = QHBoxLayout()
        self.hk = QKeySequenceEdit(QKeySequence((g or {}).get("hotkey", "")))
        try:
            self.hk.setMaximumSequenceLength(1)
        except AttributeError:
            pass
        self.hk.setMaximumWidth(260)
        self.hk.keySequenceChanged.connect(lambda *_: self.hotkey_note())
        row.addWidget(self.hk)
        b = QPushButton("No hotkey")
        b.clicked.connect(self.hk.clear)
        row.addWidget(b)
        self.hk_note = QLabel("")
        self.hk_note.setObjectName("sub")
        row.addWidget(self.hk_note, 1)
        v.addLayout(row)
        v.addSpacing(6)
        v.addLayout(section("What the hotkey does"))
        self.mode_box = QWidget()
        mb = QVBoxLayout(self.mode_box)
        mb.setContentsMargins(0, 0, 0, 0)
        mb.setSpacing(4)
        self.mode_group = QButtonGroup(self)
        for i, (code, label, desc) in enumerate(MODES):
            r = QRadioButton(label)
            r.setObjectName("mode")
            self.mode_group.addButton(r, i)
            mb.addWidget(r)
            d = QLabel(desc)
            d.setObjectName("sub")
            d.setWordWrap(True)
            d.setContentsMargins(26, 0, 0, 8)
            mb.addWidget(d)
        self.mode_group.button([c for c, _l, _d in MODES].index(group_mode(g))).setChecked(True)
        self.mode_group.idClicked.connect(lambda *_: self.mode_changed())
        v.addWidget(self.mode_box)
        self.single_note = QLabel("With one app in the group the hotkey always hides it and brings it back; the choice above applies once you add more apps.")
        self.single_note.setObjectName("sub")
        v.addWidget(self.single_note)
        v.addSpacing(6)
        v.addLayout(section("Mouse"))
        self.chk_mouse = QCheckBox("The mouse's gesture button works on this group too")
        self.chk_mouse.setChecked((g or {}).get("mouse", True))
        v.addWidget(self.chk_mouse)
        d = QLabel("Point at one of the group's windows and use the gesture: it does what the hotkey does. "
                   "The gesture itself is set up under Skifte's Settings tab.")
        d.setObjectName("sub")
        d.setWordWrap(True)
        d.setContentsMargins(26, 0, 0, 0)
        v.addWidget(d)
        v.addStretch(1)
        return page

    def hotkey_note(self):
        text = self.hotkey()
        gid = (self.g or {}).get("id")
        other = next((x["name"] for x in self.main.groups() if x["id"] != gid and text
                      and x.get("hotkey", "").lower() == text.lower()), None)
        self.hk_note.setText(f"\u26a0 {other} uses {text} already" if other else "")

    def hotkey(self):
        return self.hk.keySequence().toString(QKeySequence.PortableText)

    def mode(self):
        return MODES[max(0, self.mode_group.checkedId())][0]

    def mode_changed(self):
        if self.editor:
            m = self.mode()
            self.editor.hides = m == "hide" or len(self.apps_page.order) < 2
            self.editor.preview.toggles = self.editor.hides
            self.editor.stack_toggled(m == "spot")
            self.editor.refresh_anim()

    def apps_changed(self):
        many = len(self.apps_page.order) > 1
        self.mode_box.setVisible(True)
        self.single_note.setVisible(not many)
        self.hotkey_note()

    # ---- pages: where they go + animation (one editor, rebuilt when the apps or the screen change) ----
    def saved_as_is(self):
        """The group as saved has these apps on this screen - so trying things on the real windows makes sense."""
        if not self.g:
            return False
        keys, _n, sid = self.apps_page.values()
        return keys == list(self.g["apps"]) and sid == self.main.target_screen(self.g).id

    def ensure_editor(self):
        keys, _name, sid = self.apps_page.values()
        sig = (tuple(keys), sid)
        if self.editor and sig == self.ed_sig:
            return
        if self.editor:
            self.scenes.update(self.editor.result())
            self.anim = (self.editor.anim_style, dict(self.editor.anim_dirs))
            self.ed_lay.removeWidget(self.editor)
            self.editor.deleteLater()
        scenes = {c: {k: tuple((self.scenes.get(c) or {}).get(k, FULL)) for k in keys} for c in keys}
        scr = next((s for s in self.main.screens if s.id == sid), None) or self.main.target_screen(self.g)
        w, h = scr.work[2] - scr.work[0], scr.work[3] - scr.work[1]
        speed = next((f for c, _l, f in SPEEDS if c == self.main.cfg.get("anim_speed", "normal")), 1.0)
        pix = dict(self.main.app_pix_ok())
        pix.update(self.apps_page.pixmaps())
        front = self.start_app if self.start_app in keys else (self.g or {}).get("front")
        m = self.mode()
        gid = (self.g or {}).get("id")
        self.editor = ArrangeDialog(
            self.ed_holder, scr.label(), (w, h), scr.dpi / 96, [(k, self.apps_page.name_of(k)) for k in keys], pix,
            scenes, front if front in keys else keys[0],
            lambda sc, ch: self.main.try_scene(gid, sc, ch) if self.saved_as_is() else self.not_yet(),
            lambda: self.main.capture_boxes(gid) if self.saved_as_is() else ({}, self.not_yet(quiet=True)),
            stack=m == "spot", anim=self.anim, speed=speed,
            on_try_anim=lambda st, d: self.main.preview_anim(gid, st, d) if self.saved_as_is() else self.not_yet(),
            hides=m == "hide" or len(keys) < 2, embedded=True)
        self.ed_lay.insertWidget(0, self.editor)
        self.editor.canvas.changed.connect(self.grid_changed)
        self.editor.tabs.idClicked.connect(lambda *_: self.grid_changed())
        self.ed_sig = sig
        self.grid_changed()

    # ---- the screen: a map of every screen, the group's grid is dragged onto the one it should go on ----
    def build_where(self, screens, sid):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(16)
        self.where_map = ScreenMap("place", 96)
        self.where_map.set_screens(screens, sid)
        self.where_map.setFixedWidth(min(520, max(200, self.where_map.sizeHint().width())))
        self.where_map.screenPicked.connect(self.screen_dropped)
        h.addWidget(self.where_map, 0, Qt.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(4)
        v.addLayout(section("Which screen", "Drag the grid onto the screen the group should go on - or click that "
                                             "screen."))
        self.where_lab = QLabel("")
        self.where_lab.setObjectName("sub")
        self.where_lab.setWordWrap(True)
        v.addWidget(self.where_lab)
        v.addStretch(1)
        h.addLayout(v, 1)
        self.show_where(sid)
        return box

    def show_where(self, sid):
        s = next((x for x in self.main.screens if x.id == sid), None)
        self.where_lab.setText(s.label() if s else "")

    def grid_changed(self):
        """The map shows the boxes of the arrangement being edited, on the screen the group is going to."""
        if not self.editor:
            return
        boxes = self.editor.current()
        self.where_map.set_grid({k: (b, colour_for(k)) for k, b in boxes.items()})
        self.where_map.set_marks([])

    def screen_dropped(self, sid):
        if sid == self.apps_page.screen_id:
            return
        if self.editor:  # the editor is rebuilt for the new screen's shape: keep what was drawn
            self.scenes.update(self.editor.result())
            self.anim = (self.editor.anim_style, dict(self.editor.anim_dirs))
        self.apps_page.screen_id = sid
        self.show_where(sid)
        self.ensure_editor()
        self.apps_changed()

    def not_yet(self, quiet=False):
        msg = "Save the group first - then you can try it on the real windows."
        if not quiet:
            self.err.setText(msg)
        return msg

    def show_page(self, name):
        if name in ("arrange", "animation"):
            if self.apps_page.problem():
                self.err.setText(self.apps_page.problem())
                name = "apps"
            else:
                self.ensure_editor()
                self.editor.show_page(1 if name == "animation" else 0)
        self.where_row.setVisible(name == "arrange")
        self.nav.button(self.PAGES.index(name)).setChecked(True)
        self.pages.setCurrentIndex(min(self.PAGES.index(name), 2))

    def check(self):
        why = self.apps_page.problem()
        if why:
            self.show_page("apps")
            self.err.setText(why)
            return
        self.accept()

    def result_scenes(self):
        """(scenes, anim style, anim directions, chosen) - scenes None if Where they go was never opened."""
        if not self.editor:
            return None, self.anim[0], self.anim[1], None
        return self.editor.result(), self.editor.anim_style, dict(self.editor.anim_dirs), self.editor.cur


# ---- the window + everything behind it ----------------------------------------------------------------------
class Main(QWidget):
    def __init__(self):
        super().__init__()
        self.cfg = {**DEFAULTS, **core.load_json(CONFIG, {})}
        self.apps = {a.key: a for a in core.PAIR}
        for d in (self.cfg.get("apps") or {}).values():
            try:
                a = core.PairApp.from_json(d)
                self.apps.setdefault(a.key, a)
            except (KeyError, TypeError):
                pass
        self.migrate()
        self.give_groups_their_animation()
        self.match_sites()
        self.match_pages()
        self.app_pix = {k: self.load_app_pixmap(a) for k, a in self.apps.items()}
        self.setObjectName("root")
        self.setWindowTitle("Skifte")
        self.icon_plain, self.icon_dot = make_icon(False), make_icon(True)
        self.setWindowIcon(self.icon_plain)
        self.resize(940, 860)
        self.my_pid = os.getpid()
        self.screens = core.list_screens()
        self.mains = {k: 0 for k in self.apps}
        self.seen = {k: core.filetime_now() for k in self.apps}
        self.acts = {k: core.Activity(running=False) for k in self.apps}
        self.pending = None
        self.restorer = None
        self.layout_data = None
        self.quitting = False
        self.ticks = 0
        self.overlays = []
        self.tray_state = None
        self.prev_acts = None
        self.queued = None
        self.cards = {}
        self.hk_ids = {}
        self.editing = None
        self.senders = core.notification_senders()  # apps Windows keeps notifications for
        self.notes = {}      # key -> (what, FILETIME, kind): Skifte's own news (asked for attention, title changed)
        self.titles = {}     # key -> (hwnd, title) for the title-changes trigger
        self.last_h = {}     # key -> the window it had, to notice it closing
        self.event_at = {}   # (key, kind) -> time, so one thing doesn't open the island over and over
        self.news_at = 0.0
        self.trying_until = 0.0
        self.cover = SwitchCover()
        self.haptics = Haptics()  # the tap in the mouse when the gesture switches
        if self.cfg.get("mouse_tap", True):
            self.haptics.warm()

        self.hk = HotkeyHost()
        self.hk.pressed.connect(self.on_hotkey)
        self.hk.flashed.connect(self.window_flashed)
        self.pill = Island()
        self.pill.icons = self.app_pix_ok()
        self.pill.set_scale(scale_of(self.cfg.get("island_size", "normal")))
        self.pill.clicked.connect(lambda k: self.show_app(k))
        self.pill.menu_requested.connect(self.pill_menu)
        self.pill.moved.connect(self.pill_moved)

        self.hk_cancel = QTimer(self, singleShot=True, interval=12000, timeout=self.cancel_hotkey_edit)
        self.mouse_state = {}
        self.build_tray()
        self.build_ui()
        self.register_hotkeys()
        self.refresh_mouse_status()
        self.refresh_windows()
        self.poll_activity()

        self.fast = QTimer(self, interval=1000, timeout=self.tick)
        self.fast.start()
        self.slow = QTimer(self, interval=3000, timeout=self.poll_activity)
        self.slow.start()
        self.rtimer = QTimer(self, interval=900, timeout=self.restore_step)
        app = QGuiApplication.instance()
        for sig in (app.screenAdded, app.screenRemoved, app.primaryScreenChanged):
            sig.connect(lambda *_: QTimer.singleShot(1500, self.screens_changed))
        log.info("started; groups: %s", "; ".join(f"{g['name']} ({g['hotkey']}) on {self.target_screen(g).label()}"
                                                  for g in self.groups()) or "none")
        log.info("island watches: %s; attention from the taskbar: %s",
                 ", ".join(f"{self.apps[k].name} ({'+'.join(self.watch(k)['on']) or 'nothing'})" for k in self.island_keys())
                 or "nothing", "yes" if self.hk.shell_on else "NOT available")

    # ---------- groups ----------
    def migrate(self):
        """Before groups there was one Teams/Outlook pair: it becomes the first group, settings and all."""
        if self.cfg.get("groups") is not None:
            for g in self.cfg["groups"]:
                g["apps"] = [k for k in g.get("apps", []) if k in self.apps]
            return
        sizes = {**DEFAULTS["sizes"], **(self.cfg.get("sizes") or {})}
        base = {}
        for k in ("teams", "outlook"):
            frac, _v = core.size_frac(sizes.get(k))
            base[k] = list(FULL if core.is_full(frac) else frac)
        scenes = self.cfg.get("scenes") or {c: dict(base) for c in ("teams", "outlook")}
        front = self.cfg.get("front") if self.cfg.get("front") in ("teams", "outlook") else "teams"
        self.cfg["groups"] = [{"id": "g1", "name": "Teams ⇄ Outlook", "apps": ["teams", "outlook"],
                               "screen": self.cfg.get("screen"), "hotkey": self.cfg.get("hotkey") or "Ctrl+Alt+Space",
                               "scenes": scenes, "front": front}]
        core.save_json(CONFIG, self.cfg)
        log.info("made the Teams/Outlook settings into the first group")

    def groups(self):
        return self.cfg["groups"]

    def match_sites(self):
        """Picked windows used to be found by their page title; now by the site (what you open them on)."""
        if self.cfg.get("site_match_v1"):
            return
        live = {x.hwnd: x for x in core.list_app_windows(all_desktops=True)}
        for k, a in self.apps.items():
            x = live.get(a.hwnd)
            if a.title_has and x:
                a.title_has = core.site_title(x)
                self.cfg.setdefault("apps", {})[k] = a.as_json()
        self.cfg["site_match_v1"] = True
        self.save()

    def match_pages(self):
        """Picked windows of programs that aren't browsers are found by their own name now (ScreenConnect: the
        computer it's connected to), not by the end of their title ('Connected', which every session says)."""
        if self.cfg.get("page_match_v2"):
            return
        for k, a in self.apps.items():
            if k.startswith("win:") and a.title_has and not any(e in core.BROWSER_EXES for e in a.exes):
                a.title_has = a.name
                self.cfg.setdefault("apps", {})[k] = a.as_json()
        self.cfg["page_match_v2"] = True
        self.save()

    def give_groups_their_animation(self):
        """Animation is per group now: a group that followed Settings keeps what Settings had."""
        changed = False
        for g in self.groups():
            if not g.get("anim"):
                g["anim"] = self.cfg.get("anim") or "glide"
                changed = True
        if changed:
            self.save()

    def group(self, gid):
        return next((g for g in self.groups() if g["id"] == gid), None)

    def group_of(self, key):
        return next((g for g in self.groups() if key in g["apps"]), None)

    def gapps(self, g):
        return [self.apps[k] for k in g["apps"] if k in self.apps]

    def save(self):
        core.save_json(CONFIG, self.cfg)

    # ---------- UI ----------
    def build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 20, 26, 20)
        root.setSpacing(14)
        head = QHBoxLayout()
        name = QLabel("Skifte")
        name.setObjectName("appname")
        head.addWidget(name)
        head.addStretch(1)
        segbox = QFrame()
        segbox.setObjectName("segbox")
        sl = QHBoxLayout(segbox)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self.seg = QButtonGroup(self)
        for i, label in enumerate(("Groups", "Startup layout", "Island", "Settings")):
            b = QPushButton(label)
            b.setObjectName("seg")
            b.setCheckable(True)
            if i == 0:
                b.setStyleSheet("border-left: none;")
                b.setChecked(True)
            self.seg.addButton(b, i)
            sl.addWidget(b)
        head.addWidget(segbox, 0, Qt.AlignBottom)
        root.addLayout(head)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.build_groups_page())
        self.pages.addWidget(self.build_layout_page())
        self.island_page = IslandPage(self)
        self.pages.addWidget(self.island_page)
        self.pages.addWidget(self.build_settings_page())
        self.seg.idClicked.connect(self.pages.setCurrentIndex)
        root.addWidget(self.pages, 1)
        self.status = QLabel("")
        self.status.setObjectName("faint")
        root.addWidget(self.status)

    def build_groups_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 10, 0)
        v.setSpacing(12)
        head = QHBoxLayout()
        head.addLayout(section("Groups", "Each group shares one screen and has its own hotkey - pressing it brings up "
                                         "the next app in the group. Click a screen on a group's map to move it."), 1)
        b = QPushButton("Add a group…")
        b.setObjectName("primary")
        b.clicked.connect(self.add_group)
        head.addWidget(b, 0, Qt.AlignBottom)
        v.addLayout(head)
        self.groups_box = QVBoxLayout()
        self.groups_box.setSpacing(12)
        v.addLayout(self.groups_box)
        self.build_cards()
        v.addStretch(1)
        scroll.setWidget(page)
        return scroll

    def build_settings_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 10, 0)
        v.setSpacing(10)
        v.addLayout(section("Switching", "For every group. Hotkeys work anywhere while Skifte runs (it stays in the "
                                         "tray); they're normal Windows hotkeys - nothing watches your keyboard."))
        self.chk_focus = QCheckBox("Keep my typing where it is - the apps switch without taking the keyboard "
                                   "(unless I'm in one of that group's apps)")
        self.chk_focus.setChecked(bool(self.cfg.get("keep_focus", True)))
        self.chk_focus.toggled.connect(lambda on: self.set_cfg("keep_focus", on))
        v.addWidget(self.chk_focus)
        row = QHBoxLayout()
        lab = QLabel("Animation speed")
        lab.setObjectName("sub")
        row.addWidget(lab)
        self.speed_box = QComboBox()
        for code, label, _f in SPEEDS:
            self.speed_box.addItem(label, code)
            if code == self.cfg.get("anim_speed", "normal"):
                self.speed_box.setCurrentIndex(self.speed_box.count() - 1)
        self.speed_box.currentIndexChanged.connect(lambda i: self.set_cfg("anim_speed", self.speed_box.itemData(i)))
        row.addWidget(self.speed_box)
        lab = QLabel("Each group picks its own animation in its \u22ef menu.")
        lab.setObjectName("faint")
        row.addWidget(lab)
        row.addStretch(1)
        v.addLayout(row)

        v.addSpacing(6)
        v.addLayout(section("Mouse gesture", "Point your mouse's gesture button up and down at Skifte: when the "
                                             "pointer is over an app from a group, up and down bring up the previous "
                                             "and next app in it. Each group can opt out in its \u22ef menu."))
        self.mouse_status = QLabel("")
        self.mouse_status.setWordWrap(True)
        v.addWidget(self.mouse_status)
        self.mouse_steps = QLabel(f"In Logi Options+: your mouse \u2192 Gesture button \u2192 the preset you use "
                                  f"\u2192 set Up to the keyboard shortcut {self.cfg['mouse_up']} and Down to "
                                  f"{self.cfg['mouse_down']}. Skifte notices the change by itself.")
        self.mouse_steps.setObjectName("sub")
        self.mouse_steps.setWordWrap(True)
        v.addWidget(self.mouse_steps)
        row = QHBoxLayout()
        self.chk_mouse = QCheckBox("Use the mouse gesture")
        self.chk_mouse.setChecked(bool(self.cfg.get("mouse", True)))
        self.chk_mouse.toggled.connect(self.mouse_toggled)
        row.addWidget(self.chk_mouse)
        self.chk_else = QCheckBox("Elsewhere, up opens Start and down shows the desktop, like before")
        self.chk_else.setChecked(bool(self.cfg.get("mouse_else", True)))
        self.chk_else.toggled.connect(lambda on: self.set_cfg("mouse_else", on))
        row.addWidget(self.chk_else)
        self.chk_tap = QCheckBox("Tap the mouse when it switches")
        self.chk_tap.setToolTip("A short tap in a haptic mouse (MX Master 4), like the one Logi Options+ gives when\n"
                                "the gesture switches desktops")
        self.chk_tap.setChecked(bool(self.cfg.get("mouse_tap", True)))
        self.chk_tap.toggled.connect(self.tap_toggled)
        row.addWidget(self.chk_tap)
        self.tap_row = QHBoxLayout()
        lab = QLabel("Tap strength")
        lab.setObjectName("sub")
        self.tap_row.addWidget(lab)
        self.tap_box, self.tap_group = _seg(["Light", "Medium", "Strong", "Max"], self.tap_row)
        self.tap_group.button(int(self.cfg.get("tap_strength", 4)) - 1).setChecked(True)
        self.tap_group.idClicked.connect(self.tap_strength_picked)
        self.tap_box.setToolTip("How hard the mouse taps - picking one taps it so you can feel it")
        self.tap_box.setEnabled(bool(self.cfg.get("mouse_tap", True)))
        self.tap_row.addStretch(1)
        row.addStretch(1)
        b = QPushButton("Check again")
        b.clicked.connect(lambda *_: self.refresh_mouse_status())
        row.addWidget(b)
        v.addLayout(row)
        v.addLayout(self.tap_row)

        v.addSpacing(6)
        v.addLayout(section("Screens", "Shows each screen's number on the screen itself, and which groups use it."))
        row = QHBoxLayout()
        b = QPushButton("Which screen is which?")
        b.clicked.connect(self.identify_screens)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        scroll.setWidget(page)
        return scroll

    def build_cards(self):
        while self.groups_box.count():
            item = self.groups_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.cards = {}
        if not self.groups():
            lab = QLabel("No groups yet - add one: pick two or more apps, a hotkey and a screen.")
            lab.setObjectName("sub")
            self.groups_box.addWidget(lab)
        for g in self.groups():
            self.groups_box.addWidget(self.build_card(g))
        self.update_arrange_views()

    def build_card(self, g):
        gid = g["id"]
        apps = self.gapps(g)
        tgt = self.target_screen(g)
        card = QFrame()
        card.setObjectName("group")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(10)
        c = SimpleNamespace(frame=card, rows={}, thumbs={})
        top = QHBoxLayout()
        top.setSpacing(8)
        c.name = QLabel(g["name"])
        c.name.setObjectName("appline")
        top.addWidget(c.name)
        top.addStretch(1)
        c.hk_stack = QStackedWidget()
        c.hk_stack.setFixedWidth(180)
        c.hk_btn = QPushButton(g["hotkey"] or "No hotkey")
        c.hk_btn.setObjectName("hotkey")
        c.hk_btn.setToolTip("The group's hotkey - click to change it")
        c.hk_btn.clicked.connect(lambda *_, gid=gid: self.edit_group(gid, "hotkey"))
        c.hk_edit = QKeySequenceEdit()
        try:
            c.hk_edit.setMaximumSequenceLength(1)
        except AttributeError:
            pass
        c.hk_edit.editingFinished.connect(lambda gid=gid: self.hotkey_edited(gid))
        c.hk_stack.addWidget(c.hk_btn)
        c.hk_stack.addWidget(c.hk_edit)
        top.addWidget(c.hk_stack)
        c.hk_status = QLabel("")
        c.hk_status.setFixedWidth(16)
        top.addWidget(c.hk_status)
        c.mouse_lab = QLabel("\U0001f5b1")
        c.mouse_lab.setObjectName("mouse")
        c.mouse_lab.hide()
        top.addWidget(c.mouse_lab)
        sb = QPushButton("Settings")
        sb.setToolTip("Everything about this group in one place: apps, hotkey, where they go, animation")
        sb.clicked.connect(lambda *_, gid=gid: self.edit_group(gid))
        top.addWidget(sb)
        more = QPushButton("⋯")
        more.setObjectName("more")
        more.setFixedWidth(42)
        more.setToolTip("Do it now")
        m = QMenu(more)
        many = len(g["apps"]) > 1
        if many and not g.get("hide"):
            m.addAction("Switch now", lambda *_, gid=gid: self.swap(gid, "click", mode="swap"))
        m.addAction("Hide / show now", lambda *_, gid=gid: self.swap(gid, "click", mode="hide"))
        m.addAction("Put them in their places now", lambda *_, gid=gid: self.put_both(gid))
        m.addSeparator()
        m.addAction("Settings…", lambda *_, gid=gid: self.edit_group(gid))
        m.addAction("Remove group", lambda *_, gid=gid: self.remove_group(gid))
        more.setMenu(m)
        top.addWidget(more)
        v.addLayout(top)
        mode = {"flip": "Flips between them", "spot": "Flips in one spot", "hide": "Hides and shows them all"}
        what = "Hides and shows it" if not many else mode[group_mode(g)]
        summ = QLabel(f"{what} · {dict(STYLES).get(g.get('anim') or 'glide', 'Glide')} · Screen {tgt.number}"
                      + ("" if g.get("mouse", True) else " · no mouse gesture"))
        summ.setObjectName("faint")
        v.addWidget(summ)

        body = QHBoxLayout()
        body.setSpacing(14)
        c.map = ScreenMap("pick", 78)
        c.map.set_screens(self.screens, tgt.id)
        c.map.set_marks([self.app_pix.get(a.key) for a in apps])
        c.map.setFixedWidth(min(270, c.map.sizeHint().width()))
        c.map.setToolTip("The group's screen - click to change it: drag the grid onto another screen")
        c.map.screenPicked.connect(lambda _sid, gid=gid, mp=c.map: (
            mp.set_screens(self.screens, self.target_screen(self.group(gid)).id), self.edit_group(gid, "arrange")))
        body.addWidget(c.map, 0, Qt.AlignTop)
        chips = QVBoxLayout()
        chips.setSpacing(6)
        for a in apps:
            chip = AppChip(a, lambda k, gid=gid: self.show_app(k, "click", gid), self.app_pix.get(a.key))
            c.rows[a.key] = chip
            chips.addWidget(chip)
        chips.addStretch(1)
        body.addLayout(chips, 1)
        trow = QHBoxLayout()
        trow.setSpacing(8)
        width = 0
        w_, h_ = tgt.work[2] - tgt.work[0], tgt.work[3] - tgt.work[1]
        for a in apps:
            col = QVBoxLayout()
            col.setSpacing(1)
            th = ArrangeCanvas([(x.key, x.name) for x in apps], self.app_pix_ok(), interactive=False, thumb_height=56)
            th.set_screen(w_, h_, tgt.dpi / 96)
            th.set_pinned(a.key)
            th.setToolTip(f"Where the apps go when {a.name} is chosen - click to arrange")
            th.clicked.connect(lambda k=a.key, gid=gid: self.edit_group(gid, "arrange", k))
            col.addWidget(th, 0, Qt.AlignHCenter)
            cap = QLabel(a.name)
            cap.setObjectName("faint")
            cap.setAlignment(Qt.AlignCenter)
            col.addWidget(cap)
            trow.addLayout(col)
            c.thumbs[a.key] = th
            width += th.sizeHint().width() + 8
        if width <= 300:
            body.addLayout(trow)
            v.addLayout(body)
        else:  # many apps, or a wide screen: the arrangements get their own line
            v.addLayout(body)
            trow.addStretch(1)
            v.addLayout(trow)
        self.cards[gid] = c
        return card

    def build_layout_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        v.addLayout(section("Startup layouts", "Save which apps are open - on which screen and which virtual desktop - "
                                               "as many layouts as you like (Office, Home, Laptop only...). After a "
                                               "restart, pick one and press Restore. On the map, drag a window to another "
                                               "screen; double-click it to leave it out."))
        row = QHBoxLayout()
        self.layout_chipbox = QFrame()
        self.layout_chipbox.setObjectName("segbox")
        self.layout_chips = QHBoxLayout(self.layout_chipbox)
        self.layout_chips.setContentsMargins(0, 0, 0, 0)
        self.layout_chips.setSpacing(0)
        self.layout_group = QButtonGroup(self.layout_chipbox)
        self.layout_group.idClicked.connect(lambda i: self.reload_layouts(self.layout_list[i]))
        row.addWidget(self.layout_chipbox)
        b = QPushButton("New…")
        b.setToolTip("Save the windows open now as a new layout")
        b.clicked.connect(self.new_layout)
        row.addWidget(b)
        self.btn_lmore = QPushButton("⋯")
        self.btn_lmore.setObjectName("lmore")
        self.btn_lmore.setFixedWidth(42)
        self.btn_lmore.setToolTip("More for this layout")
        lm = QMenu(self.btn_lmore)
        lm.addAction("Update with the windows open now", lambda *_: self.update_layout())
        lm.addAction("Rename…", lambda *_: self.rename_layout())
        lm.addAction("Duplicate…", lambda *_: self.duplicate_layout())
        lm.addSeparator()
        lm.addAction("Delete", lambda *_: self.delete_layout())
        self.btn_lmore.setMenu(lm)
        row.addWidget(self.btn_lmore)
        row.addStretch(1)
        v.addLayout(row)
        self.layout_info = QLabel("")
        self.layout_info.setObjectName("sub")
        v.addWidget(self.layout_info)
        self.layout_list, self.layout_cur = [], ""

        row = QHBoxLayout()
        lab = QLabel("Desktop")
        lab.setObjectName("sub")
        row.addWidget(lab)
        self.desktops, _cur = core.list_desktops()
        self.desk_ids = ["all"] + [d for d, _n in self.desktops]
        _, self.desk_group = _seg(["All desktops"] + [n for _d, n in self.desktops], row)
        self.desk_group.button(0).setChecked(True)
        self.desk_group.idClicked.connect(self.desk_picked)
        self.desk_filter = "all"
        hint = QLabel("Apps pinned to every desktop (like Teams) show on all of them.")
        hint.setObjectName("faint")
        row.addWidget(hint, 1)
        v.addLayout(row)

        self.lmap = ScreenMap("layout", 220)
        self.lmap.entrySelected.connect(self.map_selected)
        self.lmap.entryMoved.connect(self.map_moved)
        self.lmap.entryToggled.connect(self.map_toggled)
        v.addWidget(self.lmap, 1)
        self.entry_pix = {}

        self.tree = QTreeWidget()
        self.tree.setColumnCount(5)
        self.tree.setHeaderLabels(["App", "Window", "Opens", "Screen", "Desktop"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setMaximumHeight(170)
        hd = self.tree.header()
        hd.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hd.setSectionResizeMode(1, QHeaderView.Stretch)
        hd.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hd.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hd.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.tree.itemChanged.connect(self.tree_changed)
        self.tree.itemDoubleClicked.connect(lambda *_: self.edit_pages())
        self.tree.itemSelectionChanged.connect(self.tree_selected)
        v.addWidget(self.tree)

        row = QHBoxLayout()
        self.chk_start = QCheckBox("Start apps that aren't running")
        self.chk_start.setChecked(bool(self.cfg["start_missing"]))
        self.chk_start.toggled.connect(lambda on: self.set_cfg("start_missing", on))
        row.addWidget(self.chk_start)
        self.btn_pages = QPushButton("Pages…")
        self.btn_pages.setToolTip("Which pages this browser window opens with (or double-click its row)")
        self.btn_pages.clicked.connect(lambda *_: self.edit_pages())
        self.btn_pages.setEnabled(False)
        row.addWidget(self.btn_pages)
        row.addStretch(1)
        self.btn_restore = QPushButton("Restore")
        self.btn_restore.setObjectName("primary")
        self.btn_restore.setMinimumWidth(140)
        self.btn_restore.clicked.connect(self.restore_current)
        row.addWidget(self.btn_restore)
        v.addLayout(row)
        self.rpanel = RestorePanel(self.entry_pixmap)
        v.addWidget(self.rpanel)
        self.reload_layouts(self.cfg.get("layout"))
        return page

    def build_tray(self):
        self.tray = QSystemTrayIcon(self.icon_plain, self)
        self.tray_menu = QMenu()
        self.tray.setContextMenu(self.tray_menu)
        self.fill_tray_menu()
        self.tray.activated.connect(lambda r: self.open_window() if r == QSystemTrayIcon.Trigger else None)
        self.tray.setToolTip("Skifte")
        self.tray.show()

    def fill_tray_menu(self):
        m = self.tray_menu
        m.clear()
        for g in self.groups():
            m.addAction(f"{'Hide / show' if self.hides(g) else 'Swap'} {g['name']}\t{g['hotkey']}",
                        lambda *_, gid=g["id"]: self.swap(gid, "click"))
        if self.groups():
            m.addSeparator()
        for k in self.group_keys():
            act = m.addAction(f"Show {self.apps[k].name}", lambda *_, k=k: self.show_app(k))
            if self.app_pix.get(k):
                act.setIcon(QIcon(self.app_pix[k]))
        m.addSeparator()
        self.restore_menu = QMenu("Restore layout", m)
        self.act_restore = m.addMenu(self.restore_menu)
        if hasattr(self, "layout_group"):
            self.fill_restore_menu()
        m.addSeparator()
        m.addAction("Open Skifte", lambda *_: self.open_window())
        m.addAction("Quit Skifte", lambda *_: self.quit())
        if hasattr(self, "tree"):
            self.fill_tree()

    def rebuild(self):
        """After a group was added, changed or removed."""
        for k in self.apps:
            self.mains.setdefault(k, 0)
            self.seen.setdefault(k, core.filetime_now())
            self.acts.setdefault(k, core.Activity(running=False))
            if k not in self.app_pix:
                self.app_pix[k] = self.load_app_pixmap(self.apps[k])
        self.pill.icons = self.app_pix_ok()
        self.build_cards()
        self.register_hotkeys()
        self.refresh_mouse_status()
        self.fill_tray_menu()
        self.refresh_windows()
        self.island_page.rebuild_rows()
        self.poll_activity()

    # ---------- config ----------
    def set_cfg(self, key, value):
        self.cfg[key] = value
        self.save()
        if key == "island_size":
            self.pill.set_scale(scale_of(value))
        if key.startswith(("pill", "island")):
            self.place_pill()

    # ---------- screens ----------
    def target_screen(self, g):
        saved = (g or {}).get("screen")
        if saved:
            for k in ("id", "device"):
                for s in self.screens:
                    if saved.get(k) and getattr(s, k) == saved.get(k):
                        return s
        # first run (or that screen is gone): the biggest landscape screen that isn't the main one
        others = [s for s in self.screens if not s.vertical and not s.primary]
        if others:
            return max(others, key=lambda s: (s.w * s.h) / ((s.dpi / 96) ** 2))
        return next((s for s in self.screens if s.primary), self.screens[0])

    def group_screen_picked(self, gid, sid):
        g = self.group(gid)
        s = next((x for x in self.screens if x.id == sid), None)
        if not g or not s:
            return
        g["screen"] = {"id": s.id, "device": s.device, "rect": list(s.rect)}
        self.save()
        self.update_arrange_views()
        self.notify(f"{g['name']} goes on Screen {s.number} now.")

    def screens_changed(self):
        self.screens = core.list_screens()
        for g in self.groups():
            c = self.cards.get(g["id"])
            if c:
                c.map.set_screens(self.screens, self.target_screen(g).id)
        self.fill_island_box()
        self.update_arrange_views()
        self.fill_tree()
        self.place_pill()

    def cover_area(self, region, fallback):
        """(area, Qt geometry, how many screens) for a cover over these rects. Windows on two screens need it on
        both, or the one on the other screen just vanishes - so it spans every screen they touch, as one area.
        (Screens with different scaling can't share one cover: then it's the one with the most of them.)"""
        def overlap(sc):
            return sum(max(0, min(r[2], sc.rect[2]) - max(r[0], sc.rect[0])) *
                       max(0, min(r[3], sc.rect[3]) - max(r[1], sc.rect[1])) for r in region)

        touched = [sc for sc in self.screens if overlap(sc) > 0] or [fallback]
        main = max(touched, key=overlap)
        if len(touched) == 1 or any(sc.dpi != main.dpi for sc in touched):
            return main, self.qscreen_for(main).availableGeometry(), 1
        work = (min(sc.work[0] for sc in touched), min(sc.work[1] for sc in touched),
                max(sc.work[2] for sc in touched), max(sc.work[3] for sc in touched))
        q = self.qscreen_for(main).availableGeometry()
        for sc in touched:
            q = q.united(self.qscreen_for(sc).availableGeometry())
        return SimpleNamespace(work=work, rect=work, dpi=main.dpi), q, len(touched)

    def qscreen_for(self, s):
        for qs in QGuiApplication.screens():
            g = qs.geometry()
            if (g.x(), g.y()) == (s.rect[0], s.rect[1]):
                return qs
        return QGuiApplication.primaryScreen()

    def identify_screens(self):
        for o in self.overlays:
            o.close()
        self.overlays = []
        for s in self.screens:
            mine = [g["name"] for g in self.groups() if self.target_screen(g).id == s.id]
            g_ = self.qscreen_for(s).geometry()
            lab = QLabel(f"{s.number}\n{s.name}" + ("".join(f"\n← {n}" for n in mine)))
            lab.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
            lab.setAttribute(Qt.WA_ShowWithoutActivating)
            lab.setAlignment(Qt.AlignCenter)
            colour = INK_GREEN if mine else GRAPHITE
            lab.setStyleSheet(f"background: {colour}; color: {PAPER}; font-family: {DISPLAY}; font-size: 30pt; "
                              f"font-weight: 600; border-radius: 18px; padding: 24px 40px;")
            lab.adjustSize()
            lab.move(g_.x() + (g_.width() - lab.width()) // 2, g_.y() + (g_.height() - lab.height()) // 2)
            lab.show()
            self.overlays.append(lab)
        QTimer.singleShot(2200, lambda: [o.close() for o in self.overlays])

    # ---------- windows and switching ----------
    def refresh_windows(self):
        self.screens = core.list_screens() if self.ticks % 8 == 0 else self.screens
        wins = core.list_app_windows((self.my_pid,))
        singles = [k for k, a in self.apps.items() if a.title_has or a.hwnd]
        for k, app in self.apps.items():
            if k not in singles:
                m = core.find_main_window(app, wins, self.mains.get(k, 0))
                self.mains[k] = m.hwnd if m else 0
        # picked windows: one whose followed window still exists keeps it - also while that window is out of the
        # list for a moment (another virtual desktop, a tab being dragged). Matching by title again then used to
        # lock onto some other window with the same title for good, and the real one became "not a group app".
        # Only a member whose window is really gone looks for a new one by its title.
        live = {x.hwnd for x in wins}
        taken, held = set(), set()
        for k in singles:
            h = self.apps[k].hwnd
            if h and core.user32.IsWindow(h) and \
                    os.path.basename(core.window_exe(h)).lower() in self.apps[k].exes:
                self.mains[k] = h if h in live else 0
                taken.add(h)
                held.add(k)
        for k in singles:
            if k in held:
                continue
            app = self.apps[k]
            m = core.find_main_window(app, wins, self.mains.get(k, 0), frozenset(taken))
            self.mains[k] = m.hwnd if m else 0
            if m:
                taken.add(m.hwnd)
                if app.hwnd != m.hwnd:  # follow it
                    app.hwnd = m.hwnd
                    if k in (self.cfg.get("apps") or {}):
                        self.cfg["apps"][k]["hwnd"] = m.hwnd
        self.find_missing_icons(wins)
        self.notice_closed()
        order = {x.hwnd: i for i, x in enumerate(wins) if x.state != "min"}  # top of the stack first
        for g in self.groups():
            tgt = self.target_screen(g)
            best = None
            for k in g["apps"]:
                h = self.mains.get(k)
                if h in order and core.screen_of_window(self.screens, h) is tgt:
                    if best is None or order[h] < order[self.mains[best]]:
                        best = k
            if best:
                g["front"] = best

    def tick(self):
        self.ticks += 1
        fg = core.foreground_window()
        if fg:
            pid = core.window_pid(fg)
            exe = os.path.basename(core._process_info(pid)[0]).lower() if pid != self.my_pid else ""
            for k, app in self.apps.items():
                if exe and exe in app.exes:
                    # you're looking at it: whatever came in is seen (one picked window: only that window)
                    if not self.single(k) or fg in {self.mains.get(k), app.hwnd}:
                        self.seen[k] = core.filetime_now()
                        if self.notes.pop(k, None):
                            self.poll_activity()
                    if fg == self.mains.get(k):
                        for g in self.groups():
                            if k in g["apps"]:
                                g["front"] = k
        self.watch_titles(fg)
        if self.ticks % 4 == 0:
            self.refresh_windows()
        if self.ticks % 600 == 0:
            core._exe_cache.clear()  # process ids get reused
        if self.ticks % 20 == 0 and self.isVisible():
            self.refresh_mouse_status()  # notices a change made in Logi Options+
        if self.pending:
            key, gid, deadline = self.pending
            self.refresh_windows()
            if self.mains.get(key):
                self.pending = None
                self.show_app(key, "click", gid)
            elif time.time() > deadline:
                self.pending = None
                self.notify(f"{self.apps[key].name} didn't open a window in time.")
        self.place_pill()

    def on_hotkey(self, hid):
        if hid in (HK_MOUSE_UP, HK_MOUSE_DOWN):
            self.mouse_gesture(-1 if hid == HK_MOUSE_UP else 1)
            return
        gid = next((k for k, v in self.hk_ids.items() if v == hid), None)
        if gid:
            self.swap(gid, "hotkey")

    def hides(self, g):
        """The group's hotkey hides and shows it (always so for one app) instead of switching between its apps."""
        return len(g["apps"]) == 1 or bool(g.get("hide"))

    def group_hidden(self, g):
        hs = [self.mains[k] for k in g["apps"] if self.mains.get(k)]
        return bool(hs) and all(core.user32.IsIconic(h) for h in hs)

    def swap(self, gid, via="hotkey", style=None, mode=None):
        """The group's next app: with two it flips between them, with more it goes round. A group that hides and
        shows does that instead. mode "swap" / "hide": that, whatever the hotkey does (the card's menu)."""
        if not isinstance(via, str):
            via = "click"
        g = self.group(gid)
        if not g or not g["apps"]:
            return
        if mode == "hide" or len(g["apps"]) == 1 or (mode != "swap" and self.hides(g)):
            return self.toggle_group(g, via, style)
        self.refresh_windows()
        keys = g["apps"]
        fg = core.foreground_window()
        cur = next((k for k in keys if self.mains.get(k) and self.mains[k] == fg), None) or g.get("front")
        nxt = keys[(keys.index(cur) + 1) % len(keys)] if cur in keys else keys[0]
        self.show_app(nxt, via, gid, style)

    def show_app(self, key, via="click", gid=None, style=None, direction=None):
        """Bring one app up on its group's screen; the group's apps move to that choice's arrangement.
        via "hotkey"/"preview": the keyboard stays where you were typing (if that's switched on)."""
        if not isinstance(via, str):
            via = "click"
        g = self.group(gid) if gid else self.group_of(key)
        app = self.apps.get(key)
        if not g or not app:
            return
        if not (self.mains.get(key) and core.user32.IsWindow(self.mains[key])):
            self.refresh_windows()
        h = self.mains.get(key)
        if not h:
            target = app.start_target
            if not target:
                self.notify(f"{app.name} isn't open, and Skifte doesn't know how to start it.")
                return
            try:
                core.start_app(target)
                self.pending = (key, g["id"], time.time() + 30)
                self.notify(f"Starting {app.name}…", quiet=True)
            except OSError as ex:
                self.notify(f"Couldn't start {app.name}: {ex.strerror or ex}")
            return
        if len(g["apps"]) == 1 or (g.get("hide") and self.group_hidden(g)):  # hidden: bring them all back
            return self.toggle_group(g, via, style, direction, force_show=True, front=key)
        if self.cover.busy:  # mid-animation: do this one right after
            self.queued = (key, via, g["id"])
            return
        others = [k for k in g["apps"] if k != key]
        prev = core.foreground_window()
        keep = via in ("hotkey", "preview") and bool(self.cfg.get("keep_focus", True))
        if keep and prev:
            prev_exe = os.path.basename(core._process_info(core.window_pid(prev))[0]).lower()
            if any(prev_exe in self.apps[k].exes for k in g["apps"] if k in self.apps):
                keep = False  # you were in one of the group's apps: the keyboard goes along with the switch

        def move():
            self.apply_scene(g, key, quiet=keep)
            if keep:
                for k in others + [key]:
                    if self.mains.get(k):
                        core.raise_quietly(self.mains[k], under=self.cover.anchor())
                if prev and core.user32.IsWindow(prev) and core.foreground_window() != prev:
                    core.user32.SetForegroundWindow(prev)  # something took it anyway: give it back
            else:
                core.activate(h)

        style = style or g.get("anim") or "glide"
        if ":" in style:  # "slide:up" - a style with its direction (skifte swap, previews)
            style, direction = style.split(":", 1)
        direction = direction or (g.get("anim_dir") or {}).get(style)
        speed = next((f for c, _l, f in SPEEDS if c == self.cfg.get("anim_speed", "normal")), 1.0)
        tgt = self.target_screen(g)
        hws = [self.mains[k] for k in others + [key] if self.mains.get(k)]
        # the cover goes only where the group's windows are now and where they're going
        scene = self.scenes_of(g)[key]
        if g.get("stack"):
            scene = {k: scene.get(key, FULL) for k in g["apps"]}
        region, pad = [], 0  # exactly there: a margin darkened the edge of the windows next to it
        for k in others + [key]:
            hk = self.mains.get(k)
            if not hk:
                continue
            if not core.user32.IsIconic(hk):
                region.append(core.frame_rect(hk))
            box = scene.get(k, FULL)
            r = tgt.work if core.is_full(box) else core.frac_rect(tgt.work, box)
            region.append((r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad))
        in_place = len({tuple(round(x, 3) for x in scene.get(k, FULL)) for k in g["apps"]}) == 1
        if style == "none" or not self.cover.run(style, tgt, self.qscreen_for(tgt).availableGeometry(), hws, move,
                                                 speed, self.switch_done, region=region, in_place=in_place,
                                                 direction=direction):
            move()
            self.switch_done()
        if self.cfg.get("island_on_switch", True) and self.watch(key)["show"]:
            self.pill.flash([{"key": key, "emoji": app.emoji, "title": app.name, "count": self.news_of(key)[0],
                              "sub": "Switched"}], 2.6)
        g["front"] = key
        self.seen[key] = core.filetime_now()
        self.update_views()

    def toggle_group(self, g, via="hotkey", style=None, direction=None, force_show=False, front=None):
        """A group that hides and shows (always so for one app): the hotkey hides its windows (to the taskbar) when
        they're there in front of you, and brings them all back when they aren't - with the group's animation.
        front: the one that comes back on top (else the one that was)."""
        keys = [k for k in g["apps"] if k in self.apps]
        if not keys:
            return
        if any(not (self.mains.get(k) and core.user32.IsWindow(self.mains[k])) for k in keys):
            self.refresh_windows()
        open_keys = [k for k in keys if self.mains.get(k)]
        if not open_keys:
            k = front if front in keys else keys[0]
            app = self.apps[k]
            target = app.start_target
            if not target:
                self.notify(f"{app.name} isn't open, and Skifte doesn't know how to start it." if len(keys) == 1
                            else f"None of {g['name']}'s windows are open.")
                return
            try:
                core.start_app(target)
                self.pending = (k, g["id"], time.time() + 30)
                self.notify(f"Starting {app.name}…", quiet=True)
            except OSError as ex:
                self.notify(f"Couldn't start {app.name}: {ex.strerror or ex}")
            return
        if self.cover.busy:
            return
        front = front if front in open_keys else g.get("front") if g.get("front") in open_keys else open_keys[0]
        order = [k for k in open_keys if k != front] + [front]  # the front one comes back on top
        hws = {k: self.mains[k] for k in order}
        # Arranged: they go to their spots on the group's screen. Not arranged yet: they come back where they were.
        arranged = front in (g.get("scenes") or {})
        tgt = self.target_screen(g)
        scene = self.scenes_of(g)[front]
        if g.get("stack"):
            scene = {k: scene.get(front, FULL) for k in keys}
        spots = {}
        for k, h in hws.items():
            box = scene.get(k, FULL)
            if arranged:
                spots[k] = tgt.work if core.is_full(box) else core.frac_rect(tgt.work, box)
            else:
                x = core.describe_window(h)
                here = core.screen_of_window(self.screens, h) or tgt
                spots[k] = here.work if (x.state == "max" or (x.state == "min" and x.restore_max)) else \
                    (x.normal if x.state == "min" else core.frame_rect(h))

        def in_front(h):  # you can see it: it's the window on top at its own middle
            if core.user32.IsIconic(h):
                return False
            fr = core.frame_rect(h)
            top, _pt = core.app_window_at((self.my_pid,), ((fr[0] + fr[2]) // 2, (fr[1] + fr[3]) // 2))
            return bool(top) and top.hwnd == h

        hide = not force_show and any(in_front(h) for h in hws.values())
        going = [h for h in hws.values() if not core.user32.IsIconic(h)] if hide else list(hws.values())
        style = style or g.get("anim") or "glide"
        if ":" in style:
            style, direction = style.split(":", 1)
        direction = direction or (g.get("anim_dir") or {}).get(style)
        speed = next((f for c, _l, f in SPEEDS if c == self.cfg.get("anim_speed", "normal")), 1.0)
        prev = core.foreground_window()
        keep = via in ("hotkey", "preview") and bool(self.cfg.get("keep_focus", True)) and prev not in hws.values()

        def act():
            if hide:
                for h in going:
                    core.hide_quietly(h)
                return
            for k in order:
                h = hws[k]
                core.unminimize_quietly(h)
                if arranged:
                    core.show_on(h, tgt, self.size_of(scene.get(k, FULL)), quiet=True)
                core.raise_quietly(h, under=self.cover.anchor())
            if not keep:
                core.activate(hws[front])
            elif prev and core.user32.IsWindow(prev) and core.foreground_window() != prev:
                core.user32.SetForegroundWindow(prev)

        region = [core.frame_rect(h) for h in going] if hide else [spots[k] for k in order]
        # the cover goes where it all happens - where the windows are, or where they're going: every screen of it
        on, qgeom, n_screens = self.cover_area(region, tgt)
        animated = style != "none" and self.cover.run_toggle(hide, style, on, qgeom, going, act, speed,
                                                             self.switch_done, region=region, direction=direction)
        if not animated:
            act()
            self.switch_done()
        notes = ([f"{len(going)} windows"] if len(going) > 1 else []) + \
                ([f"{n_screens} screens"] if n_screens > 1 else []) + \
                (["not animated"] if style != "none" and not animated else [])
        log.info("%s: %s%s", g["name"], "hidden" if hide else "shown", f" ({', '.join(notes)})" if notes else "")
        lines = [{"key": k, "emoji": self.apps[k].emoji, "title": self.apps[k].name,
                  "count": self.news_of(k)[0], "sub": "Hidden" if hide else "Shown"}
                 for k in reversed(order) if self.watch(k)["show"]][:3]
        if lines and self.cfg.get("island_on_switch", True):
            self.pill.flash(lines, 2.0)
        g["front"] = front
        if not hide:
            for k in order:
                self.seen[k] = core.filetime_now()
        self.update_views()

    def switch_done(self):
        if self.queued:
            key, via, gid = self.queued
            self.queued = None
            QTimer.singleShot(0, lambda: self.show_app(key, via, gid))

    def anim_picked(self, i):
        code = STYLES[i][0]
        self.set_cfg("anim", code)
        if code != "none":
            self.preview_anim()

    def preview_anim(self, gid=None, style=None, direction=None):
        """Switch to the next open app in a group (that one, or the first with two open) and back.
        style/direction: try those instead of the group's own (the Animation page's Try button)."""
        if not isinstance(gid, str):
            gid = None
        self.refresh_windows()
        one = self.group(gid) if gid else None
        if one and self.hides(one):  # it hides and shows: hide it and bring it back
            if not any(self.mains.get(k) for k in one["apps"]):
                self.notify(f"Open {self.apps[one['apps'][0]].name} to preview the animation." if len(one["apps"]) == 1
                            else f"Open {one['name']}'s windows to preview the animation.")
                return
            speed = next((f for c, _l, f in SPEEDS if c == self.cfg.get("anim_speed", "normal")), 1.0)
            self.toggle_group(one, "preview", style, direction)
            QTimer.singleShot(int(1300 * speed), lambda: self.toggle_group(one, "preview", style, direction))
            return
        pool = [self.group(gid)] if gid else self.groups()
        g = next((g for g in pool if g and sum(1 for k in g["apps"] if self.mains.get(k)) >= 2), None)
        if not g:
            self.notify("Open two apps from the group to preview the animation.")
            return
        open_keys = [k for k in g["apps"] if self.mains.get(k)]
        back = g.get("front") if g.get("front") in open_keys else open_keys[0]
        there = open_keys[(open_keys.index(back) + 1) % len(open_keys)]
        speed = next((f for c, _l, f in SPEEDS if c == self.cfg.get("anim_speed", "normal")), 1.0)
        self.show_app(there, "preview", g["id"], style, direction)
        QTimer.singleShot(int(1300 * speed), lambda: self.show_app(back, "preview", g["id"], style, direction))

    def set_group_anim(self, gid, code):
        g = self.group(gid)
        if not g:
            return
        if code:
            g["anim"] = code
        else:
            g.pop("anim", None)
        self.save()
        label = dict(STYLES).get(code, code or "glide")
        self.notify(f"{g['name']}: animation {label.lower()}.")
        if code and code != "none":
            self.preview_anim(gid)

    def put_both(self, gid):
        g = self.group(gid)
        if not g:
            return
        self.refresh_windows()
        front = g.get("front") if g.get("front") in g["apps"] else g["apps"][0]
        self.apply_scene(g, front)
        if self.mains.get(front):
            core.activate(self.mains[front])
        missing = [self.apps[k].name for k in g["apps"] if not self.mains.get(k)]
        if missing:
            self.notify(" and ".join(missing) + (" isn't" if len(missing) == 1 else " aren't") + " open - press Show to start.")

    def load_app_pixmap(self, app, quiet=False):
        """The app's own logo from its install folder; for an ordinary .exe its icon - from the program file it was
        picked from, its window (on any virtual desktop), or how it's started."""
        path = core.app_logo(app.aumid, 64) if app.aumid and "!" in app.aumid else ""
        pm = QPixmap(path) if path else QPixmap()
        if pm.isNull():
            exes = [app.exe_path, core.window_exe(app.hwnd) if app.hwnd and core.user32.IsWindow(app.hwnd) else ""]
            if not any(e and os.path.exists(e) for e in exes):
                exes.append(next((x.exe for x in core.list_app_windows(all_desktops=True) if x.exe_base in app.exes), ""))
            if app.launch and app.launch.lower().endswith(".exe"):
                exes.append(app.launch)
            exe = next((e for e in exes if e and os.path.basename(e).lower() in app.exes and os.path.exists(e)), "")
            if not exe:  # not running at all: where it's installed
                exe = next((f for f in (core.find_program(e) for e in app.exes) if f), "")
            if exe:
                pm = QFileIconProvider().icon(QFileInfo(exe)).pixmap(64, 64)
                if not app.exe_path and not pm.isNull():
                    self.remember_exe(app, exe)
        if pm.isNull():
            if not quiet:
                log.info("no icon for %s", app.name)
            return None
        return pm

    def remember_exe(self, app, exe):
        """Keep where a picked app's program is, so its icon is there next time even if it isn't running."""
        app.exe_path = exe
        if app.key in (self.cfg.get("apps") or {}):
            self.cfg["apps"][app.key]["exe_path"] = exe
            self.save()

    def find_missing_icons(self, wins):
        """An app whose icon couldn't be found (it wasn't open, or was on another desktop): try again once one of
        its windows is here."""
        found = False
        tried = self.__dict__.setdefault("icon_tried", {})
        for k, app in self.apps.items():
            if self.app_pix.get(k) or not self.mains.get(k) or tried.get(k) == self.mains[k]:
                continue
            tried[k] = self.mains[k]  # once per window it turns up with
            x = next((w_ for w_ in wins if w_.hwnd == self.mains[k]), None)
            if x and x.exe and not app.exe_path:
                self.remember_exe(app, x.exe)
            pm = self.load_app_pixmap(app, quiet=True)
            if pm:
                self.app_pix[k] = pm
                found = True
                log.info("found the icon for %s", app.name)
        if found:
            self.pill.icons = self.app_pix_ok()
            self.build_cards()
            self.fill_tray_menu()
            if hasattr(self, "island_page"):
                self.island_page.rebuild_rows()

    def app_pix_ok(self):
        return {k: p for k, p in self.app_pix.items() if p}

    # ---------- adding and changing groups ----------
    def candidates(self, include=()):
        """Apps to pick from: Teams and Outlook, everything open now, and apps already in a group."""
        out, seen = [], set()

        def add(app, detail):
            if app.key in seen:
                return
            seen.add(app.key)
            if app.key not in self.app_pix:
                self.app_pix[app.key] = self.load_app_pixmap(app)
            out.append((app.key, app, self.app_pix.get(app.key), detail))

        open_now = core.list_app_windows((self.my_pid,))
        for a in core.PAIR:
            win = next((x for x in open_now if x.exe_base in a.exes), None)
            add(a, win.title[:44] if win else "not open")
        for x in open_now:
            a = core.app_for_window(x)
            add(self.apps.get(a.key, a), x.title[:44])
        for g in self.groups():
            for k in g["apps"]:
                if k in self.apps:
                    add(self.apps[k], "not open")
        for k in include:
            if k in self.apps:
                add(self.apps[k], "not open")
        return out

    def add_group(self, *_):
        self.group_settings(None)

    def edit_group(self, gid, page="apps", start=None):
        self.group_settings(gid, page, start)

    def open_arrange(self, gid, start=None, page="arrange"):
        self.group_settings(gid, page, start)

    def group_settings(self, gid, page="apps", start=None):
        """The one window for everything about a group: Apps, Hotkey, Where they go, Animation."""
        g = self.group(gid) if gid else None
        self.cancel_hotkey_edit()
        for hid in list(self.hk.active):  # let the dialog see the keys Skifte normally takes
            self.hk.unregister(hid)
        ok = False
        try:
            cands = self.candidates(tuple(g["apps"]) if g else ())
            by_key = {k: app for k, app, _p, _d in cands}
            dlg = GroupSettings(self, g, cands, core.list_app_windows((self.my_pid,), all_desktops=True), page, start)
            ok = dlg.exec() == QDialog.Accepted
            if ok:
                self.save_group_settings(g, dlg, by_key)
        finally:
            if ok:
                self.rebuild()
            else:
                self.register_hotkeys()

    def save_group_settings(self, g, dlg, by_key):
        keys, name, sid = dlg.apps_page.values()
        defs = dlg.apps_page.defs()
        hotkey, mode = dlg.hotkey(), dlg.mode()
        builtin = {a.key for a in core.PAIR}
        for k in keys:
            self.apps[k] = defs.get(k) or self.apps.get(k) or by_key[k]
            if k not in builtin:
                self.cfg.setdefault("apps", {})[k] = self.apps[k].as_json()
        s = next((x for x in self.screens if x.id == sid), None)
        screen = {"id": s.id, "device": s.device, "rect": list(s.rect)} if s else None
        before = json.dumps(self.scenes_of(g), sort_keys=True) if g else ""
        was_stack = bool((g or {}).get("stack"))
        settings = {"apps": keys, "name": name, "hotkey": hotkey, "screen": screen, "hide": mode == "hide",
                    "stack": mode == "spot", "mouse": dlg.chk_mouse.isChecked()}
        if g:
            g.update(settings)
            if g.get("front") not in keys:
                g["front"] = keys[0]
        else:
            g = dict(settings, id=f"g{int(time.time() * 1000) % 10_000_000}", scenes={}, front=keys[0], anim="glide")
            self.groups().append(g)
        scenes, style, dirs, chosen = dlg.result_scenes()
        g["anim"] = style
        g["anim_dir"] = {k: v for k, v in dirs.items() if v}
        if scenes is not None:
            g["scenes"] = {c: {k: [round(x, 4) for x in b] for k, b in sc.items()} for c, sc in scenes.items()}
        elif g["stack"] and not was_stack:  # one spot, never arranged here: every app takes the front app's box
            sc = self.scenes_of(g)
            box = sc[g["front"]][g["front"]]
            g["scenes"] = {c: {k: list(box) for k in keys} for c in keys}
        self.save()
        moved = json.dumps(self.scenes_of(g), sort_keys=True) != before or g["stack"] != was_stack
        log.info("group %s: %s, %s, %s", "changed" if before else "added", name, hotkey or "no hotkey", mode)
        dup = [x["name"] for x in self.groups() if hotkey and x is not g and x.get("hotkey", "").lower() == hotkey.lower()]
        if dup:
            self.notify(f"{dup[0]} already uses {hotkey} - give one of them another hotkey.")
        else:
            self.notify(f"Saved {name}.")
        if before and moved and not self.hides(g):  # arranged differently: put the windows there now
            self.update_arrange_views()
            front = chosen if chosen in keys else g["front"]
            self.try_scene(g["id"], self.scenes_of(g)[front], front)

    def remove_group(self, gid):
        g = self.group(gid)
        if not g:
            return
        if QMessageBox.question(self, "Remove group", f"Remove the group “{g['name']}”? "
                                                      "The apps themselves stay as they are.") != QMessageBox.Yes:
            return
        self.groups().remove(g)
        self.save()
        log.info("group removed: %s", g["name"])
        self.rebuild()

    # ---------- arranging ----------
    def scenes_of(self, g):
        """{chosen app: {app: box}} - where the group's apps go when each one is chosen."""
        saved = g.get("scenes") or {}
        out = {}
        for c in g["apps"]:
            sc = saved.get(c) or {}
            out[c] = {k: tuple(sc[k]) if isinstance(sc.get(k), (list, tuple)) and len(sc[k]) == 4 else FULL
                      for k in g["apps"]}
        return out

    @staticmethod
    def size_of(box):
        return {"mode": "max"} if core.is_full(box) else {"mode": "box", "frac": [round(x, 4) for x in box]}

    def update_arrange_views(self):
        for g in self.groups():
            c = self.cards.get(g["id"])
            if not c:
                continue
            tgt = self.target_screen(g)
            w, h = tgt.work[2] - tgt.work[0], tgt.work[3] - tgt.work[1]
            scenes = self.scenes_of(g)
            for k, th in c.thumbs.items():
                th.set_screen(w, h, tgt.dpi / 96)
                th.set_boxes(scenes[k])
                th.setFixedSize(th.sizeHint())
            for k, r in c.rows.items():
                r.set_size("When chosen: " + describe(scenes[k][k], (w, h)))

    def apply_scene(self, g, chosen, scene=None, quiet=False):
        """The group's apps to where this choice puts them on its screen; the chosen one goes last.
        quiet: without activating any of them."""
        scene = scene or self.scenes_of(g)[chosen]
        if g.get("stack"):  # one spot: the others sit right under the chosen one
            scene = {k: scene.get(chosen, FULL) for k in g["apps"]}
        tgt = self.target_screen(g)
        for k in [x for x in g["apps"] if x != chosen] + [chosen]:
            h = self.mains.get(k)
            if h and core.user32.IsWindow(h):
                why = core.show_on(h, tgt, self.size_of(scene.get(k, FULL)), quiet=quiet)
                if why:
                    self.notify(f"{self.apps[k].name}: {why}")

    def try_scene(self, gid, scene, chosen):
        g = self.group(gid)
        if not g:
            return
        self.refresh_windows()
        self.apply_scene(g, chosen, scene)
        if self.mains.get(chosen):
            core.activate(self.mains[chosen])
            g["front"] = chosen

    def capture_boxes(self, gid):
        g = self.group(gid)
        self.refresh_windows()
        tgt = self.target_screen(g)
        got, missing = {}, []
        for k in g["apps"]:
            h = self.mains.get(k)
            if not h or core.user32.IsIconic(h) or core.screen_of_window(self.screens, h) is not tgt:
                missing.append(self.apps[k].name)
                continue
            if core.user32.IsZoomed(h):
                got[k] = FULL
            else:
                f = core.rect_frac(tgt.work, core.frame_rect(h))
                got[k] = (max(0.0, f[0]), max(0.0, f[1]), min(1.0, f[2]), min(1.0, f[3]))
        msg = "Copied from the real windows." if got else ""
        if missing:
            msg += (" " if msg else "") + " and ".join(missing) + f" isn't on Screen {tgt.number}."
        return got, msg

    def save_scenes(self, gid, scenes, chosen):
        g = self.group(gid)
        g["scenes"] = {c: {k: [round(x, 4) for x in b] for k, b in sc.items()} for c, sc in scenes.items()}
        self.save()
        self.update_arrange_views()
        self.try_scene(gid, scenes[chosen], chosen)
        self.notify(f"Saved - {g['name']} uses these arrangements now.")

    # ---------- activity ----------
    # What the island watches: every app in a group plus any extra ones, each with show / on (what makes the
    # island open up) / says (words a notification or title must have). Kept in cfg.island_watch.
    def group_keys(self):
        keys = []
        for g in self.groups():
            for k in g["apps"]:
                if k in self.apps and k not in keys:
                    keys.append(k)
        return keys

    def watch_keys(self):
        keys = self.group_keys()
        return keys + [k for k in (self.cfg.get("island_extra") or []) if k in self.apps and k not in keys]

    def watch(self, k):
        d = (self.cfg.get("island_watch") or {}).get(k) or {}
        app = self.apps[k]
        on = d.get("on")
        on = default_triggers(app, self.senders) if on is None else [c for c in on if can_trigger(app, c, self.senders)]
        return {"show": d.get("show", True), "on": on, "says": d.get("says", "")}

    def set_watch(self, k, **changes):
        cur = self.watch(k)
        cur.update(changes)
        self.cfg.setdefault("island_watch", {})[k] = cur
        self.save()
        log.info("island: %s - %s", self.apps[k].name, "not watched" if not cur["show"] else
                 f"opens for {', '.join(cur['on']) or 'nothing'}" + (f", only if it says {cur['says']!r}" if cur["says"] else ""))
        self.poll_activity()

    def group_label(self, k):
        names = [g["name"] for g in self.groups() if k in g["apps"]]
        return " · ".join(names) if names else "not in a group"

    def single(self, k):
        a = self.apps[k]
        return bool(a.title_has or a.hwnd)

    def alive_h(self, k):
        """The app's window - also when it's on another virtual desktop (a picked window is followed by handle)."""
        h = self.mains.get(k)
        if h:
            return h
        a = self.apps.get(k)
        return a.hwnd if a and self.single(k) and a.hwnd and core.user32.IsWindow(a.hwnd) else 0

    def island_keys(self):
        return [k for k in self.watch_keys() if self.watch(k)["show"]]

    def news_of(self, k):
        """(count, anything new) for the island - only what this app's triggers ask for."""
        a, on = self.acts.get(k) or core.Activity(running=False), self.watch(k)["on"]
        count = (a.badge if "badge" in on else 0) or (a.new_toasts if "toast" in on else 0)
        return count, bool(count or (a.glyph and "badge" in on) or a.note)

    def poll_activity(self):
        says = {k: self.watch(k)["says"] for k in self.apps if self.watch(k)["says"]}
        self.acts = core.read_activity(self.seen, list(self.apps.values()), says)
        for k in self.apps:
            self.acts[k].running = bool(self.alive_h(k))
            if self.acts[k].error:
                log.warning("activity read: %s", self.acts[k].error)
            n = self.notes.get(k)
            if n and n[1] > self.seen.get(k, 0):
                self.acts[k].note = n[0]
        if self.prev_acts is not None:  # not on the first read: only news since Skifte started counts
            lines = []
            for k in self.island_keys():
                app, on = self.apps[k], self.watch(k)["on"]
                a, b = self.acts[k], self.prev_acts.get(k)
                if not b:
                    continue
                if "badge" in on and a.badge > b.badge:
                    n = a.badge - b.badge
                    lines.append({"key": k, "emoji": app.emoji, "title": app.name, "count": a.badge,
                                  "sub": "New message" if n == 1 else f"{n} new messages"})
                elif "toast" in on and a.new_toasts > b.new_toasts:
                    lines.append({"key": k, "emoji": app.emoji, "count": a.count,
                                  "title": "New mail" if k == "outlook" else app.name,
                                  "sub": a.last_text or f"{a.new_toasts} new"})
            if lines:
                self.news(lines)
        self.prev_acts = {k: copy.copy(a) for k, a in self.acts.items()}
        self.update_views()

    def news(self, lines):
        """Open the island with these - joining what it's showing if that came in just now."""
        if self.pill.mode == "flash" and time.time() - self.news_at < 2.0:
            keep = [ln for ln in self.pill.lines if ln["key"] not in {x["key"] for x in lines}]
            lines = (lines + keep)[:3]
        self.news_at = time.time()
        self.pill.flash(lines[:3], float(self.cfg.get("island_hold", 5)))
        self.place_pill()

    def window_event(self, k, kind, text):
        """Skifte's own news about an app's window: it asked for attention, its title changed, it closed."""
        now = time.time()
        if now - self.event_at.get((k, kind), 0) < 8:
            return
        self.event_at[(k, kind)] = now
        app = self.apps[k]
        log.info("island: %s - %s (%s)", app.name, text, kind)
        if kind == "closed":
            self.notes.pop(k, None)
        else:
            self.notes[k] = (text, core.filetime_now(), kind)
        self.news([{"key": k, "emoji": app.emoji, "title": app.name, "count": 0, "sub": text}])
        self.poll_activity()

    def key_for_window(self, h):
        """Which watched app a window is: a picked window by its handle, a whole program by its file."""
        keys = self.island_keys()
        for k in keys:
            if h in {self.mains.get(k), self.apps[k].hwnd} and self.single(k):
                return k
        exe = os.path.basename(core.window_exe(h)).lower()
        for k in keys:
            a = self.apps[k]
            if not self.single(k) and exe and exe in a.exes:
                return k
        return None

    def window_flashed(self, h):
        k = self.key_for_window(h)
        log.info("flash: %s -> %s", os.path.basename(core.window_exe(h)) or "?", self.apps[k].name if k else "not watched")
        if not k or "flash" not in self.watch(k)["on"] or core.foreground_window() == h:
            return
        if (self.notes.get(k) or ("", 0, ""))[2] == "flash":
            return  # still flashing from before and you haven't looked yet: once is enough
        self.window_event(k, "flash", "Wants your attention")

    def watch_titles(self, fg):
        """The title-changes trigger: once a second, the watched windows' titles (not while you're in it)."""
        for k in self.island_keys():
            w_ = self.watch(k)
            if "title" not in w_["on"]:
                self.titles.pop(k, None)
                continue
            h = self.alive_h(k)
            t = core.window_title(h) if h else ""
            prev = self.titles.get(k)
            self.titles[k] = (h, t)
            if not (prev and h and prev[0] == h and t and prev[1] != t) or h == fg:
                continue
            if core.says_any(t, w_["says"]):
                self.window_event(k, "title", core.title_change(prev[1], t))

    def notice_closed(self):
        """The closes trigger: the window it had is gone - really gone, not just on another desktop."""
        for k in self.watch_keys():
            cur, prev = self.alive_h(k), self.last_h.get(k, 0)
            if prev and not cur and not core.user32.IsWindow(prev):
                self.last_h[k] = 0
                w_ = self.watch(k)
                if w_["show"] and "closed" in w_["on"]:
                    self.window_event(k, "closed", "Closed")
                continue
            if cur:
                self.last_h[k] = cur

    def act_text(self, k):
        a = self.acts[k]
        if not a.running:
            return "Not open"
        if a.badge:
            return f"{a.badge} unread"
        if a.glyph:
            return "Something new"
        if a.new_toasts:
            t = time.strftime("%H:%M", time.localtime(a.last_time))
            what = f" - {a.last_text}" if a.last_text else ""
            return f"{a.new_toasts} new since you last looked · latest {t}{what}"
        if a.note:
            return a.note
        return "Nothing new" if self.apps[k].aumid else "Open"

    def island_text(self, k):
        a = self.acts[k]
        if not a.running:
            return "Not open"
        if a.badge:
            return f"{a.badge} unread"
        if a.new_toasts:
            return f"{a.new_toasts} new" + (f" · {a.last_text}" if a.last_text else "")
        if a.note:
            return a.note
        return "Something new" if a.glyph else "Nothing new"

    def island_items(self):
        fronts = {g.get("front") for g in self.groups()}
        items = []
        for k in self.island_keys():
            app, a = self.apps[k], self.acts.get(k) or core.Activity(running=False)
            count, new = self.news_of(k)
            items.append({"key": k, "emoji": app.emoji, "count": count, "new": new, "front": k in fronts,
                          "note": bool(a.note), "tip": f"{app.name}: {self.act_text(k)}"})
        return items

    def try_island(self, lines):
        """The Island page's "Try it on the screen": the real island with the examples, even if it's set to hide."""
        hold = float(self.cfg.get("island_hold", 5))
        self.trying_until = time.time() + hold + 0.6
        self.place_pill()
        self.pill.flash(lines, hold)
        QTimer.singleShot(int(hold * 1000) + 700, self.place_pill)

    def extra_candidates(self):
        """Open apps that aren't watched yet (for "Watch another app")."""
        have, out = set(self.watch_keys()), []
        for key, app, pix, detail in self.candidates():
            if key not in have:
                out.append((key, app, pix, detail))
        return out

    def add_extra(self, key, app):
        self.apps.setdefault(key, app)
        if key not in {a.key for a in core.PAIR}:
            self.cfg.setdefault("apps", {})[key] = self.apps[key].as_json()
        extra = self.cfg.setdefault("island_extra", [])
        if key not in extra:
            extra.append(key)
        self.save()
        log.info("island: watching %s too", self.apps[key].name)
        self.rebuild()

    def remove_extra(self, key):
        self.cfg["island_extra"] = [k for k in (self.cfg.get("island_extra") or []) if k != key]
        (self.cfg.get("island_watch") or {}).pop(key, None)
        if not self.group_of(key):
            (self.cfg.get("apps") or {}).pop(key, None)
        self.save()
        log.info("island: stopped watching %s", self.apps[key].name)
        self.rebuild()

    def update_views(self):
        for g in self.groups():
            c = self.cards.get(g["id"])
            if not c:
                continue
            for k, r in c.rows.items():
                a = self.acts.get(k) or core.Activity(running=False)
                r.set_state(self.island_text(k), a.has_new, a.running)
        items = self.island_items()
        status = [{"key": it["key"], "emoji": it["emoji"], "title": self.apps[it["key"]].name, "count": it["count"],
                   "sub": self.island_text(it["key"])} for it in items]
        self.pill.set_items(items, status)
        if hasattr(self, "island_page"):
            self.island_page.refresh_preview()
        anything = any(it["new"] for it in items)
        tip = "Skifte - " + "  ".join(f"{self.apps[it['key']].name} {it['count'] or ('•' if it['new'] else '–')}"
                                       for it in items)
        state = (anything, tip)
        if state != self.tray_state:
            self.tray_state = state
            self.tray.setIcon(self.icon_dot if anything else self.icon_plain)
            self.tray.setToolTip(tip[:127])
        self.place_pill()

    # ---------- island ----------
    def island_screen(self):
        sid = self.cfg.get("island_screen")
        s = next((x for x in self.screens if x.id == sid), None) if sid else None
        return s or next((x for x in self.screens if x.primary), self.screens[0])

    def fill_island_box(self):
        cur = self.island_screen()
        self.island_box.blockSignals(True)
        self.island_box.clear()
        for s in self.screens:
            self.island_box.addItem(s.label(), s.id)
            if s.id == cur.id:
                self.island_box.setCurrentIndex(self.island_box.count() - 1)
        self.island_box.blockSignals(False)

    def island_screen_picked(self, i):
        sid = self.island_box.itemData(i)
        if sid:
            self.cfg["island_pos"] = None
            self.set_cfg("island_screen", sid)

    def place_pill(self):
        show = bool(self.cfg["pill"]) and any(self.alive_h(k) for k in self.island_keys())
        if show and self.cfg["pill_only_new"]:
            show = any(self.news_of(k)[1] for k in self.island_keys()) or self.pill.is_open()
        if time.time() < self.trying_until:
            show = True
        scr = self.island_screen()
        if show and self.fullscreen_on(scr):
            show = False
        if not show:
            if self.pill.isVisible():
                self.pill.hide()
            return
        if self.pill.dragging:
            return
        g = self.qscreen_for(scr).geometry()
        pos = self.cfg.get("island_pos")
        cx = g.x() + int((pos[0] if pos else 0.5) * g.width())
        top = g.y() + (int(pos[1] * g.height()) if pos else 6)
        cx = max(g.x() + 60, min(cx, g.x() + g.width() - 60))
        top = max(g.y(), min(top, g.y() + g.height() - 40))
        self.pill.set_anchor(QPoint(cx, top))
        if not self.pill.isVisible():
            self.pill.show()
            self.pill.raise_()

    def fullscreen_on(self, s):
        """A slideshow or full-screen video on that screen: get out of the way."""
        fg = core.foreground_window()
        if not fg or core.window_pid(fg) == self.my_pid or core.user32.IsZoomed(fg):
            return False
        cls = core._text(fg, core.user32.GetClassNameW, 256)
        if cls in ("Progman", "WorkerW"):
            return False
        r = core.window_rect(fg)
        return r[0] <= s.rect[0] and r[1] <= s.rect[1] and r[2] >= s.rect[2] and r[3] >= s.rect[3]

    def pill_moved(self):
        """Dropped somewhere: remember the screen it's on and where on it (top-centre of the island)."""
        a = self.pill.anchor
        qs = QGuiApplication.screenAt(a) or self.qscreen_for(self.island_screen())
        g = qs.geometry()
        scr = next((s for s in self.screens if (s.rect[0], s.rect[1]) == (g.x(), g.y())), self.island_screen())
        self.cfg["island_screen"] = scr.id
        self.set_cfg("island_pos", [(a.x() - g.x()) / g.width(), (a.y() - g.y()) / g.height()])
        self.fill_island_box()

    def pill_menu(self, at):
        m = QMenu()
        m.addAction("Open Skifte", lambda *_: self.open_window())
        m.addAction("Put the island back", lambda *_: self.set_cfg("island_pos", None))
        m.addAction("Hide the island", lambda *_: (self.set_cfg("pill", False), self.island_page.sync_show()))
        m.exec(at)

    # ---------- hotkeys ----------
    def register_hotkeys(self):
        for hid in list(self.hk.active):
            self.hk.unregister(hid)
        self.hk_ids = {}
        taken = {}
        for i, g in enumerate(self.groups()):
            hid = HK_BASE + i
            self.hk_ids[g["id"]] = hid
            if not g.get("hotkey"):
                self.set_hotkey_status(g["id"], None)
                continue
            key = g["hotkey"].lower()
            if key in taken:
                self.set_hotkey_status(g["id"], f"{taken[key]} uses it already")
                continue
            err = self.hk.register(hid, g["hotkey"])
            if not err:
                taken[key] = g["name"]
            self.set_hotkey_status(g["id"], err)
        self.mouse_err = ""
        if self.cfg.get("mouse", True):
            for hid, text in ((HK_MOUSE_UP, self.cfg["mouse_up"]), (HK_MOUSE_DOWN, self.cfg["mouse_down"])):
                err = self.hk.register(hid, text)
                if err:
                    self.mouse_err = f"{text}: {err}"

    # ---------- mouse gesture ----------
    def refresh_mouse_status(self):
        st = mouse.gesture_status(self.cfg["mouse_up"], self.cfg["mouse_down"])
        self.mouse_state = st
        on = bool(self.cfg.get("mouse", True))
        if st["error"]:
            text, good = f"! {st['error']}", False
        elif st["ok"]:
            text, good = f"\u2713 {st['device']} \u00b7 {st['preset']}: up and down go to Skifte", True
        else:
            text, good = (f"! {st['device']} \u00b7 {st['preset']}: up = {st['up']}, down = {st['down']} - "
                          f"not pointed at Skifte yet"), False
        if getattr(self, "mouse_err", ""):
            text, good = f"! Skifte couldn't take {self.mouse_err}", False
        if not on:
            text += "   (switched off here)"
        if hasattr(self, "mouse_status"):
            self.mouse_status.setText(text)
            self.mouse_status.setObjectName("ok" if good and on else "bad")
            self.mouse_status.style().unpolish(self.mouse_status)
            self.mouse_status.style().polish(self.mouse_status)
            self.mouse_steps.setVisible(not st["ok"] and not st["error"])
        for g in self.groups():
            c = self.cards.get(g["id"])
            if c:
                c.mouse_lab.setVisible(on and st["ok"] and g.get("mouse", True))
                c.mouse_lab.setToolTip("Mouse gesture up and down over these apps swaps them")

    def mouse_toggled(self, on):
        self.set_cfg("mouse", on)
        self.register_hotkeys()
        self.refresh_mouse_status()

    def toggle_group_stack(self, gid, on):
        """One spot: each choice keeps the chosen app's own box, and the others sit right under it."""
        g = self.group(gid)
        if not g:
            return
        g["stack"] = bool(on)
        if on:
            scenes = self.scenes_of(g)
            front = g.get("front") if g.get("front") in g["apps"] else g["apps"][0]
            box = scenes[front][front]
            g["scenes"] = {c: {k: list(box) for k in g["apps"]} for c in g["apps"]}
        self.save()
        self.update_arrange_views()
        self.notify(f"{g['name']}: " + ("the apps stack in one spot and switch in place." if on
                                       else "each app goes where its arrangement says again."))
        if on:
            self.put_both(gid)

    def toggle_group_hide(self, gid, on):
        g = self.group(gid)
        if not g:
            return
        g["hide"] = bool(on)
        self.save()
        self.notify(f"{g['name']}: " + ("the hotkey hides them all and brings them all back." if on
                                       else "the hotkey switches between them again."))

    def toggle_group_mouse(self, gid, on):
        g = self.group(gid)
        if g:
            g["mouse"] = bool(on)
            self.save()
            self.refresh_mouse_status()

    def group_under(self, x):
        """(group, app key) for the window under the pointer, if it's one of a gesture group's apps.
        Exactly that window first - a member that is one window (an Edge page) only counts for its own window;
        a member that is a whole program (Teams) counts for any of its windows."""
        if not x:
            return None, None
        pool = [g for g in self.groups() if g.get("mouse", True)]

        def exact():
            return next(((g, k) for g in pool for k in g["apps"] if self.mains.get(k) == x.hwnd), (None, None))

        hit = exact()
        if not hit[0] and any(x.exe_base in self.apps[k].exes for g in pool for k in g["apps"] if k in self.apps):
            self.refresh_windows()  # the windows may have changed since Skifte last looked
            hit = exact()
        if hit[0]:
            return hit
        for g in pool:
            for k in g["apps"]:
                a = self.apps.get(k)
                if a and not (a.title_has or a.hwnd) and x.exe_base in a.exes and \
                        (not a.win_aumid or core._window_aumid(x.hwnd) == a.win_aumid):
                    return g, k
        return None, None

    def tap_toggled(self, on):
        self.set_cfg("mouse_tap", on)
        self.tap_box.setEnabled(on)
        if on:
            self.tap()

    def tap_strength_picked(self, i):
        self.set_cfg("tap_strength", i + 1)
        self.tap()  # feel it right away

    def tap(self):
        """A tap in the mouse (haptic mice), without holding up the switch."""
        if not self.cfg.get("mouse_tap", True):
            return

        def done(ok):
            if not ok:
                log.info("mouse tap: %s", self.haptics.status)

        self.haptics.tap_soon(int(self.cfg.get("tap_strength", 4)), done=done)

    def mouse_gesture(self, step):
        """Gesture up (-1) / down (+1): over a group's app, the previous / next app in it; elsewhere, as before."""
        x, pt = core.app_window_at((self.my_pid,))
        g, key = self.group_under(x)
        if g:
            self.tap()
        if g and self.hides(g):
            log.info("mouse over %s: hide / show", g["name"])
            return self.toggle_group(g, "hotkey")
        log.info("mouse %s at %s over %s (%s) -> %s", "up" if step < 0 else "down", pt,
                 x.exe_base if x else "nothing", x.cls if x else "", f"{g['name']} / {key}" if g else "not a group app")
        if g and len(g["apps"]) > 1:
            keys = g["apps"]
            self.show_app(keys[(keys.index(key) + step) % len(keys)], "hotkey", g["id"])
            return
        if self.cfg.get("mouse_else", True):
            core.open_start_menu() if step < 0 else core.toggle_desktop()

    def set_hotkey_status(self, gid, err):
        c = self.cards.get(gid)
        if not c:
            return
        c.hk_status.setText("" if err is None else "✕" if err else "✓")
        c.hk_status.setObjectName("bad" if err else "ok")
        c.hk_status.setToolTip("No hotkey - it switches with the mouse gesture, the tray and Swap now"
                               if err is None else err or "Ready - works anywhere while Skifte runs")
        c.hk_status.style().unpolish(c.hk_status)
        c.hk_status.style().polish(c.hk_status)
        if err:
            g = self.group(gid)
            self.notify(f"{g['name'] if g else 'A group'}: {err}", quiet=True)

    def start_hotkey_edit(self, gid):
        self.cancel_hotkey_edit()
        c = self.cards.get(gid)
        if not c or gid not in self.hk_ids:
            return
        self.editing = gid
        self.hk.unregister(self.hk_ids[gid])
        c.hk_stack.setCurrentIndex(1)
        c.hk_edit.clear()
        c.hk_edit.setFocus()
        c.hk_status.setText("…")
        c.hk_status.setToolTip("Press the new combination - Backspace for no hotkey")
        self.hk_cancel.start()

    def hotkey_edited(self, gid):
        c, g = self.cards.get(gid), self.group(gid)
        if self.editing != gid or not c or not g:
            return
        self.hk_cancel.stop()
        text = c.hk_edit.keySequence().toString(QKeySequence.PortableText)
        c.hk_stack.setCurrentIndex(0)
        self.editing = None
        if text in ("Backspace", "Del", "Delete"):  # Backspace: no hotkey
            return self.clear_hotkey(gid)
        if not text:  # nothing pressed: keep what it had
            self.set_hotkey_status(gid, self.hk.register(self.hk_ids[gid], g["hotkey"]) if g.get("hotkey") else None)
            return
        other = next((x["name"] for x in self.groups() if x["id"] != gid and x["hotkey"].lower() == text.lower()), None)
        err = f"{other} uses it already" if other else self.hk.register(self.hk_ids[gid], text)
        if err:
            self.set_hotkey_status(gid, err)
            if g.get("hotkey"):
                self.hk.register(self.hk_ids[gid], g["hotkey"])
            return
        g["hotkey"] = text
        c.hk_btn.setText(text)
        self.save()
        self.set_hotkey_status(gid, "")
        self.fill_tray_menu()

    def clear_hotkey(self, gid):
        g = self.group(gid)
        if not g:
            return
        if gid in self.hk_ids:
            self.hk.unregister(self.hk_ids[gid])
        g["hotkey"] = ""
        self.save()
        log.info("%s: no hotkey", g["name"])
        self.notify(f"{g['name']} has no hotkey now - it switches with the mouse gesture, the tray and Swap now.")
        self.rebuild()

    def cancel_hotkey_edit(self):
        gid = self.editing
        if not gid:
            return
        self.editing = None
        c, g = self.cards.get(gid), self.group(gid)
        if c:
            c.hk_stack.setCurrentIndex(0)
        if g and gid in self.hk_ids:
            self.set_hotkey_status(gid, self.hk.register(self.hk_ids[gid], g["hotkey"]) if g.get("hotkey") else None)

    # ---------- layouts ----------
    def layout_names(self):
        names = []
        if os.path.isdir(LAYOUTS):
            for f in sorted(os.listdir(LAYOUTS)):
                if f.endswith(".json"):
                    names.append(core.load_json(os.path.join(LAYOUTS, f), {}).get("name") or f[:-5])
        return names

    def reload_layouts(self, select=None):
        """The layouts as chips; select (or the one picked last) is the current one."""
        names = self.layout_names()
        cur = select if select in names else self.cfg.get("layout") if self.cfg.get("layout") in names else \
            (names[0] if names else "")
        for b in self.layout_group.buttons():
            self.layout_group.removeButton(b)
            b.deleteLater()
        for i, n in enumerate(names):
            b = QPushButton(n if len(n) <= 22 else n[:21] + "…")
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setToolTip(n)
            if i == 0:
                b.setStyleSheet("border-left: none;")
            self.layout_group.addButton(b, i)
            self.layout_chips.addWidget(b)
            b.setChecked(n == cur)
        self.layout_chipbox.setVisible(bool(names))
        self.layout_list, self.layout_cur = names, cur
        self.layout_picked()
        if hasattr(self, "tray_menu"):
            self.fill_restore_menu()

    def layout_picked(self, *_):
        name = self.layout_cur
        self.layout_data = core.load_json(layout_path(name), None) if name else None
        if self.layout_data and "desktops" not in self.layout_data:
            self.sort_by_desktop(self.layout_data)
        if name and self.cfg.get("layout") != name:
            self.cfg["layout"] = name
            core.save_json(CONFIG, self.cfg)
        self.fill_tree()

    def desk_picked(self, i):
        self.desk_filter = self.desk_ids[i] if i < len(self.desk_ids) else "all"
        self.fill_tree()

    def desk_shows(self, e):
        return self.desk_filter == "all" or e.get("desktop", "") in ("*", self.desk_filter)

    def sort_by_desktop(self, lay):
        """A layout saved before Skifte knew desktops: find each window among the open ones and note its desktop."""
        live = core.list_app_windows((self.my_pid,), all_desktops=True)
        taken, n = set(), 0
        for e in lay.get("windows", []):
            cands = [x for x in live if x.hwnd not in taken and core.entry_matches(e, x)]
            if cands:
                best = max(cands, key=lambda x: core.match_score(e, x))
                taken.add(best.hwnd)
                e["desktop"] = best.desktop
                n += 1
        desks, cur = core.list_desktops()
        lay["desktops"] = [{"id": d, "name": nm} for d, nm in desks]
        lay["current_desktop"] = cur
        core.save_json(layout_path(lay["name"]), lay)
        rest = len(lay.get("windows", [])) - n
        self.rlog(f"Sorted {n} windows of \u201c{lay['name']}\u201d by desktop"
                  + (f"; {rest} aren't open now, so they show under All desktops only." if rest else "."))

    def desk_name(self, d):
        if d == "*":
            return "Every desktop"
        if not d:
            return ""
        names = {x["id"]: x["name"] for x in (self.layout_data or {}).get("desktops", [])}
        names.update(dict(self.desktops))
        return names.get(d, "Another desktop")

    def entry_pixmap(self, e):
        key = e.get("pkg_aumid") or e.get("exe") or e.get("app")
        if key not in self.entry_pix:
            pm = QPixmap()
            if e.get("pkg_aumid"):
                path = core.app_logo(e["pkg_aumid"], 64)
                pm = QPixmap(path) if path else QPixmap()
            if pm.isNull() and e.get("exe"):
                pm = QFileIconProvider().icon(QFileInfo(e["exe"])).pixmap(32, 32)
            self.entry_pix[key] = None if pm.isNull() else pm
        return self.entry_pix[key]

    def entry_colour(self, e):
        base = os.path.basename(e.get("exe", "")).lower()
        known = next((a.key for a in core.PAIR if base in a.exes), None)  # Teams and Outlook keep their own colours
        return colour_for(known or (e.get("exe") or e.get("app", "")).lower())

    def layout_entries(self):
        """The layout's windows where they'd land on today's screens, bottom of the stack first."""
        lay = self.layout_data
        if not lay:
            return []
        out = []
        for i, e in reversed(list(enumerate(lay.get("windows", [])))):
            if not self.desk_shows(e):
                continue
            scr = core.find_screen(self.screens, e.get("screen"))
            st = e.get("state", "normal")
            if st == "max":
                rect = scr.work
            else:
                rect = core.offset_rect(e["normal"] if st == "min" else e["rect"], e.get("screen"), scr)
            out.append({"i": i, "name": e.get("app", "?"), "title": e.get("title", ""), "rect": tuple(rect),
                        "screen_id": scr.id, "include": e.get("include", True), "state": st,
                        "colour": self.entry_colour(e), "pix": self.entry_pixmap(e)})
        return out

    def fill_tree(self):
        lay = self.layout_data
        self.tree.blockSignals(True)
        self.tree.clear()
        has = bool(lay)
        self.btn_restore.setEnabled(has and not self.restorer)
        self.btn_lmore.setEnabled(has)
        self.lmap.set_screens(self.screens)
        self.btn_pages.setEnabled(False)
        if not has:
            self.layout_info.setText("Nothing saved yet - arrange your windows, then press New… to save them.")
            self.lmap.set_entries([])
            self.tree.blockSignals(False)
            return
        wins = lay.get("windows", [])
        nscr = len({(e.get("screen") or {}).get("id") for e in wins})
        ndesk = len({e.get("desktop") for e in wins if e.get("desktop") not in ("", "*", None)})
        saved = lay.get("saved", "").replace("T", " ")[:16]
        self.layout_info.setText(f"Saved {saved} · {len(wins)} windows on {nscr} screen{'s' if nscr != 1 else ''}"
                                 + (f" and {ndesk} desktops" if ndesk > 1 else ""))
        for i, e in enumerate(wins):
            if not self.desk_shows(e):
                continue
            scr = core.find_screen(self.screens, e.get("screen"))
            title = e.get("title", "") + (f"   ({e['note']})" if e.get("note") else "")
            it = QTreeWidgetItem([e.get("app", "?"), title, self.opens_text(e), f"Screen {scr.number}",
                                  self.desk_name(e.get("desktop", ""))])
            it.setData(0, Qt.UserRole, i)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Checked if e.get("include", True) else Qt.Unchecked)
            if e.get("note") or not e.get("include", True):
                for col in range(5):
                    it.setForeground(col, QColor(HATCH))
            self.tree.addTopLevelItem(it)
        self.tree.blockSignals(False)
        self.lmap.set_entries(self.layout_entries())

    def save_layout_data(self):
        core.save_json(layout_path(self.layout_data["name"]), self.layout_data)

    def tree_changed(self, item, col):
        if col != 0 or not self.layout_data:
            return
        i = item.data(0, Qt.UserRole)
        self.layout_data["windows"][i]["include"] = item.checkState(0) == Qt.Checked
        self.save_layout_data()
        self.fill_tree()
        self.select_entry(i)

    def select_entry(self, i):
        self.lmap.select(i)
        self.tree.blockSignals(True)
        for n in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(n)
            it.setSelected(it.data(0, Qt.UserRole) == i)
            if it.data(0, Qt.UserRole) == i:
                self.tree.scrollToItem(it)
        self.tree.blockSignals(False)
        self.btn_pages.setEnabled(self.selected_browser() is not None)

    def map_selected(self, i):
        self.select_entry(i)

    def tree_selected(self):
        items = self.tree.selectedItems()
        if items:
            self.lmap.select(items[0].data(0, Qt.UserRole))
        self.btn_pages.setEnabled(self.selected_browser() is not None)

    @staticmethod
    def opens_text(e):
        if not pages.is_browser_exe(e.get("exe")):
            return ""
        b = e.get("browser") or {}
        urls = b.get("pages") or []
        if not b.get("open") or not urls:
            return "Just the browser"
        return pages.site(urls[0]) + (f" +{len(urls) - 1}" if len(urls) > 1 else "")

    def selected_browser(self):
        items = self.tree.selectedItems() if hasattr(self, "tree") else []
        if not items or not self.layout_data:
            return None
        i = items[0].data(0, Qt.UserRole)
        e = self.layout_data["windows"][i]
        return i if pages.is_browser_exe(e.get("exe")) else None

    def edit_pages(self):
        i = self.selected_browser()
        if i is None:
            return
        e = self.layout_data["windows"][i]
        open_now = []
        for x in core.list_app_windows((self.my_pid,), all_desktops=True):
            if os.path.normcase(x.exe) == os.path.normcase(e.get("exe", "")) and not pages.private_title(x.title):
                r = pages.read_window(x.hwnd)
                if r and not pages.is_blank(r["url"]):
                    open_now.append((x.title, r["url"]))
        dlg = PagesDialog(self, e, open_now)
        if dlg.exec() == QDialog.Accepted:
            e["browser"] = dlg.value(e.get("browser"))
            if not e["browser"].get("profile"):
                e["browser"]["profile"] = pages.profile_in_title(e.get("exe", ""), e.get("title", ""))
            self.save_layout_data()
            self.fill_tree()
            self.select_entry(i)
            n = len(e["browser"]["pages"])
            self.rlog(f"{e.get('app')} opens {n} page{'s' if n != 1 else ''}." if e["browser"]["open"] and n
                      else f"{e.get('app')} just starts the browser.")

    def map_moved(self, i, sid):
        """Dragged onto another screen: same spot and size relative to the screen, on the new one."""
        e = self.layout_data["windows"][i]
        new = next((s for s in self.screens if s.id == sid), None)
        if not new:
            return
        old = core.find_screen(self.screens, e.get("screen"))

        def remap(r):
            a, b = old.work, new.work
            fx = lambda v, a0, a1, b0, b1: round(b0 + (v - a0) / max(1, a1 - a0) * (b1 - b0))
            return [fx(r[0], a[0], a[2], b[0], b[2]), fx(r[1], a[1], a[3], b[1], b[3]),
                    fx(r[2], a[0], a[2], b[0], b[2]), fx(r[3], a[1], a[3], b[1], b[3])]

        e["rect"] = remap(core.offset_rect(e["rect"], e.get("screen"), old))
        e["normal"] = remap(core.offset_rect(e["normal"], e.get("screen"), old))
        e["screen"] = new.as_json()
        self.save_layout_data()
        self.fill_tree()
        self.select_entry(i)
        self.rlog(f"{e.get('app')} goes on Screen {new.number} now.")

    def map_toggled(self, i):
        e = self.layout_data["windows"][i]
        e["include"] = not e.get("include", True)
        self.save_layout_data()
        self.fill_tree()
        self.select_entry(i)
        self.rlog(f"{e.get('app')} is {'back in' if e['include'] else 'left out of'} the layout.")

    def ask_layout_name(self, title, label, text):
        """A free name for a layout, or "" if cancelled."""
        while True:
            name, ok = QInputDialog.getText(self, title, label, text=text)
            name = (name or "").strip()
            if not ok or not name:
                return ""
            taken = {layout_path(n).lower() for n in self.layout_names()}
            if layout_path(name).lower() not in taken:
                return name
            QMessageBox.information(self, title, f"There's already a layout called “{name}”. Pick another name.")
            text = name

    def capture_into(self, name, old=None):
        """The windows open now, saved as layout name. old: that layout before - what was left out stays out."""
        lay = core.capture_layout(name, (self.my_pid,))
        if old:
            off = {(e.get("exe", "").lower(), e.get("aumid", "")) for e in old.get("windows", []) if not e.get("include", True)}
            for e in lay["windows"]:
                if (e.get("exe", "").lower(), e.get("aumid", "")) in off:
                    e["include"] = False
            # A browser window whose pages were set by hand keeps them, if it still shows one of those sites.
            kept = [o["browser"] for o in old.get("windows", []) if (o.get("browser") or {}).get("pages")]
            for e in lay["windows"]:
                now = (e.get("browser") or {}).get("pages") or []
                if not now:
                    continue
                o = next((b for b in kept if pages.site(now[0]) in {pages.site(u) for u in b["pages"]}), None)
                if o and len(o["pages"]) > 1:
                    kept.remove(o)
                    e["browser"] = dict(o, tabs=e["browser"].get("tabs", 1))
        core.save_json(layout_path(name), lay)
        log.info("saved layout %s: %d windows", name, len(lay["windows"]))
        self.reload_layouts(name)
        self.rlog(f"Saved “{name}” - {len(lay['windows'])} windows.")

    def new_layout(self):
        names = self.layout_names()
        n = len(names) + 1
        while f"Layout {n}" in names:
            n += 1
        name = self.ask_layout_name("New layout", "Name it - Office, Home, Laptop only...\n"
                                                  "It saves the windows open now.", "Startup" if not names else f"Layout {n}")
        if name:
            self.capture_into(name)

    def update_layout(self):
        name = self.layout_cur
        if not name:
            return self.new_layout()
        if QMessageBox.question(self, "Update layout", f"Replace what “{name}” has saved with the windows open now?\n"
                                                       "Windows you left out stay left out.") != QMessageBox.Yes:
            return
        self.capture_into(name, core.load_json(layout_path(name), None))

    def rename_layout(self):
        old = self.layout_cur
        if not old:
            return
        name, ok = QInputDialog.getText(self, "Rename layout", "New name:", text=old)
        name = (name or "").strip()
        if not ok or not name or name == old:
            return
        same_file = layout_path(name).lower() == layout_path(old).lower()
        if not same_file and layout_path(name).lower() in {layout_path(n).lower() for n in self.layout_names()}:
            QMessageBox.information(self, "Rename layout", f"There's already a layout called “{name}”.")
            return
        lay = core.load_json(layout_path(old), None)
        if not lay:
            return
        lay["name"] = name
        core.save_json(layout_path(name), lay)
        if not same_file:
            try:
                os.remove(layout_path(old))
            except OSError:
                pass
        self.reload_layouts(name)
        self.rlog(f"“{old}” is called “{name}” now.")

    def duplicate_layout(self):
        old = self.layout_cur
        lay = core.load_json(layout_path(old), None) if old else None
        if not lay:
            return
        name = self.ask_layout_name("Duplicate layout", "Name for the copy:", f"{old} copy")
        if not name:
            return
        lay["name"] = name
        core.save_json(layout_path(name), lay)
        self.reload_layouts(name)
        self.rlog(f"Copied “{old}” to “{name}” - change it on the map, or update it with the windows open now.")

    def delete_layout(self):
        name = self.layout_cur
        if not name or QMessageBox.question(self, "Delete layout", f"Delete the saved layout “{name}”?") != QMessageBox.Yes:
            return
        try:
            os.remove(layout_path(name))
        except OSError:
            pass
        self.cfg.pop("layout", None)
        self.reload_layouts()

    def restore_named(self, name):
        """From the tray: that layout becomes the current one and is restored."""
        self.reload_layouts(name)
        self.restore_current()

    def fill_restore_menu(self):
        rm = self.restore_menu
        rm.clear()
        names = self.layout_names()
        for n in names:
            act = rm.addAction(f"“{n}”", lambda *_, n=n: self.restore_named(n))
            act.setCheckable(True)
            act.setChecked(n == self.layout_cur)
        self.act_restore.setText("Restore layout" if names else "Restore layout (none saved yet)")
        self.act_restore.setEnabled(bool(names) and not self.restorer)

    def restore_current(self):
        if self.restorer or not self.layout_data:
            return
        lay = self.layout_data
        self.restore_name, self.restore_note = lay["name"], ""
        self.restorer = True  # so the lines logged while it is being set up don't land in the idle panel
        self.rlog(f"Restoring “{lay['name']}”…")
        self.restorer = core.Restorer(lay, launch_missing=self.chk_start.isChecked(), log=self.rlog,
                                      skip_pids=(self.my_pid,))
        self.btn_restore.setEnabled(False)
        self.btn_restore.setText("Restoring…")
        self.restorer.start()
        self.show_restore(False)
        self.rtimer.start()

    def show_restore(self, finished):
        r = self.restorer
        self.rpanel.show_run(self.restore_name, r.entries, [r.status(i) for i in range(len(r.entries))], finished,
                             self.restore_note)

    def restore_step(self):
        if not self.restorer:
            self.rtimer.stop()
            return
        if not self.restorer.step():
            self.show_restore(False)
            return
        self.rtimer.stop()
        self.show_restore(True)
        ok, total, failed = self.restorer.summary()
        msg = f"Done - {ok} of {total} windows in place." + (f" {len(failed)} didn't make it (see above)." if failed else "")
        self.rlog(msg)
        log.info("restore: %s", msg)
        self.restorer = None
        self.btn_restore.setText("Restore")
        self.btn_restore.setEnabled(True)
        if not self.isVisible():
            self.notify(msg)

    def rlog(self, text):
        """Every step goes to skifte.log; the panel shows the state of each window instead of the lines."""
        log.info("restore: %s", text)
        if "desktop helper" in text:      # the one line that explains a whole restore: keep it in view
            self.restore_note = text
        elif not self.restorer:           # not restoring: a note from the page (e.g. "Sorted 9 windows by desktop")
            self.rpanel.idle(text)

    # ---------- window / tray ----------
    def notify(self, text, quiet=False):
        log.info(text)
        if self.isVisible():
            self.status.setText(time.strftime("%H:%M  ") + text)
        elif not quiet:
            self.tray.showMessage("Skifte", text, self.icon_plain, 3000)

    def open_window(self):
        self.show()
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        if self.quitting:
            return super().closeEvent(e)
        e.ignore()
        self.hide()
        if not self.cfg.get("told_tray"):
            self.tray.showMessage("Skifte is still running",
                                  "The hotkeys and the island keep working. Quit from the tray icon.", self.icon_plain, 5000)
            self.set_cfg("told_tray", True)

    def quit(self):
        self.quitting = True
        if getattr(self, "server", None):
            self.server.close()  # a Skifte started right now must not hand over to this one
        for hid in list(self.hk.active):
            self.hk.unregister(hid)
        self.hk.stop_shell()
        core.save_json(CONFIG, self.cfg)
        self.pill.close()
        self.tray.hide()
        log.info("quit")
        QApplication.instance().quit()


def setup_logging():
    os.makedirs(DATA, exist_ok=True)
    h = RotatingFileHandler(os.path.join(DATA, "skifte.log"), maxBytes=512_000, backupCount=1, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])


def style_app(app):
    app.setStyle("Fusion")
    pal = QPalette()
    for role, colour in ((QPalette.Window, GROUND), (QPalette.WindowText, GRAPHITE), (QPalette.Base, PAPER),
                         (QPalette.Text, GRAPHITE), (QPalette.Button, PAPER), (QPalette.ButtonText, GRAPHITE),
                         (QPalette.Highlight, GRAPHITE), (QPalette.HighlightedText, PAPER),
                         (QPalette.ToolTipBase, PAPER), (QPalette.ToolTipText, GRAPHITE)):
        pal.setColor(role, QColor(colour))
    app.setPalette(pal)
    app.setStyleSheet(QSS)


MUSEN_EXE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Musen", "musen.exe")


def start_musen():
    """Musen (Tools\\Musen, the mouse app that stands in for Logi Options+) starts with Skifte: a plain, visible
    start (it has a tray icon), no startup entry of its own. Musen quits by itself if it already runs or if
    Logi Options+ is running. Nothing happens until musen.exe is there."""
    if not os.path.exists(MUSEN_EXE):
        return
    try:
        import subprocess
        subprocess.Popen([MUSEN_EXE, "--from-skifte"], cwd=os.path.dirname(MUSEN_EXE), close_fds=True)
        log.info("started Musen")
    except OSError as ex:
        log.warning("couldn't start Musen: %s", ex)


def main(argv):
    setup_logging()
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("LocallyInsaneDB.Skifte")
    except (AttributeError, OSError):
        pass
    app = QApplication(argv)
    if "--write-icon" in argv:  # used once to make Skifte.lnk's icon
        path = argv[argv.index("--write-icon") + 1]
        ok = make_icon().pixmap(256, 256).toImage().save(path, "ICO")
        print("icon", "written" if ok else "FAILED", path)
        return 0 if ok else 1
    app.setQuitOnLastWindowClosed(False)
    name = "skifte-" + os.environ.get("USERNAME", "user")
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(300):  # already running: bring that one up instead
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.listen(name)
    core.ole32.CoInitializeEx(None, 2)
    style_app(app)
    win = Main()
    win.server = server
    if win.cfg.get("start_musen", True):
        start_musen()
    def on_connection():
        c = server.nextPendingConnection()

        def got():
            msg = bytes(c.readAll()).strip()
            if msg == b"quit":
                win.quit()
            elif msg.startswith(b"swap	"):  # skifte swap <group> [animation]: like pressing the group's hotkey
                parts = msg.decode("utf-8", "ignore").split("	")
                g = next((x for x in win.groups() if parts[1].lower() in (x["id"].lower(), x["name"].lower())), None)
                if g:
                    win.swap(g["id"], "hotkey", parts[2] if len(parts) > 2 and parts[2] else None)
            elif msg.startswith(b"mouse\t"):  # Musen (Tools\Musen): the gesture button's up (-1) / down (1)
                try:
                    step = int(msg.split(b"\t", 1)[1])
                except ValueError:
                    step = 0
                if step and win.cfg.get("mouse", True):
                    win.mouse_gesture(-1 if step < 0 else 1)
            else:
                win.open_window()
        c.readyRead.connect(got)
        c.disconnected.connect(c.deleteLater)
    server.newConnection.connect(on_connection)
    if "--tray" not in argv:
        win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
