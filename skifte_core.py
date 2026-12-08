"""skifte_core - the Windows side of Skifte: screens, app windows, starting apps, Teams/Outlook activity.

Pure ctypes + sqlite3 (no extra packages), shared by the window (skifte_app.py) and the CLI (skifte.py).

Built to be plain about what it does, so it behaves well next to endpoint security software:
  * no hooks, no synthesised input, no PowerShell, no network, nothing hidden or detached;
  * other processes are only asked for their image path and app id with PROCESS_QUERY_LIMITED_INFORMATION
    (what Task Manager uses) - never their memory or command line;
  * apps are started with ShellExecute (os.startfile), the call Explorer makes on a double-click;
  * activity is read from the Windows notification database, opened read-only. Teams keeps its taskbar
    badge (unread count) there, and Outlook's new-mail toasts land there too.
"""
import ctypes
import difflib
import html
import json
import os
import re
import sqlite3
import struct
import time
import uuid
import winreg
import xml.etree.ElementTree as ET
from ctypes import wintypes as w
from dataclasses import dataclass, field

import skifte_pages as pages

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")
ole32 = ctypes.WinDLL("ole32")
dwmapi = ctypes.WinDLL("dwmapi")
shcore = ctypes.WinDLL("shcore")
version = ctypes.WinDLL("version")

HWND = ctypes.c_void_p
HMONITOR = ctypes.c_void_p
HANDLE = ctypes.c_void_p

# ---- Win32 constants --------------------------------------------------------------------------------
GWL_EXSTYLE = -20
GW_OWNER = 4
WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, WS_EX_NOACTIVATE = 0x80, 0x40000, 0x08000000
SW_SHOWNORMAL, SW_SHOWMINIMIZED, SW_MAXIMIZE, SW_SHOWNOACTIVATE = 1, 2, 3, 4
SW_MINIMIZE, SW_SHOWMINNOACTIVE, SW_RESTORE = 6, 7, 9
SWP_NOZORDER, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x4, 0x10, 0x200
MONITOR_DEFAULTTONEAREST = 2
DWMWA_EXTENDED_FRAME_BOUNDS, DWMWA_CLOAKED = 9, 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
WPF_RESTORETOMAXIMIZED = 2
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
WM_HOTKEY = 0x0312
WDA_EXCLUDEFROMCAPTURE = 0x11


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    def tup(self):
        return (self.left, self.top, self.right, self.bottom)


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", w.DWORD),
                ("szDevice", ctypes.c_wchar * 32)]


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", ctypes.c_uint), ("flags", ctypes.c_uint), ("showCmd", ctypes.c_uint),
                ("ptMinPosition", w.POINT), ("ptMaxPosition", w.POINT), ("rcNormalPosition", RECT)]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16), ("Data3", ctypes.c_uint16),
                ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, s):
        h = s.strip("{}").replace("-", "")
        return cls(int(h[0:8], 16), int(h[8:12], 16), int(h[12:16], 16),
                   (ctypes.c_ubyte * 8)(*bytes.fromhex(h[16:32])))


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", w.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("data", ctypes.c_void_p), ("data2", ctypes.c_void_p)]


# DisplayConfig: the monitor's real name ("HP E273q") and a device path that survives reboots.
class LUID(ctypes.Structure):
    _fields_ = [("LowPart", w.DWORD), ("HighPart", ctypes.c_long)]


class DC_PATH_SOURCE(ctypes.Structure):
    _fields_ = [("adapterId", LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("statusFlags", ctypes.c_uint32)]


class DC_RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", ctypes.c_uint32), ("Denominator", ctypes.c_uint32)]


class DC_PATH_TARGET(ctypes.Structure):
    _fields_ = [("adapterId", LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("outputTechnology", ctypes.c_uint32), ("rotation", ctypes.c_uint32), ("scaling", ctypes.c_uint32),
                ("refreshRate", DC_RATIONAL), ("scanLineOrdering", ctypes.c_uint32), ("targetAvailable", ctypes.c_int),
                ("statusFlags", ctypes.c_uint32)]


class DC_PATH(ctypes.Structure):
    _fields_ = [("sourceInfo", DC_PATH_SOURCE), ("targetInfo", DC_PATH_TARGET), ("flags", ctypes.c_uint32)]


class DC_MODE(ctypes.Structure):
    _fields_ = [("infoType", ctypes.c_uint32), ("id", ctypes.c_uint32), ("adapterId", LUID), ("data", ctypes.c_byte * 48)]


class DC_HEADER(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("size", ctypes.c_uint32), ("adapterId", LUID), ("id", ctypes.c_uint32)]


class DC_SOURCE_NAME(ctypes.Structure):
    _fields_ = [("header", DC_HEADER), ("viewGdiDeviceName", ctypes.c_wchar * 32)]


class DC_TARGET_NAME(ctypes.Structure):
    _fields_ = [("header", DC_HEADER), ("flags", ctypes.c_uint32), ("outputTechnology", ctypes.c_uint32),
                ("edidManufactureId", ctypes.c_ushort), ("edidProductCodeId", ctypes.c_ushort),
                ("connectorInstance", ctypes.c_uint32), ("monitorFriendlyDeviceName", ctypes.c_wchar * 64),
                ("monitorDevicePath", ctypes.c_wchar * 128)]


WNDENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, HWND, w.LPARAM)
MONITORENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, HMONITOR, w.HDC, ctypes.POINTER(RECT), w.LPARAM)

_sig = [
    (user32, "EnumWindows", [WNDENUMPROC, w.LPARAM], w.BOOL),
    (user32, "IsWindow", [HWND], w.BOOL),
    (user32, "IsWindowVisible", [HWND], w.BOOL),
    (user32, "IsIconic", [HWND], w.BOOL),
    (user32, "IsZoomed", [HWND], w.BOOL),
    (user32, "GetWindowTextLengthW", [HWND], ctypes.c_int),
    (user32, "GetWindowTextW", [HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int),
    (user32, "GetClassNameW", [HWND, w.LPWSTR, ctypes.c_int], ctypes.c_int),
    (user32, "GetWindowThreadProcessId", [HWND, ctypes.POINTER(w.DWORD)], w.DWORD),
    (user32, "GetWindowLongPtrW", [HWND, ctypes.c_int], ctypes.c_ssize_t),
    (user32, "GetWindow", [HWND, ctypes.c_uint], HWND),
    (user32, "GetWindowRect", [HWND, ctypes.POINTER(RECT)], w.BOOL),
    (user32, "GetWindowPlacement", [HWND, ctypes.POINTER(WINDOWPLACEMENT)], w.BOOL),
    (user32, "SetWindowPos", [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint], w.BOOL),
    (user32, "ShowWindow", [HWND, ctypes.c_int], w.BOOL),
    (user32, "SetForegroundWindow", [HWND], w.BOOL),
    (user32, "GetForegroundWindow", [], HWND),
    (user32, "BringWindowToTop", [HWND], w.BOOL),
    (user32, "MonitorFromWindow", [HWND, w.DWORD], HMONITOR),
    (user32, "MonitorFromRect", [ctypes.POINTER(RECT), w.DWORD], HMONITOR),
    (user32, "EnumDisplayMonitors", [w.HDC, ctypes.POINTER(RECT), MONITORENUMPROC, w.LPARAM], w.BOOL),
    (user32, "GetMonitorInfoW", [HMONITOR, ctypes.POINTER(MONITORINFOEXW)], w.BOOL),
    (user32, "RegisterHotKey", [HWND, ctypes.c_int, ctypes.c_uint, ctypes.c_uint], w.BOOL),
    (user32, "UnregisterHotKey", [HWND, ctypes.c_int], w.BOOL),
    (user32, "VkKeyScanW", [ctypes.c_wchar], ctypes.c_short),
    (user32, "SetWindowDisplayAffinity", [HWND, w.DWORD], w.BOOL),
    (user32, "GetDisplayConfigBufferSizes", [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
                                             ctypes.POINTER(ctypes.c_uint32)], ctypes.c_long),
    (user32, "QueryDisplayConfig", [ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(DC_PATH),
                                    ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(DC_MODE), ctypes.c_void_p], ctypes.c_long),
    (user32, "DisplayConfigGetDeviceInfo", [ctypes.POINTER(DC_HEADER)], ctypes.c_long),
    (shcore, "GetDpiForMonitor", [HMONITOR, ctypes.c_int, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)], ctypes.c_long),
    (dwmapi, "DwmGetWindowAttribute", [HWND, w.DWORD, ctypes.c_void_p, w.DWORD], ctypes.c_long),
    (kernel32, "OpenProcess", [w.DWORD, w.BOOL, w.DWORD], HANDLE),
    (kernel32, "CloseHandle", [HANDLE], w.BOOL),
    (kernel32, "QueryFullProcessImageNameW", [HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)], w.BOOL),
    (kernel32, "GetApplicationUserModelId", [HANDLE, ctypes.POINTER(ctypes.c_uint32), w.LPWSTR], ctypes.c_long),
    (shell32, "SHGetPropertyStoreForWindow", [HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)], ctypes.c_long),
    (ole32, "PropVariantClear", [ctypes.POINTER(PROPVARIANT)], ctypes.c_long),
    (ole32, "CoInitializeEx", [ctypes.c_void_p, w.DWORD], ctypes.c_long),
    (version, "GetFileVersionInfoSizeW", [w.LPCWSTR, ctypes.POINTER(w.DWORD)], w.DWORD),
    (version, "GetFileVersionInfoW", [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p], w.BOOL),
    (version, "VerQueryValueW", [ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint)], w.BOOL),
]
for _dll, _name, _args, _res in _sig:
    _fn = getattr(_dll, _name)
    _fn.argtypes, _fn.restype = _args, _res

