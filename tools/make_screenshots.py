"""Makes the README's pictures: the real windows, filled with made-up screens, apps and activity.

    %LOCALAPPDATA%\\Skifte\\venv\\Scripts\\python.exe tools\\make_screenshots.py

Nothing appears on the screen, no hotkeys are registered, and your own settings, windows and notifications are
not read: it runs on a temporary data folder with the Windows calls swapped for samples.
"""
import logging
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "docs", "images")
WINDIR = os.environ.get("WINDIR", r"C:\Windows")
TMP = tempfile.TemporaryDirectory(prefix="skifte-shots-")
os.environ["LOCALAPPDATA"] = TMP.name
sys.path.insert(0, ROOT)

import skifte_core as core  # noqa: E402
import skifte_mouse as mouse  # noqa: E402

SCREENS = [
    core.Screen(r"\\.\DISPLAY1", "sample-1", "Laptop", (0, 0, 1920, 1200), (0, 0, 1920, 1152), 96, True),
    core.Screen(r"\\.\DISPLAY2", "sample-2", "Monitor A", (1920, 0, 4480, 1440), (1920, 0, 4480, 1392), 96, False),
    core.Screen(r"\\.\DISPLAY3", "sample-3", "Monitor B", (4480, -240, 5680, 1680), (4480, -240, 5680, 1632), 96, False),
]
DESKTOPS = [("d1", "Main"), ("d2", "Project")]
NOTEPAD, EXPLORER = os.path.join(WINDIR, "notepad.exe"), os.path.join(WINDIR, "explorer.exe")


def win(hwnd, exe, title, rect, aumid="", cls="Sample", desktop="d1"):
    return core.Win(hwnd, 1, exe, aumid, "", cls, title, "normal", rect, rect, False, desktop)


TEAMS, OUTLOOK = core.PAIR
WINDOWS = [
    win(101, r"C:\Sample\ms-teams.exe", "Chat | Microsoft Teams", (4480, -240, 5680, 1008), TEAMS.aumid, "TeamsWebView"),
    win(102, r"C:\Sample\olk.exe", "Inbox - Outlook", (4480, 1008, 5680, 1632), OUTLOOK.aumid, "Outlook Host"),
    win(103, NOTEPAD, "Notes - Notepad", (1920, 0, 3200, 1392)),
    win(104, EXPLORER, "Documents", (3200, 0, 4480, 1392), desktop="d2"),
]


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def activity(_seen, apps=core.PAIR, says=None):
    out = {a.key: core.Activity() for a in apps}
    out["teams"].badge = 3
    return out


core.list_screens = lambda: list(SCREENS)
core.list_app_windows = lambda *a, **k: list(WINDOWS)
core.screen_of_rect = lambda screens, rect: max(screens, key=lambda s: overlap(s.rect, rect))
core.screen_of_window = lambda screens, h: core.screen_of_rect(screens, next(x.rect for x in WINDOWS if x.hwnd == h))
core.list_desktops = lambda: (list(DESKTOPS), "d1")
core.foreground_window = lambda: 0
core.read_activity = activity
core.notification_senders = lambda: {a.aumid for a in core.PAIR}
core.pages.capture = lambda *a, **k: None
mouse.gesture_status = lambda *a: {"found": True, "device": "MX Master", "preset": "Custom gesture", "up": "", "down": "",
                                   "up_ok": True, "down_ok": True, "ok": True, "error": ""}

import shiboken6  # noqa: E402
import skifte_app as sk  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QSystemTrayIcon  # noqa: E402

sk.HotkeyHost.register = lambda self, hid, text: ""
sk.HotkeyHost.unregister = lambda self, hid: None
sk.Main.place_pill = lambda self: None  # the real island stays off the screen
QSystemTrayIcon.show = lambda self: None


def app_json(key, name, exe):
    return {"key": key, "name": name, "exes": [os.path.basename(exe).lower()], "launch": exe, "exe_path": exe}


def seed():
    os.makedirs(sk.LAYOUTS, exist_ok=True)
    split = {"teams": {"teams": [0, 0, 1, 2 / 3], "outlook": [0, 2 / 3, 1, 1]},
             "outlook": {"teams": [0, 0, 1, 1 / 3], "outlook": [0, 1 / 3, 1, 1]}}
    keys = ["exe:notepad.exe", "exe:explorer.exe"]
    side = {keys[0]: [0, 0, .5, 1], keys[1]: [.5, 0, 1, 1]}
    core.save_json(sk.CONFIG, {
        "mouse_tap": False, "told_tray": True, "site_match_v1": True, "page_match_v2": True,
        "apps": {keys[0]: app_json(keys[0], "Notepad", NOTEPAD), keys[1]: app_json(keys[1], "Explorer", EXPLORER)},
        "groups": [
            {"id": "g1", "name": "Teams ⇄ Outlook", "apps": ["teams", "outlook"], "hotkey": "Ctrl+Alt+Space",
             "screen": {"id": "sample-3"}, "scenes": split, "front": "teams", "anim": "glide"},
            {"id": "g2", "name": "Notes ⇄ Files", "apps": keys, "hotkey": "Ctrl+Alt+N",
             "screen": {"id": "sample-2"}, "scenes": {k: side for k in keys}, "front": keys[0], "anim": "zoom"}]})
    lay = core.capture_layout("Startup")
    names = {101: "Teams", 102: "Outlook", 103: "Notepad", 104: "Explorer"}
    for e, x in zip(lay["windows"], WINDOWS):
        e["app"] = names[x.hwnd]
    core.save_json(sk.layout_path("Startup"), lay)


def shoot(app, widget, name):
    widget.setAttribute(Qt.WA_DontShowOnScreen)
    widget.show()
    for _ in range(5):
        app.processEvents()
    path = os.path.join(OUT, name + ".png")
    if not widget.grab().save(path):
        raise SystemExit(f"couldn't write {path}")
    print(path)


def main():
    os.makedirs(OUT, exist_ok=True)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    seed()
    sk.style_app(app)
    main_win = sk.Main()
    main_win.fast.stop()
    main_win.slow.stop()
    for i, name in enumerate(("groups", "startup-layout", "island")):
        main_win.seg.button(i).setChecked(True)
        main_win.pages.setCurrentIndex(i)
        shoot(app, main_win, name)
    g = main_win.groups()[0]
    dlg = sk.GroupSettings(main_win, g, main_win.candidates(tuple(g["apps"])), list(WINDOWS), "arrange", None)
    shoot(app, dlg, "arrange")
    main_win.hk.stop_shell()
    for top in QApplication.topLevelWidgets():  # in this order: Qt crashes if the app object goes first
        if shiboken6.isValid(top):
            shiboken6.delete(top)
    shiboken6.delete(app)
    logging.shutdown()


if __name__ == "__main__":
    main()
