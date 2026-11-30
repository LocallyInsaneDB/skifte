"""Skifte's Island page: a live preview of the island, how it looks, and what it watches - which apps, and what
makes it open up for each one (an unread count, a notification, a window asking for attention, its title
changing, it closing).

The page only draws and edits settings; the host (Skifte's main window) owns the config and the real island:
  host.cfg, host.set_cfg(key, value), host.apps, host.app_pix, host.senders
  host.watch_keys(), host.watch(k), host.set_watch(k, **changes), host.group_label(k)
  host.island_items(), host.try_island(lines), host.fill_island_box(), host.island_screen_picked(i)
  host.extra_candidates(), host.add_extra(key, app), host.remove_extra(key)
"""
from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPushButton, QScrollArea, QVBoxLayout, QWidget)

from skifte_island import SIZES, Island, scale_of

# what can make the island open up for an app: code, chip label, what it means
TRIGGERS = (
    ("badge", "Unread count", "The unread number on its taskbar icon goes up (Teams keeps one)"),
    ("toast", "Notifications", "It sends a Windows notification (new mail in Outlook, say)"),
    ("flash", "Asks for attention", "Its taskbar button starts flashing"),
    ("title", "Title changes", "Its window title changes - ScreenConnect: Connected → Disconnected"),
    ("closed", "Closes", "Its window closes - a remote session ending, say"),
)
NEEDS_SENDER = ("badge", "toast")  # only apps that send Windows notifications have these
HOLDS = (3, 5, 8, 12)
SHOW = (("always", "Always"), ("new", "When something's new"), ("off", "Off"))


def can_trigger(app, code, senders):
    return code not in NEEDS_SENDER or bool(app.aumid and app.aumid in senders)


def default_triggers(app, senders):
    """Apps that notify: their unread count and notifications. Everything else: asking for attention, closing."""
    return ["badge", "toast"] if can_trigger(app, "toast", senders) else ["flash", "closed"]


def example_line(app, code):
    """What the island says for that kind of news (the preview's examples)."""
    screenconnect = any("screenconnect" in e for e in app.exes)
    sub = {"badge": "2 new messages", "toast": "Notification text shows here",
           "flash": "Wants your attention", "title": "Connected → Disconnected" if screenconnect else "Title changed",
           "closed": "Closed"}[code]
    title = "New mail" if (code == "toast" and app.key == "outlook") else app.name
    return {"key": app.key, "emoji": app.emoji, "title": title, "sub": sub, "count": 2 if code == "badge" else 0}


def _seg(labels, checked, on_pick):
    """A segmented control like the rest of Skifte (QFrame#segbox + QPushButton#seg)."""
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
    if 0 <= checked < len(labels):
        group.button(checked).setChecked(True)
    group.idClicked.connect(on_pick)
    return box, group


def _label(text, name="sub"):
    lab = QLabel(text)
    lab.setObjectName(name)
    return lab