IID_IPropertyStore = GUID.parse("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
PKEY_AppUserModel_ID = PROPERTYKEY(GUID.parse("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"), 5)
_GETVALUE = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT))
_RELEASE = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)


def dpi_aware():
    """Physical pixels everywhere (the Qt app already is; the CLI calls this first)."""
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor v2
    except (AttributeError, OSError):
        pass
    ole32.CoInitializeEx(None, 2)  # property-store reads want COM on this thread; harmless if already on


# ---- screens ------------------------------------------------------------------------------------------
@dataclass
class Screen:
    device: str          # \\.\DISPLAY4 - can change after docking, so not the primary key
    id: str              # monitor device path from DisplayConfig - stays put across reboots
    name: str            # "HP E273q"
    rect: tuple          # physical pixels, virtual-desktop coordinates
    work: tuple          # same, minus the taskbar
    dpi: int
    primary: bool
    hmon: int = 0
    where: str = ""

    @property
    def w(self):
        return self.rect[2] - self.rect[0]

    @property
    def h(self):
        return self.rect[3] - self.rect[1]

    @property
    def vertical(self):
        return self.h > self.w

    @property
    def number(self):
        m = re.search(r"(\d+)$", self.device)
        return int(m.group(1)) if m else 0

    def label(self):
        bits = [f"Screen {self.number}", self.name, f"{self.w}×{self.h}"]
        if self.vertical:
            bits.append("vertical")
        if self.where:
            bits.append(self.where)
        return " · ".join(bits)

    def as_json(self):
        return {"device": self.device, "id": self.id, "name": self.name, "rect": list(self.rect),
                "work": list(self.work), "dpi": self.dpi, "primary": self.primary}


def _display_names():
    """{gdi device name: (friendly name, device path)} via QueryDisplayConfig."""
    out = {}
    try:
        np_, nm = ctypes.c_uint32(), ctypes.c_uint32()
        if user32.GetDisplayConfigBufferSizes(2, ctypes.byref(np_), ctypes.byref(nm)):
            return out
        paths, modes = (DC_PATH * np_.value)(), (DC_MODE * nm.value)()
        if user32.QueryDisplayConfig(2, ctypes.byref(np_), paths, ctypes.byref(nm), modes, None):
            return out
        for p in paths[:np_.value]:
            src = DC_SOURCE_NAME()
            src.header.type, src.header.size = 1, ctypes.sizeof(DC_SOURCE_NAME)
            src.header.adapterId, src.header.id = p.sourceInfo.adapterId, p.sourceInfo.id
            tgt = DC_TARGET_NAME()
            tgt.header.type, tgt.header.size = 2, ctypes.sizeof(DC_TARGET_NAME)
            tgt.header.adapterId, tgt.header.id = p.targetInfo.adapterId, p.targetInfo.id
            if user32.DisplayConfigGetDeviceInfo(ctypes.byref(src.header)) == 0 and \
                    user32.DisplayConfigGetDeviceInfo(ctypes.byref(tgt.header)) == 0:
                name = tgt.monitorFriendlyDeviceName or (
                    "Laptop screen" if tgt.outputTechnology in (11, 13, 0x80000000) else "")  # eDP / UDI / internal
                out.setdefault(src.viewGdiDeviceName, (name, tgt.monitorDevicePath))
    except OSError:
        pass
    return out


def list_screens():
    names = _display_names()
    screens = []

    def cb(hmon, _hdc, _rc, _lp):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
        dx, dy = ctypes.c_uint(96), ctypes.c_uint(96)
        shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dx), ctypes.byref(dy))
        friendly, path = names.get(mi.szDevice, ("", ""))
        screens.append(Screen(mi.szDevice, path or mi.szDevice, friendly or "Unnamed screen",
                              mi.rcMonitor.tup(), mi.rcWork.tup(), dx.value, bool(mi.dwFlags & 1), hmon or 0))
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    _describe_positions(screens)
    screens.sort(key=lambda s: s.number)
    return screens


def _describe_positions(screens):
    prim = next((s for s in screens if s.primary), None)
    if not prim:
        return
    pcx, pcy = (prim.rect[0] + prim.rect[2]) / 2, (prim.rect[1] + prim.rect[3]) / 2
    sides = {}
    for s in screens:
        if s is prim:
            s.where = "main screen"
            continue
        dx = (s.rect[0] + s.rect[2]) / 2 - pcx
        dy = (s.rect[1] + s.rect[3]) / 2 - pcy
        if abs(dx) / prim.w >= abs(dy) / prim.h:
            side = "right" if dx > 0 else "left"
        else:
            side = "below" if dy > 0 else "above"
        sides.setdefault(side, []).append((abs(dx) + abs(dy), s))
    for side, lst in sides.items():
        lst.sort(key=lambda t: t[0])
        for n, (_, s) in enumerate(lst):
            near = {"left": "left of main", "right": "right of main", "above": "above main", "below": "below main"}[side]
            s.where = near if n == 0 else f"far {side}"


def find_screen(screens, saved):
    """The current screen for a saved one: same monitor first, then same port, then same spot, else main."""
    if not saved:
        return next((s for s in screens if s.primary), screens[0] if screens else None)
    for key in ("id", "device"):
        for s in screens:
            if saved.get(key) and getattr(s, key) == saved.get(key):
                return s
    for s in screens:
        if list(s.rect) == list(saved.get("rect", [])):
            return s
    return next((s for s in screens if s.primary), screens[0] if screens else None)


def screen_of_rect(screens, rect):
    r = RECT(*rect)
    h = user32.MonitorFromRect(ctypes.byref(r), MONITOR_DEFAULTTONEAREST) or 0
    return next((s for s in screens if s.hmon == h), None)


def screen_of_window(screens, hwnd):
    h = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) or 0
    return next((s for s in screens if s.hmon == h), None)


# ---- windows ------------------------------------------------------------------------------------------
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
                "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland", "ForegroundStaging",
                "MultitaskingViewFrame", "TaskListThumbnailWnd", "Windows.Internal.Shell.TabProxyWindow"}
SKIP_EXES = {"textinputhost.exe", "searchhost.exe", "startmenuexperiencehost.exe", "shellexperiencehost.exe",
             "lockapp.exe", "searchapp.exe", "widgets.exe", "screenclippinghost.exe"}
NOT_RESTORABLE = {("explorer.exe", "CabinetWClass"): "File Explorer folders aren't reopened"}

_exe_cache = {}
_desc_cache = {}


@dataclass
class Win:
    hwnd: int
    pid: int
    exe: str            # full image path ("" if Windows wouldn't say)
    pkg_aumid: str      # packaged apps (new Teams, new Outlook, Terminal): their app id
    aumid: str          # the window's own app id (PWAs, Settings and other frame-hosted apps)
    cls: str
    title: str
    state: str          # normal | max | min
    rect: tuple         # what you see now
    normal: tuple       # where it goes when un-maximised / un-minimised
    restore_max: bool   # minimised from maximised
    desktop: str = ""   # its virtual desktop's id ("*" = shown on every desktop, "" = not asked)

    @property
    def exe_base(self):
        return os.path.basename(self.exe).lower()

    @property
    def launch(self):
        """What to hand ShellExecute to start this app again ("" = can't)."""
        if self.pkg_aumid:
            return "shell:AppsFolder\\" + self.pkg_aumid
        if self.aumid and (self.exe_base == "applicationframehost.exe" or "_crx_" in self.aumid.lower()):
            return "shell:AppsFolder\\" + self.aumid
        if self.exe_base == "applicationframehost.exe":
            return ""
        return self.exe

    @property
    def app(self):
        if self.exe_base == "applicationframehost.exe":
            return self.title or "Windows app"
        return file_description(self.exe) or os.path.splitext(os.path.basename(self.exe))[0] or "Unknown app"


def _process_info(pid):
    """(image path, package app id) - cached per pid, PROCESS_QUERY_LIMITED_INFORMATION only."""
    if pid in _exe_cache:
        return _exe_cache[pid]
    exe = aumid = ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if h:
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = w.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                exe = buf.value
            ln = ctypes.c_uint32(256)
            abuf = ctypes.create_unicode_buffer(256)
            if kernel32.GetApplicationUserModelId(h, ctypes.byref(ln), abuf) == 0:
                aumid = abuf.value
        finally:
            kernel32.CloseHandle(h)
    if len(_exe_cache) > 4000:
        _exe_cache.clear()
    _exe_cache[pid] = (exe, aumid)
    return exe, aumid


