"""What the mouse's gesture button does, read from Logi Options+ (read-only - Skifte never writes there).

Skifte listens for two hotkeys (Ctrl+Alt+Shift+Page Up / Page Down by default). Point the gesture button's
up and down at them in Logi Options+, and while the pointer is over an app from a group, up and down go to
the previous / next app in that group. gesture_status() reports whether that's set up.
"""
import json
import os
import sqlite3

LOGI_DB = os.path.expandvars(r"%LOCALAPPDATA%\LogiOptionsPlus\settings.db")
GESTURE_CARD = "card_global_presets_one_of_gesture_button"

# Logi stores keystrokes as USB HID usage codes
HID_MODS = {224: "Ctrl", 225: "Shift", 226: "Alt", 227: "Win", 228: "Ctrl", 229: "Shift", 230: "Alt", 231: "Win"}
HID_KEYS = {**{4 + i: chr(65 + i) for i in range(26)}, **{30 + i: str((i + 1) % 10) for i in range(10)},
            40: "Enter", 41: "Esc", 42: "Backspace", 43: "Tab", 44: "Space", 73: "Insert", 74: "Home", 75: "PgUp",
            76: "Delete", 77: "End", 78: "PgDown", 79: "Right", 80: "Left", 81: "Down", 82: "Up",
            **{58 + i: f"F{i + 1}" for i in range(12)}, **{104 + i: f"F{i + 13}" for i in range(12)}}
PRESETS = {"virtual_desktops": "Virtual desktops", "media_control": "Media controls", "window_management":
           "Window management", "application_navigation": "App navigation", "zoom_rotate": "Zoom and rotate",
           "pan": "Pan", "arrange_windows": "Arrange windows", "custom_gesture": "Custom gesture"}
SYSTEM = {"TASK_VIEW": "Task View", "SWITCH_APPS": "switch apps", "MINIMIZE": "minimise", "MAXIMIZE": "maximise",
          "SHOW_RADIAL_MENU": "Actions Ring"}


def keys_of(text):
    """'Ctrl+Alt+Shift+PgUp' -> ({'Ctrl','Alt','Shift'}, 'PgUp')."""
    parts = [p.strip() for p in text.split("+") if p.strip()]
    mods = {p.capitalize() if p.lower() != "pgup" else p for p in parts[:-1]}
    mods = {"Ctrl" if m.lower() in ("ctrl", "control") else "Win" if m.lower() in ("meta", "win") else m.capitalize()
            for m in mods}
    key = parts[-1] if parts else ""
    return mods, {"pgdn": "PgDown", "pagedown": "PgDown", "pageup": "PgUp"}.get(key.lower(), key)


def describe(macro):
    """A Logi action in words: 'Ctrl+Win+Left', 'Task View', 'nothing'."""
    if not macro:
        return "nothing"
    t = macro.get("type")
    if t == "KEYSTROKE":
        k = macro.get("keystroke", {})
        mods = []
        for m in k.get("modifiers", []):
            name = HID_MODS.get(m, "?")
            if name not in mods:
                mods.append(name)
        key = HID_KEYS.get(k.get("code"), k.get("displayCharacter", "")) if k.get("code") is not None else ""
        return "+".join(mods + ([key] if key else [])) or "nothing"
    if t == "SYSTEM":
        a = (macro.get("system") or {}).get("action", "")
        return SYSTEM.get(a, a.replace("_", " ").lower())
    if t == "MEDIA":
        return (macro.get("media") or {}).get("usage", "media").replace("_", " ").lower()
    if t == "DO_NOTHING":
        return "nothing"
    return macro.get("actionName") or t or "something"


def matches(macro, text):
    if not macro or macro.get("type") != "KEYSTROKE":
        return False
    k = macro.get("keystroke", {})
    want_mods, want_key = keys_of(text)
    have_mods = {HID_MODS.get(m) for m in k.get("modifiers", [])}
    return have_mods == want_mods and HID_KEYS.get(k.get("code")) == want_key


MUSEN_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Musen")


def musen_status():
    """The same answer as gesture_status() when Musen (an optional companion mouse app, not part of this repo)
    drives the mouse instead of Logi Options+:
    musen.exe is there and musen.toml sends the gesture's up / down to Skifte (straight through Skifte's pipe,
    so the hotkeys don't matter). None when Musen isn't in use."""
    exe, cfg = os.path.join(MUSEN_DIR, "musen.exe"), os.path.join(MUSEN_DIR, "musen.toml")
    if not (os.path.exists(exe) and os.path.exists(cfg)):
        return None
    st = {"found": True, "device": "MX Master 4", "preset": "Musen", "up": "", "down": "", "up_ok": False,
          "down_ok": False, "ok": False, "error": ""}
    try:
        import tomllib
        with open(cfg, "rb") as f:
            g = tomllib.load(f).get("gesture", {})
    except (OSError, ValueError) as ex:
        st["error"] = f"couldn't read musen.toml ({ex})"
        return st
    for d in ("up", "down"):
        a = g.get(d) or {}
        st[d + "_ok"] = a.get("do") == "skifte"
        st[d] = "Skifte" if st[d + "_ok"] else (a.get("do") or "nothing")
    st["ok"] = st["up_ok"] and st["down_ok"]
    return st


def gesture_status(up_text, down_text):
    """{'found', 'device', 'preset', 'up', 'down', 'up_ok', 'down_ok', 'ok', 'error'} - read-only."""
    musen = musen_status()
    if musen:
        return musen
    st = {"found": False, "device": "", "preset": "", "up": "", "down": "", "up_ok": False, "down_ok": False,
          "ok": False, "error": ""}
    if not os.path.exists(LOGI_DB):
        st["error"] = "Logi Options+ isn't installed for this user"
        return st
    try:
        con = sqlite3.connect(f"file:{LOGI_DB}?mode=ro", uri=True, timeout=1)
        try:
            row = con.execute("select file from data order by _id desc limit 1").fetchone()
        finally:
            con.close()
        data = json.loads(row[0].decode("utf-8", "ignore") if isinstance(row[0], bytes) else row[0])
    except (sqlite3.Error, ValueError, TypeError) as ex:
        st["error"] = f"couldn't read Logi Options+ ({ex})"
        return st
    for pk in data.get("profile_keys", []):
        prof = data.get(pk) or {}
        for a in prof.get("assignments", []):
            if a.get("cardId") != GESTURE_CARD:
                continue
            card = a.get("card", {})
            sel = card.get("selectedNestedCard", "")
            dirs = ((card.get("nestedCards") or {}).get(sel) or {}).get("nestedCards") or {}
            up, down = (dirs.get("up") or {}).get("macro"), (dirs.get("down") or {}).get("macro")
            dev = a.get("slotId", "").rsplit("_", 1)[0]
            st.update(found=True, device=" ".join(w.capitalize() if not w.isdigit() else w
                                                  for w in dev.split("-")[:3]).replace("Mx", "MX"),
                      preset=PRESETS.get(sel, sel.replace("_", " ")), up=describe(up), down=describe(down),
                      up_ok=matches(up, up_text), down_ok=matches(down, down_text))
            st["ok"] = st["up_ok"] and st["down_ok"]
            return st
    st["error"] = "no gesture button found in Logi Options+"
    return st