# ---- the preview: the real island, drawn over a bit of "screen" -----------------------------------------------
class PreviewScreen(QWidget):
    """The top of a screen with the island on it - Island(preview=True), the same code that draws the real one."""

    def __init__(self, height=150):
        super().__init__()
        self.setFixedHeight(height)
        self.setMinimumWidth(300)
        self.island = Island(self, preview=True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.island.set_anchor(QPoint(self.width() // 2, 10))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor("#8EA2AB"))
        g.setColorAt(1, QColor("#C9D3D5"))
        p.setPen(QPen(QColor("#566059"), 2))
        p.setBrush(g)
        p.drawRoundedRect(r, 10, 10)
        p.end()


class WatchRow(QFrame):
    """One watched app: shown in the island or not, and what makes it open up."""

    def __init__(self, page, key):
        super().__init__()
        host = page.host
        self.page, self.host, self.key = page, host, key
        app, w = host.apps[key], host.watch(key)
        self.setObjectName("row")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 12, 9)
        v.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.show_box = QCheckBox()
        self.show_box.setChecked(w["show"])
        self.show_box.setToolTip("Show it in the island - untick and the island leaves this app alone")
        self.show_box.toggled.connect(self.show_toggled)
        top.addWidget(self.show_box)
        ic = QLabel()
        pix = host.app_pix.get(key)
        if pix:
            shown = pix.scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            shown.setDevicePixelRatio(2.0)
            ic.setPixmap(shown)
        else:
            ic.setText(app.emoji)
        ic.setFixedWidth(22)
        top.addWidget(ic)
        name = QLabel(app.name)
        name.setObjectName("chipname")
        top.addWidget(name)
        top.addWidget(_label(host.group_label(key), "faint"))
        top.addStretch(1)
        if key in (host.cfg.get("island_extra") or []):
            rm = QPushButton("Stop watching")
            rm.setObjectName("trig")
            rm.clicked.connect(lambda *_: host.remove_extra(key))
            top.addWidget(rm)
        v.addLayout(top)
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        bottom.addSpacing(30)
        self.chips = {}
        for code, label, tip in TRIGGERS:
            if not can_trigger(app, code, host.senders):
                continue
            b = QPushButton(label)
            b.setObjectName("trig")
            b.setCheckable(True)
            b.setChecked(code in w["on"])
            b.setToolTip(tip)
            b.toggled.connect(self.chips_changed)
            self.chips[code] = b
            bottom.addWidget(b)
        bottom.addStretch(1)
        self.says = QLineEdit(w["says"])
        self.says.setPlaceholderText("Only if it says…")
        self.says.setToolTip("Only notifications and titles with one of these words count - separate them with "
                             "commas. Empty = everything counts.")
        self.says.setFixedWidth(190)
        self.says.editingFinished.connect(lambda: host.set_watch(key, says=self.says.text().strip()))
        bottom.addWidget(self.says)
        v.addLayout(bottom)
        self.sync()

    def show_toggled(self, on):
        self.host.set_watch(self.key, show=on)
        self.sync()

    def chips_changed(self, *_):
        self.host.set_watch(self.key, on=[c for c, b in self.chips.items() if b.isChecked()])
        self.sync()

    def sync(self):
        on = self.show_box.isChecked()
        for b in self.chips.values():
            b.setEnabled(on)
        texty = any(self.chips[c].isChecked() for c in ("toast", "title") if c in self.chips)
        self.says.setVisible(on and texty)


class IslandPage(QScrollArea):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        page = QWidget()
        page.setObjectName("page")
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 10, 0)
        v.setSpacing(10)
        v.addLayout(self.section("Island", "A small black island at the top of a screen with the apps you pick below. "
                                           "It opens up for a few seconds when something comes in, and ignores the "
                                           "mouse completely. Screen sharing doesn't see it."))
        # previews: resting, and when something comes in
        prow = QHBoxLayout()
        prow.setSpacing(12)
        self.rest = PreviewScreen()
        self.news = PreviewScreen()
        for scr, cap in ((self.rest, "Resting - the apps it watches"), (self.news, "When something comes in (examples)")):
            col = QVBoxLayout()
            col.setSpacing(4)
            col.addWidget(scr)
            col.addWidget(_label(cap, "faint"))
            prow.addLayout(col, 1)
        v.addLayout(prow)
        row = QHBoxLayout()
        b = QPushButton("Try it on the screen")
        b.setToolTip("Opens the real island with these examples, where it sits")
        b.clicked.connect(lambda *_: host.try_island(self.example_lines()))
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

        # how it looks
        v.addSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(_label("Show it"))
        cur = "off" if not host.cfg.get("pill", True) else "new" if host.cfg.get("pill_only_new") else "always"
        box, self.show_group = _seg([l for _c, l in SHOW], [c for c, _l in SHOW].index(cur), self.show_picked)
        row.addWidget(box)
        row.addStretch(1)
        row.addWidget(_label("On"))
        self.island_box = QComboBox()
        self.island_box.setMinimumWidth(240)
        host.island_box = self.island_box
        host.fill_island_box()
        self.island_box.currentIndexChanged.connect(host.island_screen_picked)
        row.addWidget(self.island_box)
        b = QPushButton("Put it back")
        b.setToolTip("Back to the top middle of that screen (after you've moved it)")
        b.clicked.connect(lambda *_: host.set_cfg("island_pos", None))
        row.addWidget(b)
        v.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(_label("Size"))
        size = host.cfg.get("island_size", "normal")
        box, _g = _seg([l for _c, l, _f in SIZES], [c for c, _l, _f in SIZES].index(size) if size in [c for c, _l, _f in SIZES] else 1,
                       lambda i: self.set_and_preview("island_size", SIZES[i][0]))
        row.addWidget(box)
        row.addSpacing(18)
        row.addWidget(_label("Stays open"))
        hold = int(host.cfg.get("island_hold", 5))
        box, _g = _seg([f"{n} s" for n in HOLDS], HOLDS.index(hold) if hold in HOLDS else 1,
                       lambda i: host.set_cfg("island_hold", HOLDS[i]))
        box.setToolTip("How long it stays open when something comes in")
        row.addWidget(box)
        row.addStretch(1)
        v.addLayout(row)
        self.chk_switch = QCheckBox("Also open it for a moment when I switch, hide or show a group")
        self.chk_switch.setChecked(bool(host.cfg.get("island_on_switch", True)))
        self.chk_switch.toggled.connect(lambda on: host.set_cfg("island_on_switch", on))
        v.addWidget(self.chk_switch)

        # what it watches
        v.addSpacing(8)
        head = QHBoxLayout()
        head.addLayout(self.section("What it watches", "Untick an app and the island leaves it alone. For the rest, "
                                                       "pick what makes it open up. Apps that don't send Windows "
                                                       "notifications (ScreenConnect, a browser page) can still ask for "
                                                       "attention, change their title or close."), 1)
        self.more = QPushButton("Watch another app…")
        self.more.setToolTip("An open app that isn't in a group - a softphone, say")
        self.more_menu = QMenu(self.more)
        self.more_menu.aboutToShow.connect(self.fill_more)
        self.more.setMenu(self.more_menu)
        head.addWidget(self.more, 0, Qt.AlignBottom)
        v.addLayout(head)
        self.rows_box = QVBoxLayout()
        self.rows_box.setSpacing(8)
        v.addLayout(self.rows_box)
        v.addStretch(1)
        self.setWidget(page)
        self.rows = {}
        self.rebuild_rows()

    @staticmethod
    def section(title, sub):
        box = QVBoxLayout()
        box.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("cardtitle")
        box.addWidget(t)
        s = QLabel(sub)
        s.setObjectName("sub")
        s.setWordWrap(True)
        box.addWidget(s)
        return box

    # ---- settings ----
    def show_picked(self, i):
        code = SHOW[i][0]
        self.host.cfg["pill_only_new"] = code == "new"
        self.host.set_cfg("pill", code != "off")

    def sync_show(self):
        """The island was switched off somewhere else (its own menu)."""
        cfg = self.host.cfg
        cur = "off" if not cfg.get("pill", True) else "new" if cfg.get("pill_only_new") else "always"
        self.show_group.button([c for c, _l in SHOW].index(cur)).setChecked(True)

    def set_and_preview(self, key, value):
        self.host.set_cfg(key, value)
        self.refresh_preview()

    # ---- the apps ----
    def rebuild_rows(self):
        while self.rows_box.count():
            item = self.rows_box.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.rows = {}
        keys = self.host.watch_keys()
        if not keys:
            self.rows_box.addWidget(_label("Nothing to watch yet - add a group, or watch an app with the button above."))
        for k in keys:
            self.rows[k] = WatchRow(self, k)
            self.rows_box.addWidget(self.rows[k])
        self.refresh_preview()

    def fill_more(self):
        m = self.more_menu
        m.clear()
        cands = self.host.extra_candidates()
        if not cands:
            a = m.addAction("Every open app is watched already")
            a.setEnabled(False)
        for key, app, pix, detail in cands:
            a = m.addAction(f"{app.name}   —  {detail}" if detail and detail != app.name else app.name,
                            lambda *_, key=key, app=app: self.host.add_extra(key, app))
            if pix:
                a.setIcon(QIcon(pix))

    # ---- the preview ----
    def example_lines(self):
        """One example per watched app (up to three), each showing a different kind of news where it can."""
        lines, used = [], set()
        for k in self.host.watch_keys():
            w = self.host.watch(k)
            if not w["show"] or not w["on"]:
                continue
            app = self.host.apps[k]
            code = next((c for c in w["on"] if c not in used), w["on"][0])
            used.add(code)
            lines.append(example_line(app, code))
            if len(lines) == 3:
                break
        return lines or [{"key": "", "emoji": "✨", "title": "Nothing watched", "sub": "Tick an app below", "count": 0}]

    def refresh_preview(self):
        s = scale_of(self.host.cfg.get("island_size", "normal"))
        icons = {k: p for k, p in self.host.app_pix.items() if p}
        items = self.host.island_items()
        for scr in (self.rest, self.news):
            scr.island.icons = icons
            scr.island.set_scale(s)
            scr.island.set_items(items, [])
        self.news.island.hold_open(self.example_lines())
        self.rest.setFixedHeight(int(max(60, 32 * s + 30)))
        self.news.setFixedHeight(int(14 * s + 46 * s * len(self.news.island.lines) + 30))
        self.rest.setFixedHeight(self.news.height())