def _window_aumid(hwnd):
    pps = ctypes.c_void_p()
    if shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(IID_IPropertyStore), ctypes.byref(pps)) != 0 or not pps.value:
        return ""
    vtbl = ctypes.cast(pps, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    try:
        pv = PROPVARIANT()
        val = ""
        if _GETVALUE(vtbl[5])(pps, ctypes.byref(PKEY_AppUserModel_ID), ctypes.byref(pv)) == 0:
            if pv.vt == 31 and pv.data:  # VT_LPWSTR
                val = ctypes.wstring_at(pv.data)
            ole32.PropVariantClear(ctypes.byref(pv))
        return val
    finally:
        _RELEASE(vtbl[2])(pps)


def file_description(path):
    """"Google Chrome" for chrome.exe - from the file's version resource."""
    if not path:
        return ""
    if path in _desc_cache:
        return _desc_cache[path]
    desc = ""
    try:
        size = version.GetFileVersionInfoSizeW(path, None)
        if size:
            buf = ctypes.create_string_buffer(size)
            if version.GetFileVersionInfoW(path, 0, size, buf):
                p, n = ctypes.c_void_p(), ctypes.c_uint()
                langs = []
                if version.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(p), ctypes.byref(n)) and n.value >= 4:
                    lang, cp = struct.unpack("<HH", ctypes.string_at(p.value, 4))
                    langs.append(f"{lang:04X}{cp:04X}")
                for lang in langs + ["040904B0", "040904E4", "000004B0"]:
                    if version.VerQueryValueW(buf, f"\\StringFileInfo\\{lang}\\FileDescription",
                                              ctypes.byref(p), ctypes.byref(n)) and n.value:
                        desc = ctypes.wstring_at(p.value, n.value).rstrip("\0").strip()
                        if desc:
                            break
    except OSError:
        pass
    _desc_cache[path] = desc
    return desc


def _text(hwnd, fn, size=None):
    n = size or (user32.GetWindowTextLengthW(hwnd) + 1)
    buf = ctypes.create_unicode_buffer(max(n, 2))
    fn(hwnd, buf, len(buf))
    return buf.value


def _cloaked(hwnd):
    v = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), 4)
    return v.value != 0


def _workspace_offset():
    """rcNormalPosition is in workspace coordinates: shifted by the main screen's taskbar if it's top/left."""
    for s in list_screens():
        if s.primary:
            return s.work[0] - s.rect[0], s.work[1] - s.rect[1]
    return 0, 0


def window_rect(hwnd):
    r = RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.tup()


def window_state(hwnd):
    return "min" if user32.IsIconic(hwnd) else "max" if user32.IsZoomed(hwnd) else "normal"


def describe_window(hwnd, offset=None):
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe, pkg = _process_info(pid.value)
    wp = WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(WINDOWPLACEMENT)
    user32.GetWindowPlacement(hwnd, ctypes.byref(wp))
    ox, oy = offset if offset is not None else _workspace_offset()
    n = wp.rcNormalPosition
    return Win(hwnd, pid.value, exe, pkg, _window_aumid(hwnd), _text(hwnd, user32.GetClassNameW, 256),
               _text(hwnd, user32.GetWindowTextW), window_state(hwnd), window_rect(hwnd),
               (n.left + ox, n.top + oy, n.right + ox, n.bottom + oy), bool(wp.flags & WPF_RESTORETOMAXIMIZED))


# ---- virtual desktops: Windows' documented IVirtualDesktopManager + the list Explorer keeps in the registry --
DWM_CLOAKED_SHELL = 2
_VD_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\VirtualDesktops"
CLSID_VirtualDesktopManager = GUID.parse("{AA509086-5CA9-4C25-8F95-589D3C07B48A}")
IID_IVirtualDesktopManager = GUID.parse("{A5CD92FF-29BE-454C-8D04-D82879FB3F1B}")
_VD_GET = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, HWND, ctypes.POINTER(GUID))
ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, w.DWORD, ctypes.POINTER(GUID),
                                   ctypes.POINTER(ctypes.c_void_p)]
ole32.CoCreateInstance.restype = ctypes.c_long
_vdm = []


def _guid_str(g):
    return "%08x-%04x-%04x-%s-%s" % (g.Data1, g.Data2, g.Data3, bytes(g.Data4[:2]).hex(), bytes(g.Data4[2:]).hex())


def list_desktops():
    """([(id, name), ...] in Explorer's order, the current one's id)."""
    out, cur = [], ""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _VD_KEY) as k:
            try:
                ids = bytes(winreg.QueryValueEx(k, "VirtualDesktopIDs")[0])
            except OSError:
                ids = b""
            try:
                cur = str(uuid.UUID(bytes_le=bytes(winreg.QueryValueEx(k, "CurrentVirtualDesktop")[0])))
            except (OSError, ValueError):
                cur = ""
            for n, i in enumerate(range(0, len(ids) - 15, 16)):
                g = str(uuid.UUID(bytes_le=ids[i:i + 16]))
                name = ""
                try:
                    with winreg.OpenKey(k, "Desktops\\{%s}" % g.upper()) as dk:
                        name = winreg.QueryValueEx(dk, "Name")[0]
                except OSError:
                    pass
                out.append((g, name or f"Desktop {n + 1}"))
    except OSError:
        pass
    return out, cur or (out[0][0] if out else "")


def window_desktop(hwnd):
    """The virtual desktop a window is on ("" if Windows won't say)."""
    if not _vdm:
        p = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(CLSID_VirtualDesktopManager), None, 0x1 | 0x4,
                                    ctypes.byref(IID_IVirtualDesktopManager), ctypes.byref(p))
        _vdm.append(p if hr == 0 and p.value else None)
    vdm = _vdm[0]
    if not vdm:
        return ""
    vtbl = ctypes.cast(vdm, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    g = GUID()
    if _VD_GET(vtbl[4])(vdm, hwnd, ctypes.byref(g)) != 0:
        return ""
    s = _guid_str(g)
    return "" if s == "00000000-0000-0000-0000-000000000000" else s


# ---- moving windows between virtual desktops ----------------------------------------------------------
# Windows' documented interface (above) only says which desktop a window is on, and moves this program's own
# windows. Moving another program's window goes through the shell's own desktop manager, which the pyvda
# package wraps (it keeps up with that interface changing between Windows builds). If pyvda isn't installed,
# or this Windows is newer than it knows, Restore still places everything - without changing desktops - and
# says so. Nothing is injected or hooked: these are COM calls to Explorer, like the ones above.
_vda = []


def _vda_mod():
    if not _vda:
        try:
            import pyvda
            pyvda.get_virtual_desktops()  # proves it can talk to this Windows build
            _vda.extend([pyvda, ""])
        except Exception as ex:  # not installed, or a Windows build it doesn't know
            _vda.extend([None, f"{type(ex).__name__}: {ex}"[:160]])
    return _vda[0]


def desktops_movable():
    """Can Restore put a window on another virtual desktop here?"""
    return _vda_mod() is not None


def desktops_why_not():
    _vda_mod()
    return _vda[1]


def window_pin(hwnd):
    """'window' = this window shows on every desktop, 'app' = all of its app's windows do, '' = neither."""
    m = _vda_mod()
    if not m:
        return ""
    try:
        v = m.AppView(hwnd=hwnd)
        return "app" if v.is_app_pinned() else "window" if v.is_pinned() else ""
    except Exception:
        return ""


def move_to_desktop(hwnd, desk_id):
    """Puts the window on that desktop ('*' = show it on every desktop). '' when done, else why not.
    Doesn't switch desktops and doesn't take the keyboard."""
    m = _vda_mod()
    if not m:
        return "can't change desktops on this PC"
    try:
        v = m.AppView(hwnd=hwnd)
        if desk_id == "*":
            if not (v.is_pinned() or v.is_app_pinned()):
                v.pin()
            return ""
        target = next((d for d in m.get_virtual_desktops() if str(d.id).strip("{}").lower() == desk_id), None)
        if target is None:
            return "that desktop is gone"
        if v.is_pinned():
            v.unpin()
        v.move(target)
        return ""
    except Exception as ex:
        return f"Windows wouldn't move it to that desktop ({type(ex).__name__})"


def _cloak(hwnd):
    v = ctypes.c_int(0)
    dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(v), 4)
    return v.value


def list_app_windows(skip_pids=(), all_desktops=False):
    """The windows Alt+Tab would show, top of the stack first. all_desktops: also the ones on your other
    virtual desktops (Windows hides those), each with .desktop set."""
    hwnds = []

    def cb(h, _lp):
        if not user32.IsWindowVisible(h):
            return True
        ex = user32.GetWindowLongPtrW(h, GWL_EXSTYLE) & 0xFFFFFFFF
        appwin = bool(ex & WS_EX_APPWINDOW)
        if not appwin and (ex & WS_EX_TOOLWINDOW or ex & WS_EX_NOACTIVATE or user32.GetWindow(h, GW_OWNER)):
            return True
        if user32.GetWindowTextLengthW(h) == 0:
            return True
        c = _cloak(h)
        if c and not (all_desktops and c == DWM_CLOAKED_SHELL):
            return True
        hwnds.append((h, c))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    offset = _workspace_offset()
    known, cur = list_desktops() if all_desktops else ([], "")
    known_ids = {d for d, _n in known}
    out = []
    for h, c in hwnds:
        win = describe_window(h, offset)
        if win.cls in SKIP_CLASSES or win.exe_base in SKIP_EXES or win.pid in skip_pids:
            continue
        if win.state != "min" and (win.rect[2] - win.rect[0] <= 1 or win.rect[3] - win.rect[1] <= 1):
            continue
        if all_desktops:
            d = window_desktop(h)
            if c:  # hidden because it lives on another desktop
                if not d or d not in known_ids or d == cur:
                    continue
                win.desktop = d
            else:  # showing here: this desktop's, or pinned to every desktop
                win.desktop = "*" if d and d != cur else (d or cur)
        out.append(win)
    return out


