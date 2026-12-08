"""Pages - which page a browser window shows, so a startup layout can open its pages again.

Reading: UI Automation, read only - the window's address bar (Chromium's omnibox, class OmniboxViewViews) and
its tab strip (TabItem names). Nothing is clicked, typed or switched. Only the ACTIVE tab's address can be read
this way: the browser keeps its session file locked while it runs (a sharing violation), so the
other tabs' addresses are added by hand in the layout's Pages editor.

Opening: the browser's own command line - <browser> --profile-directory=<dir> --new-window <url> <url>... -
through ShellExecute, like double-clicking it.
"""
import json
import os
import re
import threading
from urllib.parse import urlsplit

BROWSERS = {  # exe -> User Data folder under %LOCALAPPDATA%
    "msedge.exe": r"Microsoft\Edge\User Data",
    "chrome.exe": r"Google\Chrome\User Data",
    "brave.exe": r"BraveSoftware\Brave-Browser\User Data",
}
BLANK = ("edge://newtab", "chrome://newtab", "about:blank", "chrome-search://", "edge://new-tab", "about:newtab")


def is_browser_exe(exe):
    return os.path.basename(exe or "").lower() in BROWSERS


def user_data(exe):
    sub = BROWSERS.get(os.path.basename(exe or "").lower())
    return os.path.join(os.environ.get("LOCALAPPDATA", ""), sub) if sub else ""


def profiles(exe):
    """[(folder, name)] - the browser's profiles, e.g. [("Default", "Work")]."""
    ud = user_data(exe)
    try:
        with open(os.path.join(ud, "Local State"), encoding="utf-8") as f:
            cache = json.load(f).get("profile", {}).get("info_cache", {})
    except (OSError, ValueError):
        cache = {}
    out = [(d, (v or {}).get("name") or d) for d, v in cache.items() if os.path.isdir(os.path.join(ud, d))]
    return out or ([("Default", "Default")] if os.path.isdir(os.path.join(ud, "Default")) else [])


def profile_in_title(exe, title):
    """The profile folder a window belongs to, from its title ("... - Work - Microsoft Edge"); "" = can't tell."""
    profs = profiles(exe)
    parts = [p.strip().replace("​", "") for p in (title or "").split(" - ")]
    for d, name in profs:
        if name and name in parts[1:]:
            return d
    return profs[0][0] if len(profs) == 1 else ""


def private_title(title):
    t = (title or "").lower()
    return "inprivate" in t or "incognito" in t


def clean_url(text):
    """What the address bar says, as an address: 'site.com/x' -> 'https://site.com/x'; '' if it isn't one."""
    t = (text or "").strip()
    if not t or " " in t:
        return ""
    if "://" not in t and not t.startswith(("about:", "edge:", "chrome:")):
        if "." not in t.split("/")[0]:
            return ""
        t = "https://" + t
    return t


def site(url):
    """'admin.example.com' - what two addresses must share to count as the same place."""
    try:
        h = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h


def is_blank(url):
    return not url or url.lower().startswith(BLANK)


_local = threading.local()


def _uia():
    """One UI Automation client per thread (COM objects stay on the thread that made them)."""
    if getattr(_local, "uia", None) is None:
        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitialize()
        except OSError:
            pass
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as U
        _local.U = U
        _local.uia = comtypes.client.CreateObject(U.CUIAutomation, interface=U.IUIAutomation)
    return _local.uia, _local.U


def read_window(hwnd):
    """{"url": the active tab's address, "tabs": [tab titles]} of a browser window, or None if it can't be read.
    About 0.03 s a window."""
    try:
        uia, U = _uia()
        el = uia.ElementFromHandle(hwnd)
        om = el.FindFirst(U.TreeScope_Descendants,
                          uia.CreatePropertyCondition(U.UIA_ClassNamePropertyId, "OmniboxViewViews"))
        url = ""
        if om:
            v = om.GetCurrentPattern(U.UIA_ValuePatternId).QueryInterface(U.IUIAutomationValuePattern)
            url = clean_url(v.CurrentValue)
        found = el.FindAll(U.TreeScope_Descendants,
                           uia.CreatePropertyCondition(U.UIA_ControlTypePropertyId, U.UIA_TabItemControlTypeId))
        tabs = []
        for i in range(found.Length):
            name = found.GetElement(i).CurrentName or ""
            tabs.append(re.split(r" - (?:Memory usage|Minnesanvändning)", name)[0].strip())
        return {"url": url, "tabs": tabs}
    except Exception:  # noqa: BLE001 - a window that went away, or UIA not answering: just "can't read"
        return None


def capture(exe, hwnd, title):
    """What a layout keeps for a browser window: {"profile", "pages": [url], "tabs": n} or None."""
    if not is_browser_exe(exe) or private_title(title):
        return None
    r = read_window(hwnd)
    if not r or is_blank(r["url"]):
        return None
    return {"profile": profile_in_title(exe, title), "pages": [r["url"]], "tabs": max(1, len(r["tabs"]))}


def open_args(profile, urls):
    args = [f"--profile-directory={profile}"] if profile else []
    return args + ["--new-window"] + [u for u in urls if u]


def _quote(a):
    return f'"{a}"' if (" " in a or '"' in a) and not a.startswith('"') else a


def open_pages(exe, profile, urls):
    """A new browser window with these pages, started through ShellExecute (like double-clicking it)."""
    os.startfile(exe, "open", " ".join(_quote(a) for a in open_args(profile, urls)), os.path.dirname(exe))
