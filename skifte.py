"""skifte - command line side of Skifte. Plain `skifte` opens the window (see skifte.cmd).

  skifte screens            the screens Windows knows, with the names Skifte uses
  skifte windows            the windows a layout save would capture
  skifte activity           Teams/Outlook activity as the pill sees it
  skifte layouts            saved layouts
  skifte save NAME          save the current windows as layout NAME
  skifte plan NAME          what a restore of NAME would do - starts and moves nothing
  skifte restore NAME       restore NAME (starts missing apps, moves windows)
  skifte show | quit        bring up / close the running Skifte
  skifte swap GROUP [ANIM]  switch a group like its hotkey does (optionally with another animation, to try it)
  skifte check              which of Windows' own services Skifte can use on this PC
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import skifte_core as core  # noqa: E402

DATA = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Skifte")
LAYOUTS = os.path.join(DATA, "layouts")


def layout_path(name):
    safe = "".join(c for c in name if c.isalnum() or c in " -_").strip() or "Startup"
    return os.path.join(LAYOUTS, safe + ".json")


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    core.dpi_aware()
    cmd = argv[0] if argv else "help"
    if cmd == "screens":
        for s in core.list_screens():
            print(f"{s.label():70} {s.device:12} dpi {s.dpi:3}  rect {s.rect}")
    elif cmd == "windows":
        screens = core.list_screens()
        for x in core.list_app_windows():
            scr = core.screen_of_window(screens, x.hwnd)
            print(f"{x.app[:22]:22} {x.state:6} {('Screen %d' % scr.number) if scr else '?':9} "
                  f"{x.title[:48]:48} → {x.launch or '(can’t start)'}")
    elif cmd == "activity":
        seen = {a.key: core.filetime_now() - int(float(argv[1] if len(argv) > 1 else 8) * 3600 * 10_000_000)
                for a in core.PAIR}
        acts = core.read_activity(seen)
        wins = core.list_app_windows()
        for a in core.PAIR:
            act, main_win = acts[a.key], core.find_main_window(a, wins)
            print(f"{a.emoji} {a.name:8} badge={act.badge} glyph={act.glyph} toasts(last {argv[1] if len(argv) > 1 else 8}h)="
                  f"{act.new_toasts} latest={time.strftime('%H:%M', time.localtime(act.last_time)) if act.last_time else '-'}"
                  f" window={'%s %s' % (main_win.state, main_win.title[:40]) if main_win else 'none'} {act.error}")
    elif cmd == "layouts":
        for f in sorted(os.listdir(LAYOUTS)) if os.path.isdir(LAYOUTS) else []:
            lay = core.load_json(os.path.join(LAYOUTS, f), {})
            print(f"{lay.get('name', f):20} saved {lay.get('saved', '?')}  {len(lay.get('windows', []))} windows")
    elif cmd == "save" and len(argv) > 1:
        lay = core.capture_layout(argv[1])
        path = argv[2] if len(argv) > 2 else layout_path(argv[1])
        core.save_json(path, lay)
        print(f"Saved {len(lay['windows'])} windows to {path}")
        for e in lay["windows"]:
            print(f"  [{'x' if e['include'] else ' '}] {e['app'][:22]:22} {e['state']:6} {e['title'][:50]} {e['note']}")
    elif cmd in ("plan", "restore") and len(argv) > 1:
        path = argv[1] if argv[1].endswith(".json") else layout_path(argv[1])
        lay = core.load_json(path, None)
        if not lay:
            print(f"No layout at {path}")
            return 1
        r = core.Restorer(lay, log=print, dry=(cmd == "plan"))
        r.start()
        while not r.step():
            time.sleep(1)
        ok, total, failed = r.summary()
        print(f"{'Would place' if cmd == 'plan' else 'Placed'} {ok} of {total} windows")
        for i, why in failed.items():
            print(f"  {r.entries[i]['app']} - {r.entries[i]['title'][:40]}: {why}")
    elif cmd == "check":
        def pages_ok():
            core.pages._uia()

        def notifications_ok():
            err = next((a.error for a in core.read_activity({}).values() if a.error), "")
            if err:
                raise OSError(err)

        def desktops_ok():
            if not core.desktops_movable():
                raise OSError(core.desktops_why_not())

        print(f"Python {sys.version.split()[0]}, Windows build {sys.getwindowsversion().build}, "
              f"{len(core.list_screens())} screen(s)")
        for what, test in (("Notifications and unread counts", notifications_ok),
                           ("Moving windows between desktops", desktops_ok), ("Reading browser pages", pages_ok)):
            try:
                test()
                print(f"  ok    {what}")
            except Exception as ex:  # noqa: BLE001 - the point is to say what went wrong
                print(f"  no    {what}: {type(ex).__name__}: {ex}")
    elif cmd in ("quit", "show", "swap"):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtNetwork import QLocalSocket
        _app = QCoreApplication([])
        sock = QLocalSocket()
        sock.connectToServer("skifte-" + os.environ.get("USERNAME", "user"))
        if not sock.waitForConnected(800):
            print("Skifte isn't running")
            return 1
        sock.write(("	".join([cmd] + argv[1:3]) if cmd == "swap" else cmd).encode())
        sock.flush()
        sock.waitForBytesWritten(800)
        sock.disconnectFromServer()
        if cmd == "quit":  # wait until it has really let go, so a restart right after can't race it
            for _ in range(50):
                probe = QLocalSocket()
                probe.connectToServer("skifte-" + os.environ.get("USERNAME", "user"))
                if not probe.waitForConnected(100):
                    break
                probe.abort()
                time.sleep(0.1)
        print(f"Asked Skifte to {cmd}")
    else:
        print(__doc__)
        return 0 if cmd in ("help", "-h", "--help") else 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