user32.WindowFromPoint.argtypes = [w.POINT]
user32.WindowFromPoint.restype = HWND
user32.GetAncestor.argtypes = [HWND, ctypes.c_uint]
user32.GetAncestor.restype = HWND
user32.GetCursorPos.argtypes = [ctypes.POINTER(w.POINT)]
user32.GetCursorPos.restype = w.BOOL
user32.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
user32.FindWindowW.restype = HWND
user32.PostMessageW.argtypes = [HWND, ctypes.c_uint, w.WPARAM, w.LPARAM]
user32.PostMessageW.restype = w.BOOL


def window_under_cursor():
    """The top-level window under the mouse pointer (0 if none)."""
    pt = w.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return 0
    h = user32.WindowFromPoint(pt)
    return (user32.GetAncestor(h, 2) or 0) if h else 0  # GA_ROOT


def app_window_at(skip_pids=(), point=None):
    """(the app window you see under the mouse pointer - or at point -, the point) - the front-most window in the
    Alt+Tab list whose visible frame holds it. Unlike WindowFromPoint, an invisible overlay can't get in the way."""
    pt = w.POINT()
    if point:
        pt.x, pt.y = int(point[0]), int(point[1])
    elif not user32.GetCursorPos(ctypes.byref(pt)):
        return None, (0, 0)
    for x in list_app_windows(skip_pids):  # top of the stack first
        if user32.IsIconic(x.hwnd):
            continue
        l, t, r, b = frame_rect(x.hwnd)
        if l <= pt.x < r and t <= pt.y < b:
            return x, (pt.x, pt.y)
    return None, (pt.x, pt.y)


class ANIMATIONINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.UINT), ("iMinAnimate", ctypes.c_int)]


SPI_GETANIMATION, SPI_SETANIMATION = 0x0048, 0x0049


def hide_quietly(hwnd):
    """Minimise a window without Windows' own fly-to-the-taskbar animation (Skifte animates it instead).
    The animation setting is off only for this one call, in memory, and put straight back - never saved."""
    ai = ANIMATIONINFO(ctypes.sizeof(ANIMATIONINFO), 0)
    on = bool(user32.SystemParametersInfoW(SPI_GETANIMATION, ai.cbSize, ctypes.byref(ai), 0)) and ai.iMinAnimate
    off = ANIMATIONINFO(ctypes.sizeof(ANIMATIONINFO), 0)
    if on:
        user32.SystemParametersInfoW(SPI_SETANIMATION, off.cbSize, ctypes.byref(off), 0)
    try:
        # the window you're typing in gives the keyboard to the next one; any other just goes down
        user32.ShowWindow(hwnd, SW_MINIMIZE if user32.GetForegroundWindow() == hwnd else SW_SHOWMINNOACTIVE)
    finally:
        if on:
            ai.iMinAnimate = 1
            user32.SystemParametersInfoW(SPI_SETANIMATION, ai.cbSize, ctypes.byref(ai), 0)


def unminimize_quietly(hwnd):
    """Back from the taskbar without Windows' own animation and without taking the keyboard."""
    if not user32.IsIconic(hwnd):
        return
    ai = ANIMATIONINFO(ctypes.sizeof(ANIMATIONINFO), 0)
    on = bool(user32.SystemParametersInfoW(SPI_GETANIMATION, ai.cbSize, ctypes.byref(ai), 0)) and ai.iMinAnimate
    off = ANIMATIONINFO(ctypes.sizeof(ANIMATIONINFO), 0)
    if on:
        user32.SystemParametersInfoW(SPI_SETANIMATION, off.cbSize, ctypes.byref(off), 0)
    try:
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    finally:
        if on:
            ai.iMinAnimate = 1
            user32.SystemParametersInfoW(SPI_SETANIMATION, ai.cbSize, ctypes.byref(ai), 0)


def open_start_menu():
    """What the Windows key does, asked of Explorer directly (no key presses are faked)."""
    tray = user32.FindWindowW("Shell_TrayWnd", None)
    return bool(tray and user32.PostMessageW(tray, 0x0112, 0xF130, 0))  # WM_SYSCOMMAND, SC_TASKLIST


def toggle_desktop():
    """What Win+D does: show the desktop, or bring the windows back."""
    tray = user32.FindWindowW("Shell_TrayWnd", None)
    return bool(tray and user32.PostMessageW(tray, 0x0111, 407, 0))  # WM_COMMAND, Explorer's "toggle desktop"


def foreground_window():
    return user32.GetForegroundWindow() or 0


def window_pid(hwnd):
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def exclude_from_capture(hwnd):
    """Keep one of OUR windows (the pill) out of screen shares and recordings."""
    return bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))


# ---- moving windows -----------------------------------------------------------------------------------
def _to_normal(hwnd):
    """Un-minimise / un-maximise without stealing focus."""
    for _ in range(2):
        if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)


def move_window(hwnd, rect):
    """Returns '' when it worked, else why not. Twice, because crossing to a screen with another scale
    makes the window resize itself on arrival."""
    l, t, r, b = rect
    for _ in range(2):
        if not user32.SetWindowPos(hwnd, None, l, t, r - l, b - t, SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER):
            err = ctypes.get_last_error()
            return "Windows said no - it runs as administrator" if err == 5 else f"Windows error {err}"
    return ""


def inset_rect(work, frac=0.1):
    l, t, r, b = work
    dx, dy = int((r - l) * frac / 2), int((b - t) * frac / 2)
    return (l + dx, t + dy, r - dx, b - dy)


def _inside(rect, area):
    cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
    return area[0] <= cx < area[2] and area[1] <= cy < area[3]


def maximize_on(hwnd, screen):
    """Full size on that screen. Activates it (ShowWindow can't maximise quietly)."""
    if user32.IsZoomed(hwnd) and user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) == screen.hmon:
        return ""
    _to_normal(hwnd)
    rect = window_rect(hwnd)
    if not _inside(rect, screen.work):
        why = move_window(hwnd, inset_rect(screen.work))
        if why:
            return why
    user32.ShowWindow(hwnd, SW_MAXIMIZE)
    return ""


def frame_rect(hwnd):
    """The edges you see - GetWindowRect also counts the invisible resize border."""
    r = RECT()
    if dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) == 0:
        return r.tup()
    return window_rect(hwnd)


# How big Teams/Outlook get when the hotkey brings them up. Fractions of the screen minus the taskbar.
SIZES = (("max", "Full size"), ("left50", "Left half"), ("right50", "Right half"), ("left67", "Left two-thirds"),
         ("right67", "Right two-thirds"), ("middle", "Middle"), ("custom", "My own size"))
PRESET_FRAC = {"left50": (0, 0, .5, 1), "right50": (.5, 0, 1, 1), "left67": (0, 0, 2 / 3, 1),
               "right67": (1 / 3, 0, 1, 1), "middle": (.125, 0, .875, 1)}


def frac_rect(work, frac):
    l, t, r, b = work
    W, H = r - l, b - t
    return (round(l + frac[0] * W), round(t + frac[1] * H), round(l + frac[2] * W), round(t + frac[3] * H))


def rect_frac(work, rect):
    l, t, r, b = work
    W, H = max(1, r - l), max(1, b - t)
    return [round((rect[0] - l) / W, 4), round((rect[1] - t) / H, 4), round((rect[2] - l) / W, 4), round((rect[3] - t) / H, 4)]


def place_visible(hwnd, rect):
    """Put the visible edges exactly on rect (so two halves meet with no gap)."""
    why = move_window(hwnd, rect)
    if why:
        return why
    wr, fr = window_rect(hwnd), frame_rect(hwnd)
    adj = (rect[0] - (fr[0] - wr[0]), rect[1] - (fr[1] - wr[1]), rect[2] + (wr[2] - fr[2]), rect[3] + (wr[3] - fr[3]))
    return move_window(hwnd, adj) if adj != tuple(rect) else ""


FULL = (0.0, 0.0, 1.0, 1.0)


def size_frac(size):
    """A saved size as (fractions of the screen minus the taskbar, measured on the visible edges?).
    'box' is what the Arrange editor saves; the older presets and 'custom' still work. None = full size."""
    size = size or {}
    mode = size.get("mode", "max")
    if mode in PRESET_FRAC:
        return tuple(PRESET_FRAC[mode]), True
    if mode in ("box", "custom") and size.get("frac"):
        return tuple(size["frac"]), mode == "box"
    return None, True


def is_full(frac, tol=0.01):
    return frac is None or all(abs(a - b) <= tol for a, b in zip(frac, FULL))


HWND_TOPMOST, HWND_NOTOPMOST = ctypes.c_void_p(-1), ctypes.c_void_p(-2)
SWP_NOSIZE, SWP_NOMOVE = 0x1, 0x2


def raise_quietly(hwnd, under=0):
    """To the top of the ordinary windows without taking the keyboard (topmost on, then off again).
    under: a window that has to stay in front of it the whole time (the switch cover). The window goes in right
    under that one instead of to the very top, so it never shows above it - not even for the frame in between."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    f = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER
    user32.SetWindowPos(hwnd, ctypes.c_void_p(under) if under else HWND_TOPMOST, 0, 0, 0, 0, f)
    user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, f)


def fill_quietly(hwnd, screen):
    """Full size on that screen without taking focus - a real maximise always activates the window."""
    if user32.IsZoomed(hwnd) and user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST) == screen.hmon:
        return ""
    if not user32.IsIconic(hwnd) and not user32.IsZoomed(hwnd) and \
            all(abs(a - b) <= 3 for a, b in zip(frame_rect(hwnd), screen.work)):
        return ""
    _to_normal(hwnd)
    return place_visible(hwnd, screen.work)


def show_on(hwnd, screen, size=None, quiet=False):
    """Bring the window to its spot on that screen: full size, or the box you arranged.
    quiet: never activate it (full size then fills the screen instead of maximising)."""
    frac, visible = size_frac(size)
    if is_full(frac):
        return fill_quietly(hwnd, screen) if quiet else maximize_on(hwnd, screen)
    target = frac_rect(screen.work, frac)
    if not user32.IsIconic(hwnd) and not user32.IsZoomed(hwnd):
        now = frame_rect(hwnd) if visible else window_rect(hwnd)
        if all(abs(a - b) <= 3 for a, b in zip(now, target)):
            return ""
    _to_normal(hwnd)
    return place_visible(hwnd, target) if visible else move_window(hwnd, target)


def activate(hwnd):
    """Bring to the front. Allowed right after our hotkey or a click on our window; else the taskbar flashes."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    ok = bool(user32.SetForegroundWindow(hwnd))
    user32.BringWindowToTop(hwnd)
    return ok


def start_app(target):
    """ShellExecute - same as double-clicking it. 'shell:AppsFolder\\<id>' starts packaged apps."""
    if target.lower().startswith("shell:"):
        os.startfile(target)
    else:
        os.startfile(target, cwd=os.path.dirname(target) or None)


# ---- hotkeys ------------------------------------------------------------------------------------------
_NAMED_VK = {"space": 0x20, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B,
             "backspace": 0x08, "ins": 0x2D, "insert": 0x2D, "del": 0x2E, "delete": 0x2E, "home": 0x24,
             "end": 0x23, "pgup": 0x21, "pageup": 0x21, "pgdown": 0x22, "pagedown": 0x22, "left": 0x25,
             "up": 0x26, "right": 0x27, "down": 0x28, "pause": 0x13, "print": 0x2C, "scrolllock": 0x91}


def parse_hotkey(text):
    """'Ctrl+Alt+Space' -> (modifiers, virtual key) or None. The key is read for the current keyboard
    layout, so '§' or 'Ö' on a Swedish keyboard work."""
    if not text:
        return None
    parts = text.split("+")
    if text.endswith("++"):
        parts = parts[:-2] + ["+"]
    mods, vk = 0, 0
    for p in parts:
        k = p.strip().lower()
        if k in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif k == "alt":
            mods |= MOD_ALT
        elif k == "shift":
            mods |= MOD_SHIFT
        elif k in ("win", "meta"):
            mods |= MOD_WIN
        elif k in _NAMED_VK:
            vk = _NAMED_VK[k]
        elif re.fullmatch(r"f([1-9]|1\d|2[0-4])", k):
            vk = 0x70 + int(k[1:]) - 1
        elif len(p.strip()) == 1:
            r = user32.VkKeyScanW(p.strip())
            if r == -1:
                return None
            vk = r & 0xFF
        else:
            return None
    if not vk or not mods:
        return None
    return mods, vk


# ---- Teams / Outlook ----------------------------------------------------------------------------------
@dataclass
class PairApp:
    key: str
    name: str
    emoji: str
    aumid: str            # the notification sender and how to start it
    exes: tuple
    classes: tuple
    title_end: str
    win_aumid: str = ""   # only windows with this app id (a web app inside Edge/Chrome, a Store app)
    launch: str = ""      # how to start it when it isn't running ("" = shell:AppsFolder\<aumid>)
    title_has: str = ""   # one window only: the one whose title has this (a page in Edge, say)
    hwnd: int = 0         # ...and the window it was picked from, followed while it stays open
    exe_path: str = ""    # the program's file, for its icon while none of its windows is around

    @property
    def start_target(self):
        return self.launch or ("shell:AppsFolder\\" + self.aumid if self.aumid else "")

    def as_json(self):
        return {"key": self.key, "name": self.name, "emoji": self.emoji, "aumid": self.aumid, "exes": list(self.exes),
                "classes": list(self.classes), "title_end": self.title_end, "win_aumid": self.win_aumid,
                "launch": self.launch, "title_has": self.title_has, "hwnd": self.hwnd, "exe_path": self.exe_path}

    @classmethod
    def from_json(cls, d):
        return cls(d["key"], d.get("name", d["key"]), d.get("emoji", "●"), d.get("aumid", ""), tuple(d.get("exes", ())),
                   tuple(d.get("classes", ())), d.get("title_end", ""), d.get("win_aumid", ""), d.get("launch", ""),
                   d.get("title_has", ""), int(d.get("hwnd", 0) or 0), d.get("exe_path", ""))


PAIR = (
    PairApp("teams", "Teams", "💬", "MSTeams_8wekyb3d8bbwe!MSTeams", ("ms-teams.exe",), ("TeamsWebView",),
            "Microsoft Teams"),
    PairApp("outlook", "Outlook", "📧", "Microsoft.OutlookForWindows_8wekyb3d8bbwe!Microsoft.OutlookforWindows",
            ("olk.exe", "outlook.exe"), ("Outlook Host", "rctrl_renwnd32"), "Outlook"),
)


def app_key_for(x):
    """A stable key for the app a window belongs to (what groups store)."""
    for a in PAIR:
        if x.exe_base in a.exes:
            return a.key
    if x.pkg_aumid:
        return "pkg:" + x.pkg_aumid.lower()
    if x.aumid and ("_crx_" in x.aumid.lower() or x.exe_base == "applicationframehost.exe"):
        return "id:" + x.aumid.lower()
    return "exe:" + x.exe_base


def app_for_window(x):
    """An app definition made from one of its windows (for apps that aren't built in)."""
    key = app_key_for(x)
    for a in PAIR:
        if a.key == key:
            return a
    strict = bool(x.aumid) and ("_crx_" in x.aumid.lower() or x.exe_base == "applicationframehost.exe")
    name = x.app
    if strict and "_crx_" in x.aumid.lower():
        name = x.title.split(" - ")[0][:32] or name  # a web app: its own name, not the browser's
    return PairApp(key, name, "●", x.pkg_aumid or (x.aumid if strict else ""), (x.exe_base,), (x.cls,), "",
                   x.aumid if strict else "", x.launch, exe_path=x.exe)


BROWSERS = ("microsoft edge", "google chrome", "mozilla firefox", "brave", "opera")
BROWSER_EXES = ("msedge.exe", "chrome.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe")


def is_browser(x):
    return x.exe_base in BROWSER_EXES or any(b in x.title.lower() for b in BROWSERS)


def title_parts(x):
    """A browser window's title in pieces, without the browser and the Edge profile:
    'Endpoint security - Microsoft Intune admin center - Work - Microsoft Edge' -> ['Endpoint security', 'Microsoft
    Intune admin center']. A window you've named in Edge (Name window) is just its name."""
    t = x.title.replace("\u200b", "")
    parts = [p.strip() for p in re.split(r"\s+[-\u2013\u2014]\s+", t) if p.strip()]
    if len(parts) > 1 and any(b in parts[-1].lower() for b in BROWSERS):
        parts = parts[:-1]
        if len(parts) > 1 and " " not in parts[-1] and len(parts[-1]) <= 15:
            parts = parts[:-1]  # the profile, e.g. "Work"
    if parts:
        parts[-1] = re.sub(r"\s+and \d+ more pages?$", "", parts[-1])
    return [p for p in parts if p] or [x.title.strip() or x.app]


def page_title(x):
    """'PC-123 - Microsoft Intune admin center and 2 more pages - Work - Microsoft Edge' -> 'PC-123'."""
    return title_parts(x)[0][:60]


def site_title(x):
    """... -> 'Microsoft Intune admin center': the site the window is on, which stays put while you click around."""
    return title_parts(x)[-1][:60]


def member_for_window(x):
    """Just this window of a program (an Edge window on Intune, say) as something a group can hold.
    A browser window is found again by the site its title shows (or the name you gave the window in Edge); any
    other program's by the first part of its title - 'PC-123 - ScreenConnect - Connected' by 'PC-123', not by
    'Connected', which every ScreenConnect session says. Until it closes, it's simply followed by its handle."""
    base = app_for_window(x)
    page = page_title(x)
    slug = re.sub(r"[^a-z0-9]+", "-", page.lower()).strip("-")[:40] or str(x.hwnd)
    return PairApp(key=f"win:{x.exe_base}:{slug}", name=page, emoji=base.emoji, aumid=base.aumid, exes=base.exes,
                   classes=base.classes, title_end="", win_aumid=base.win_aumid, launch="",
                   title_has=site_title(x) if is_browser(x) else page, hwnd=x.hwnd, exe_path=x.exe)


_program_cache = {}


def find_program(exe_base):
    """Where a program is installed, by its file name - looked for two folders deep in Program Files and the
    per-user program folders ('' if not there). Only lists folders; for an icon when none of its windows is open."""
    if exe_base in _program_cache:
        return _program_cache[exe_base]
    env = os.environ
    roots = [env.get("ProgramFiles", r"C:\Program Files"), env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
             os.path.join(env.get("LOCALAPPDATA", ""), "Programs"), os.path.join(env.get("LOCALAPPDATA", ""), "Apps")]
    found = ""
    for root in roots:
        if found or not root or not os.path.isdir(root):
            continue
        try:
            level1 = [e.path for e in os.scandir(root) if e.is_dir(follow_symlinks=False)]
        except OSError:
            continue
        for d in level1:
            for cand in (os.path.join(d, exe_base),):
                if os.path.isfile(cand):
                    found = cand
                    break
            if found:
                break
            try:
                for e in os.scandir(d):
                    if e.is_dir(follow_symlinks=False) and os.path.isfile(os.path.join(e.path, exe_base)):
                        found = os.path.join(e.path, exe_base)
                        break
            except OSError:
                pass
            if found:
                break
    _program_cache[exe_base] = found
    return found


def window_exe(hwnd):
    """The program file behind a window ('' if Windows won't say)."""
    pid = window_pid(hwnd) if hwnd else 0
    return _process_info(pid)[0] if pid else ""


def window_title(hwnd):
    return _text(hwnd, user32.GetWindowTextW) if hwnd and user32.IsWindow(hwnd) else ""


def title_change(old, new):
    """What changed in a window title, short: 'PC-1 - ScreenConnect - Connected' -> '... - Disconnected' gives
    'Connected → Disconnected'. Falls back to the new title."""
    split = lambda t: [p.strip() for p in re.split(r"\s+[-–—|]\s+", t or "") if p.strip()]
    a, b = split(old), split(new)
    gone, came = [p for p in a if p not in b], [p for p in b if p not in a]
    if len(gone) == 1 and len(came) == 1:
        return f"{gone[0][:40]} → {came[0][:40]}"
    if came and not gone:
        return " - ".join(came)[:80]
    if gone and not came:
        return "No longer " + " - ".join(gone)[:70]
    return (new or "").strip()[:80] or "Title cleared"


def says_any(text, says):
    """says: 'urgent, Anna' - True when the text has any of them (no words = anything goes)."""
    words = [s.strip().casefold() for s in (says or "").split(",") if s.strip()]
    return not words or any(s in (text or "").casefold() for s in words)


def find_main_window(app, windows, remembered=0, taken=frozenset()):
    """The app's main window: the one we used last if it's still there, else the best-looking big one.
    (Pop-out chats, meeting windows and opened mails are smaller and titled differently.)"""
    def mine(x):
        if x.exe_base not in app.exes:
            return False
        if app.win_aumid:
            return (x.aumid or "") == app.win_aumid
        return "_crx_" not in (x.aumid or "").lower()  # a web app's window isn't its browser's window

    cands = [x for x in windows if mine(x) and x.hwnd not in taken]
    if not cands:
        return None
    if app.title_has or app.hwnd:  # one particular window: never just any window of that program
        for x in cands:
            if x.hwnd in {remembered, app.hwnd} - {0}:
                return x
        want = app.title_has.casefold()
        return next((x for x in cands if want and want in x.title.casefold()), None)
    for x in cands:
        if x.hwnd == remembered:
            return x

    def score(x):
        r = x.normal if x.state == "min" else x.rect
        area = max(0, r[2] - r[0]) * max(0, r[3] - r[1])
        s = area / 1e7
        if x.cls in app.classes:
            s += 2
        if x.title.endswith(app.title_end):
            s += 2
        if app.key == "outlook" and x.title.count(" – ") + x.title.count(" - ") >= 2:
            s += 1  # "Inbox – name – Outlook" is the main window; an opened mail is "Subject – Outlook"
        return s

    return max(cands, key=score)


# ---- the apps' own icons (read from their install folder, which Windows lists in the registry) ---------
_PKG_KEY = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"


def package_root(family):
    """Install folder of a packaged app, newest version - e.g. 'MSTeams_8wekyb3d8bbwe'."""
    name, pub = family.rsplit("_", 1)
    best = (None, "")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PKG_KEY) as k:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                except OSError:
                    break
                i += 1
                if not (sub.startswith(name + "_") and sub.endswith("_" + pub)):
                    continue
                try:
                    ver = tuple(int(x) for x in sub[len(name) + 1:].split("_")[0].split("."))
                    with winreg.OpenKey(k, sub) as sk:
                        root = winreg.QueryValueEx(sk, "PackageRootFolder")[0]
                except (OSError, ValueError):
                    continue
                if best[0] is None or ver > best[0]:
                    best = (ver, root)
    except OSError:
        pass
    return best[1]


def app_logo(aumid, want=64):
    """Path of the app's own logo PNG (the taskbar style, no tile behind it), or ''."""
    try:
        family, app_id = aumid.split("!", 1)
        root = package_root(family)
        if not root:
            return ""
        logo = ""
        for el in ET.parse(os.path.join(root, "AppxManifest.xml")).iter():
            if el.tag.endswith("}Application") and el.get("Id") == app_id:
                for ve in el.iter():
                    if ve.tag.endswith("}VisualElements"):
                        logo = ve.get("Square44x44Logo") or ""
        if not logo:
            return ""
        folder = os.path.join(root, os.path.dirname(logo))
        stem, ext = os.path.splitext(os.path.basename(logo))
        cands = []
        for f in os.listdir(folder):
            m = re.fullmatch(re.escape(stem) + r"\.targetsize-(\d+)(_altform-unplated)?" + re.escape(ext), f, re.I)
            if m:
                n = int(m.group(1))
                cands.append((0 if m.group(2) else 1, 0 if n >= want else 1, abs(n - want), f))
        if not cands:
            return os.path.join(root, logo) if os.path.exists(os.path.join(root, logo)) else ""
        return os.path.join(folder, min(cands)[3])
    except (OSError, ValueError, ET.ParseError):
        return ""


# ---- activity (Windows notification database, read-only) ----------------------------------------------
FT_EPOCH = 11644473600
NOTIF_DB = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Notifications\wpndatabase.db")
_ATTENTION_GLYPHS = {"activity", "alert", "alarm", "attention", "newmessage", "error"}


def filetime_now():
    return int((time.time() + FT_EPOCH) * 10_000_000)


def filetime_to_epoch(ft):
    return ft / 10_000_000 - FT_EPOCH if ft else 0.0


@dataclass
class Activity:
    running: bool = True
    badge: int = 0           # the app's own unread number on its taskbar icon (Teams)
    glyph: bool = False      # a badge symbol instead of a number
    new_toasts: int = 0      # notifications since you last looked at the app
    last_time: float = 0.0
    last_text: str = ""
    error: str = ""
    note: str = ""           # Skifte's own news about its window: asked for attention, its title changed

    @property
    def count(self):
        return self.badge or self.new_toasts

    @property
    def has_new(self):
        return bool(self.badge or self.glyph or self.new_toasts or self.note)


def _toast_text(payload, full=False):
    s = payload.decode("utf-8", "ignore") if isinstance(payload, (bytes, bytearray)) else str(payload or "")
    texts = [html.unescape(re.sub(r"<[^>]+>", "", t)).strip() for t in re.findall(r"<text[^>]*>(.*?)</text>", s, re.S)]
    if full:
        return " ".join(t for t in texts if t)
    return " — ".join(t for t in texts[:2] if t)[:90]


def notification_senders():
    """The app ids Windows keeps notifications for (an app shows up once it has sent one)."""
    try:
        con = sqlite3.connect(f"file:{NOTIF_DB}?mode=ro", uri=True, timeout=0.5)
    except sqlite3.Error:
        return set()
    try:
        return {r[0] for r in con.execute("select PrimaryId from NotificationHandler") if r[0]}
    except sqlite3.Error:
        return set()
    finally:
        con.close()


def read_activity(seen_ft, apps=PAIR, says=None):
    """{app key: Activity}. seen_ft = {key: FILETIME you last had that app in front}.
    says = {key: 'word, other'}: only notifications whose text has one of those count for that app."""
    says = says or {}
    res = {a.key: Activity() for a in apps}
    try:
        con = sqlite3.connect(f"file:{NOTIF_DB}?mode=ro", uri=True, timeout=0.5)
    except sqlite3.Error as ex:
        for a in res.values():
            a.error = str(ex)
        return res
    try:
        now = filetime_now()
        for app in apps:
            act = res[app.key]
            row = con.execute("select RecordId from NotificationHandler where PrimaryId=?", (app.aumid,)).fetchone()
            if not row:
                continue
            hid = row[0]
            b = con.execute("select Payload from Notification where HandlerId=? and Type='badge' "
                            "order by ArrivalTime desc limit 1", (hid,)).fetchone()
            if b:
                m = re.search(rb'value="([^"]*)"', bytes(b[0] or b""))
                v = m.group(1).decode("ascii", "ignore") if m else ""
                if v.isdigit():
                    act.badge = int(v)
                else:
                    act.glyph = v.lower() in _ATTENTION_GLYPHS
            rows = con.execute("select ArrivalTime, Payload from Notification where HandlerId=? and Type='toast' "
                               "and ArrivalTime>? and (ExpiryTime=0 or ExpiryTime>?) order by ArrivalTime desc",
                               (hid, int(seen_ft.get(app.key, now)), now)).fetchall()
            if says.get(app.key):
                rows = [r for r in rows if says_any(_toast_text(r[1], full=True), says[app.key])]
            act.new_toasts = len(rows)
            if rows:
                act.last_time = filetime_to_epoch(rows[0][0])
                act.last_text = _toast_text(rows[0][1])
    except sqlite3.Error as ex:
        for a in res.values():
            a.error = str(ex)
    finally:
        con.close()
    return res


# ---- layouts ------------------------------------------------------------------------------------------
def capture_layout(name, skip_pids=()):
    """Every app window on every virtual desktop, with where it sits."""
    screens = list_screens()
    desktops, cur = list_desktops()
    entries = []
    for x in list_app_windows(skip_pids, all_desktops=True):
        scr = screen_of_window(screens, x.hwnd)
        note = NOT_RESTORABLE.get((x.exe_base, x.cls), "")
        if not note and not x.launch:
            note = "Windows won't say which program this is"
        entries.append({
            "include": not note, "note": note, "app": x.app, "exe": x.exe, "launch": x.launch,
            "pkg_aumid": x.pkg_aumid, "aumid": x.aumid, "cls": x.cls, "title": x.title, "state": x.state,
            "restore_max": x.restore_max, "rect": list(x.rect), "normal": list(x.normal),
            "screen": scr.as_json() if scr else None, "desktop": x.desktop,
        })
        if not note:
            b = pages.capture(x.exe, x.hwnd, x.title)  # a browser window: the page it shows (read only)
            if b:
                entries[-1]["browser"] = dict(b, open=True)
    return {"name": name, "saved": time.strftime("%Y-%m-%dT%H:%M:%S"), "screens": [s.as_json() for s in screens],
            "desktops": [{"id": d, "name": n} for d, n in desktops], "current_desktop": cur, "windows": entries}


def _strict_id(e_aumid, exe_base):
    return exe_base == "applicationframehost.exe" or "_crx_" in (e_aumid or "").lower()


def entry_matches(e, x):
    if not e.get("exe") or os.path.normcase(e["exe"]) != os.path.normcase(x.exe):
        return False
    if _strict_id(e.get("aumid"), x.exe_base) or _strict_id(x.aumid, x.exe_base):
        return (e.get("aumid") or "") == (x.aumid or "")
    return True


def match_score(e, x):
    s = difflib.SequenceMatcher(None, e.get("title", ""), x.title).ratio()
    if e.get("cls") == x.cls:
        s += 2
    return s


def entry_pages(e):
    """A browser window in a layout that opens its own pages: {"profile", "pages"}; None = start it plainly."""
    b = e.get("browser") or {}
    if b.get("open") and [u for u in b.get("pages") or [] if u] and pages.is_browser_exe(e.get("exe")):
        return b
    return None


SIGN_IN = ("login", "sso", "auth", "account", "signin")


def app_key(e):
    return (e.get("launch") or e.get("exe") or e.get("app") or "").lower() + "|" + (
        (e.get("aumid") or "") if _strict_id(e.get("aumid"), os.path.basename(e.get("exe", "")).lower()) else "")


def offset_rect(rect, old, new):
    """Same spot relative to its screen, if the screen moved; kept on that screen."""
    if not old or (list(old["rect"]) == list(new.rect) and list(old.get("work", new.work)) == list(new.work)):
        return tuple(rect)  # same screen, same place: exactly where it was (snapped windows hang over the edge)
    dx, dy = new.rect[0] - old["rect"][0], new.rect[1] - old["rect"][1]
    l, t, r, b = rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy
    pad = 24  # invisible resize borders stick out past the screen edge
    W, H = min(r - l, new.work[2] - new.work[0] + 2 * pad), min(b - t, new.work[3] - new.work[1] + 2 * pad)
    l = max(new.work[0] - pad, min(l, new.work[2] + pad - W))
    t = max(new.work[1] - pad, min(t, new.work[3] + pad - H))
    return (l, t, l + W, t + H)


class Restorer:
    """Brings a saved layout back: starts what isn't running, then puts each window where it was - its screen,
    its spot and its virtual desktop - as it appears.

    start() once, then step() about once a second until it returns True.

    A window isn't done the moment it has been placed. Apps move and resize their own window when they finish
    loading (a splash turns into the real window, Teams jumps a moment after it shows), so every window is
    watched: whenever it has left its place it is put back, and it only counts as done once it has sat still in
    the right place for STABLE seconds - and, for an app Restore started itself, not before WATCH_STARTED seconds
    after its window showed up. status(i) says where each window is in that, for the app to show."""
    TIMEOUT = 150
    WATCH_OPEN = 6       # an app that was already running: watched at least this long
    WATCH_STARTED = 25   # an app Restore started: its window often changes size when loading is done
    STABLE = 5           # in place and not moving for this long = done
    MAX_TRIES = 12       # a window that keeps leaving its place is given up on after this many corrections
    NEXT_START = 12      # several windows of one program: the next is started this long after the last at most

    def __init__(self, layout, launch_missing=True, log=None, dry=False, skip_pids=()):
        self.entries = [e for e in layout.get("windows", []) if e.get("include", True)]
        self.launch_missing, self.dry, self.skip_pids = launch_missing, dry, tuple(skip_pids)
        self.log = log or (lambda s: None)
        self.screens = list_screens()
        self.assigned, self.placed_at, self.tries, self.failed, self.done = {}, {}, {}, {}, set()
        self.seen_at, self.ok_since, self.desk_note, self.launched, self.said = {}, {}, {}, set(), set()
        self.t0 = 0.0
        self.owed, self.had, self.last_start = {}, {}, {}
        self.opened, self.at_start, self.urls = {}, set(), {}  # browser windows Restore opened with their pages
        self.paged = [i for i, e in enumerate(self.entries) if entry_pages(e)]
        self.targets =[self._target(e) for e in self.entries]
        today, self.cur_desk = list_desktops()
        self.desk_names = dict(today)
        self.desk = [self._desk_target(e.get("desktop", ""), layout.get("desktops") or [], today) for e in self.entries]
        self.many_desks = len({d for d in self.desk if d and d != "*"}) > 1 or any(
            d and d not in ("*", self.cur_desk) for d in self.desk)
        self.move_desks = self.many_desks or any(d == "*" for d in self.desk)
        if self.move_desks and not desktops_movable():
            self.move_desks = False
            self.log("Windows stay on the desktop they open on - the desktop helper isn't available here ("
                     + desktops_why_not() + ")")

    def _target(self, e):
        """(state, rect, screen) where this entry should end up on today's screens."""
        scr = find_screen(self.screens, e.get("screen"))
        state = e.get("state", "normal")
        base = e["normal"] if state in ("max", "min") else e["rect"]
        rect = offset_rect(base, e.get("screen"), scr)
        if state == "max" and not _inside(rect, scr.rect):
            rect = inset_rect(scr.work)
        return state, rect, scr

    @staticmethod
    def _desk_target(saved_id, saved, today):
        """Today's desktop for a saved one: the same desktop, else the one with its name, else the one in its
        position. "" = leave the window where it is, "*" = on every desktop."""
        if saved_id in ("", "*", None):
            return saved_id or ""
        ids = [d for d, _n in today]
        if saved_id in ids:
            return saved_id
        pos = next((k for k, s in enumerate(saved) if s.get("id") == saved_id), None)
        name = saved[pos].get("name", "") if pos is not None else ""
        by_name = [d for d, n in today if name and n == name]
        if len(by_name) == 1:
            return by_name[0]
        return ids[pos] if pos is not None and pos < len(ids) else ""

    def desk_name(self, i):
        d = self.desk[i]
        return "every desktop" if d == "*" else self.desk_names.get(d, "") if d else ""

    def start(self):
        self.t0 = time.time()
        live = list_app_windows(self.skip_pids, all_desktops=True)
        # The layout can hold several windows of one program (a terminal on two screens): it is started once
        # for every window that is missing, not once per program. The first now, the rest one at a time from
        # step() as the windows show up.
        self.owed, self.had, self.last_start = {}, {}, {}
        self.at_start = {x.hwnd for x in live}
        self._open_pages(live)
        by_app = {}
        for i, e in enumerate(self.entries):
            if i not in self.paged:  # a browser window with its own pages is opened by _open_pages
                by_app.setdefault(app_key(e), []).append(e)
        for k, es in by_app.items():
            e = es[0]
            have = sum(1 for x in live if entry_matches(e, x))
            short = len(es) - have
            if short <= 0 or not self.launch_missing:
                continue
            if not e.get("launch"):
                self.log(f"Can't start {e['app']} - no program to start")
                continue
            if self.dry:
                self.log(f"Would start {e['app']}" + (f" ({short} windows)" if short > 1 else ""))
                continue
            self.owed[k] = (e, short)
            self._start_next(k, have)

    def _url(self, x):
        """The page a browser window shows now (read once a step)."""
        if x.hwnd not in self.urls:
            r = pages.read_window(x.hwnd)
            self.urls[x.hwnd] = (r or {}).get("url", "")
        return self.urls[x.hwnd]

    def _shows_pages(self, i, x):
        b = entry_pages(self.entries[i])
        return pages.site(self._url(x)) in {pages.site(u) for u in b["pages"]}

    def _pages_fit(self, i, x, now):
        """Can this open window be entry i's? It shows one of its sites - or Restore opened the pages, and this is
        a new window of that browser that is still loading or signing in (or nothing better came for 10 s)."""
        if self._shows_pages(i, x):
            return True
        if i not in self.opened or x.hwnd in self.at_start:
            return False
        url = self._url(x)
        if pages.is_blank(url) or any(w in pages.site(url) for w in SIGN_IN):
            return True
        return now - self.opened[i] > 10

    def _open_pages(self, live):
        """Every browser window with saved pages that no open window shows: opened in a new window."""
        claimed = set()
        for i in self.paged:
            e, b = self.entries[i], entry_pages(self.entries[i])
            have = next((x for x in live if x.hwnd not in claimed and entry_matches(e, x) and self._shows_pages(i, x)), None)
            if have:
                claimed.add(have.hwnd)
                continue
            n = len(b["pages"])
            what = f"{n} page{'s' if n != 1 else ''}" if n > 1 else pages.site(b["pages"][0]) or "its page"
            if not self.launch_missing:
                continue
            if self.dry:
                self.log(f"Would open {e['app']} with {what}")
                continue
            try:
                pages.open_pages(e["exe"], b.get("profile", ""), b["pages"])
            except OSError as ex:
                self.log(f"Couldn't open {e['app']} with {what}: {ex.strerror or ex}")
                continue
            self.opened[i] = time.time()
            self.log(f"Opening {e['app']} with {what}…")

    def _start_next(self, k, have):
        e, left = self.owed.pop(k)
        try:
            start_app(e["launch"])
        except OSError as ex:
            self.log(f"Couldn't start {e['app']}: {ex.strerror or ex}")
            return
        self.log(f"Starting {e['app']}…" if k not in self.launched else f"Starting another {e['app']} window…")
        self.launched.add(k)
        self.had[k], self.last_start[k] = have, time.time()
        if left > 1:
            self.owed[k] = (e, left - 1)

    def _start_owed(self, live, now):
        """The next window of a program that needs several: once the one started before it has shown up (or
        after NEXT_START seconds without one), and only while a saved window of it is still waiting."""
        for k in list(self.owed):
            e = self.owed[k][0]
            if not any(i not in self.assigned and i not in self.failed and app_key(x) == k
                       for i, x in enumerate(self.entries)):
                self.owed.pop(k)
                continue
            since = now - self.last_start[k]
            have = sum(1 for x in live if entry_matches(e, x))
            if since >= 2 and (have > self.had[k] or since >= self.NEXT_START):
                self._start_next(k, have)

    def _geo_ok(self, i, h):
        state, rect, scr = self.targets[i]
        if state == "max":
            if not user32.IsIconic(h) and not user32.IsZoomed(h):  # filled without maximising (another desktop)
                return all(abs(a - b) <= 3 for a, b in zip(frame_rect(h), scr.work))
            return bool(user32.IsZoomed(h)) and (user32.MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST) or 0) == scr.hmon
        if state == "min":
            return bool(user32.IsIconic(h))
        return all(abs(a - b) <= 2 for a, b in zip(window_rect(h), rect))

    def _desk_ok(self, i, h):
        want = self.desk[i]
        if not want or not self.move_desks:
            return True
        pin = window_pin(h)
        if want == "*":
            return bool(pin)
        if pin == "app":  # you pinned the whole app to every desktop: that stays your call
            return True
        return not pin and window_desktop(h) == want

    def _in_place(self, i, h):
        return self._geo_ok(i, h) and self._desk_ok(i, h)

    def _to_desk(self, i, h):
        why = move_to_desktop(h, self.desk[i])
        if why:  # the window is still placed on its screen - only the desktop didn't work; don't keep trying
            self.desk_note[i] = why
            self.log(f"{self.entries[i]['app']}: {why}")
            self.desk[i] = ""

    def _place(self, i, h):
        e = self.entries[i]
        state, rect, scr = self.targets[i]
        self.tries[i] = self.tries.get(i, 0) + 1
        self.placed_at[i] = time.time()
        geo_ok, desk_ok = self._geo_ok(i, h), self._desk_ok(i, h)
        if geo_ok and desk_ok:
            return
        dname = self.desk_name(i) if self.many_desks else ""
        where = f"{scr.name} ({'full size' if state == 'max' else 'minimised' if state == 'min' else 'x%d y%d' % rect[:2]})" \
            + (f", {dname}" if dname else "")
        if self.dry:
            self.log(f"Would move {e['app']} - {e['title'][:40]} → {where}")
            return
        # A window that belongs on the desktop you're looking at comes here first, so it can be sized properly;
        # one that belongs elsewhere is sized here and then sent off.
        here_first = self.desk[i] in ("*", self.cur_desk)
        if not desk_ok and here_first:
            self._to_desk(i, h)
        if not geo_ok or (not desk_ok and here_first):
            away = bool(_cloak(h))  # on another virtual desktop: activating it would jump you there
            _to_normal(h)
            why = move_window(h, rect)
            if why:
                self.failed[i] = why
                self.log(f"{e['app']}: {why}")
                return
            if state == "max" and away:
                place_visible(h, scr.work)
            elif state == "max":
                user32.ShowWindow(h, SW_MAXIMIZE)
            elif state == "min":
                user32.ShowWindow(h, SW_SHOWMINNOACTIVE)
        if not desk_ok and not here_first and self.desk[i]:
            self._to_desk(i, h)
        if i not in self.said:
            self.said.add(i)
            self.log(f"Placed {e['app']} on {where}")
        elif not geo_ok:
            self.log(f"{e['app']} moved by itself - put back on {where}")

    def _watch(self, i):
        started = app_key(self.entries[i]) in self.launched or i in self.opened
        return self.WATCH_STARTED if started else self.WATCH_OPEN

    def step(self):
        now = time.time()
        self.cur_desk = list_desktops()[1] or self.cur_desk
        live = list_app_windows(self.skip_pids, all_desktops=True)
        by_hwnd = {x.hwnd: x for x in live}
        # A window that is gone, or was a loading screen that has hidden itself: its entry looks again.
        for i, h in list(self.assigned.items()):
            if i in self.done:
                continue
            if not user32.IsWindow(h) or (h not in by_hwnd and now - self.seen_at.get(i, now) > 2):
                self._forget(i)
        taken = set(self.assigned.values())
        # The app's real window has shown up next to the loading screen the entry took first: switch to it.
        for i, h in list(self.assigned.items()):
            e = self.entries[i]
            if i in self.done or i in self.failed or not e.get("cls") or h not in by_hwnd or by_hwnd[h].cls == e["cls"]:
                continue
            real = [x for x in live if x.hwnd not in taken and x.cls == e["cls"] and entry_matches(e, x)]
            if real:
                best = max(real, key=lambda x: self._score(i, x))
                taken.discard(h)
                self._forget(i)
                self._take(i, best.hwnd, now)
                taken.add(best.hwnd)
        self.urls = {}
        order = self.paged + [i for i in range(len(self.entries)) if i not in self.paged]
        for i in order:
            e = self.entries[i]
            if i in self.assigned or i in self.failed:
                continue
            cands = [x for x in live if x.hwnd not in taken and entry_matches(e, x)
                     and (i not in self.paged or self._pages_fit(i, x, now))]
            if cands:
                best = max(cands, key=lambda x: self._score(i, x))
                self._take(i, best.hwnd, now)
                taken.add(best.hwnd)
        if not self.dry:
            for i, h in self.assigned.items():
                if i in self.failed or i in self.done:
                    continue
                if self._in_place(i, h):
                    since = self.ok_since.setdefault(i, now)
                    if now - since >= self.STABLE and now - self.seen_at.get(i, now) >= self._watch(i):
                        self.done.add(i)
                    continue
                self.ok_since.pop(i, None)
                if self.tries.get(i, 0) >= self.MAX_TRIES:
                    self.failed[i] = "keeps moving out of its place"
                    self.log(f"{self.entries[i]['app']}: {self.failed[i]}")
                else:
                    self._place(i, h)
            self._start_owed(live, now)
        pending =[i for i in range(len(self.entries)) if i not in self.assigned and i not in self.failed]
        watching = [i for i in self.assigned if i not in self.failed and i not in self.done]
        late = now - self.t0 > self.TIMEOUT
        if self.dry or late or (not pending and not watching):
            for i in pending:
                self.failed[i] = "its window never showed up" if not self.dry else "not open now"
                if not self.dry:
                    self.log(f"{self.entries[i]['app']}: {self.failed[i]}")
            for i in watching:
                if self.dry or self._in_place(i, self.assigned[i]):
                    self.done.add(i)
                else:
                    self.failed[i] = "didn't stay in its place"
                    self.log(f"{self.entries[i]['app']}: {self.failed[i]}")
            return True
        return False

    def _score(self, i, x):
        """How well an open window fits entry i. Between look-alikes (two terminals with the same title) the one
        already on the entry's desktop and in its spot wins, so they aren't swapped for nothing."""
        s = match_score(self.entries[i], x)
        if self.desk[i] and x.desktop == self.desk[i]:
            s += 1
        state, rect, _scr = self.targets[i]
        if state == x.state and (state != "normal" or all(abs(a - b) <= 2 for a, b in zip(x.rect, rect))):
            s += 0.5
        return s

    def _take(self, i, hwnd, now):
        self.assigned[i] = hwnd
        self.seen_at[i] = now
        self.ok_since.pop(i, None)
        self._place(i, hwnd)

    def _forget(self, i):
        self.assigned.pop(i, None)
        self.ok_since.pop(i, None)
        self.seen_at.pop(i, None)
        self.tries.pop(i, None)

    def status(self, i):
        """(kind, words) for entry i. kind: wait (nothing yet), busy (being worked on), done, warn (in place with a
        but), fail."""
        e = self.entries[i]
        if i in self.failed:
            why = self.failed[i]
            return "fail", why[0].upper() + why[1:]
        dname = self.desk_name(i) if self.many_desks else ""
        if i in self.done:
            if self.dry:
                return "done", "Open - would be placed"
            if i in self.desk_note:
                return "warn", "In place, but " + self.desk_note[i]
            return "done", "In place" + (f" · {dname}" if dname else "")
        if i in self.assigned:
            if self.tries.get(i, 0) > 1:
                return "busy", "Moved by itself - putting it back"
            return "busy", "Placed - checking it stays"
        if i in self.opened:
            return "busy", "Opening its pages…"
        if app_key(e) in self.launched and i not in self.paged:
            return "busy", "Starting…"
        return "wait", "Waiting for its window"

    def summary(self):
        return len(self.done - set(self.failed)), len(self.entries), dict(self.failed)


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
