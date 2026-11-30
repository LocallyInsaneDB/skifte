"""Haptics - a tap in a haptic mouse (the MX Master 4) when Skifte switches with the mouse gesture, the way Logi
Options+ taps it when the gesture switches virtual desktops.

Two ways to the motor, best first:
1. Logitech's own HID++ protocol, the one Options+ talks: the mouse's haptic feature (0x19B0) plays one of its
   built-in waveforms (sharp collision, damp collision...) at the haptic intensity set in Options+. This is the
   full-strength tap. Skifte only ever asks which slot the feature is in and says "play waveform N" - it changes no
   setting on the mouse, and Options+ keeps working alongside (each program's messages carry its own id).
2. If that isn't there: the standard Windows haptic-mouse channel (HID SimpleHapticsController, usage page 0x0E -
   what Windows 11's own haptics use). It works anywhere, but it's capped softer.
Writes are plain WriteFile calls (about a millisecond). Never HidD_SetOutputReport: over Bluetooth LE it hangs
for five seconds and leaves the mouse not answering for a while.
"""
import ctypes
import threading
import time
from ctypes import wintypes as w

_setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
_hid = ctypes.WinDLL("hid")
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Tap strength 1-4 (Light, Medium, Strong, Max) as the mouse's own waveforms, softest to hardest.
HIDPP_WAVES = {1: 6, 2: 3, 3: 1, 4: 0}  # subtle collision, damp collision, sharp state change, sharp collision
HIDPP_HAPTIC = 0x19B0
SWID = 0x0A  # Skifte's id on HID++ messages (Options+ uses its own)
# the standard channel: the Windows waveform for a tap, and its own intensity steps
WAVEFORMS = {"hover": 0x1008, "collide": 0x1012, "align": 0x1013, "step": 0x1014, "grow": 0x1015, "press": 0x1006,
             "release": 0x1007, "success": 0x1009, "error": 0x100A, "click": 0x1003}
PAGE_HAPTICS, PAGE_ORDINAL = 0x0E, 0x0A
U_SIMPLE_CONTROLLER, U_WAVEFORM_LIST = 0x01, 0x10
U_MANUAL_TRIGGER, U_INTENSITY, U_REPEAT, U_RETRIGGER, U_CUTOFF = 0x21, 0x23, 0x24, 0x25, 0x28
HIDP_OUTPUT, HIDP_FEATURE = 1, 2
HIDP_STATUS_SUCCESS = 0x00110000
INVALID = w.HANDLE(-1).value
GENERIC_RW, SHARE_RW, OPEN_EXISTING, FILE_FLAG_OVERLAPPED = 0x80000000 | 0x40000000, 3, 3, 0x40000000


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", w.DWORD), ("Data2", w.WORD), ("Data3", w.WORD), ("Data4", ctypes.c_ubyte * 8)]


class _IFACE(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("InterfaceClassGuid", _GUID), ("Flags", w.DWORD), ("Reserved", ctypes.c_void_p)]


class _ATTRS(ctypes.Structure):
    _fields_ = [("Size", w.ULONG), ("VendorID", w.USHORT), ("ProductID", w.USHORT), ("VersionNumber", w.USHORT)]


class _CAPS(ctypes.Structure):
    _fields_ = [("Usage", w.USHORT), ("UsagePage", w.USHORT), ("InputReportByteLength", w.USHORT),
                ("OutputReportByteLength", w.USHORT), ("FeatureReportByteLength", w.USHORT),
                ("Reserved", w.USHORT * 17), ("NumberLinkCollectionNodes", w.USHORT),
                ("NumberInputButtonCaps", w.USHORT), ("NumberInputValueCaps", w.USHORT),
                ("NumberInputDataIndices", w.USHORT), ("NumberOutputButtonCaps", w.USHORT),
                ("NumberOutputValueCaps", w.USHORT), ("NumberOutputDataIndices", w.USHORT),
                ("NumberFeatureButtonCaps", w.USHORT), ("NumberFeatureValueCaps", w.USHORT),
                ("NumberFeatureDataIndices", w.USHORT)]


class _VALUE_CAPS(ctypes.Structure):
    _fields_ = [("UsagePage", w.USHORT), ("ReportID", ctypes.c_ubyte), ("IsAlias", ctypes.c_ubyte),
                ("BitField", w.USHORT), ("LinkCollection", w.USHORT), ("LinkUsage", w.USHORT),
                ("LinkUsagePage", w.USHORT), ("IsRange", ctypes.c_ubyte), ("IsStringRange", ctypes.c_ubyte),
                ("IsDesignatorRange", ctypes.c_ubyte), ("IsAbsolute", ctypes.c_ubyte), ("HasNull", ctypes.c_ubyte),
                ("Reserved", ctypes.c_ubyte), ("BitSize", w.USHORT), ("ReportCount", w.USHORT),
                ("Reserved2", w.USHORT * 5), ("UnitsExp", w.ULONG), ("Units", w.ULONG), ("LogicalMin", w.LONG),
                ("LogicalMax", w.LONG), ("PhysicalMin", w.LONG), ("PhysicalMax", w.LONG),
                ("UsageMin", w.USHORT), ("UsageMax", w.USHORT), ("Rest", w.USHORT * 6)]


class _OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p), ("Offset", w.DWORD),
                ("OffsetHigh", w.DWORD), ("hEvent", w.HANDLE)]


_setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
_setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(_GUID), w.LPCWSTR, w.HWND, w.DWORD]
_setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_GUID), w.DWORD,
                                                  ctypes.POINTER(_IFACE)]
_setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_IFACE), ctypes.c_void_p,
                                                       w.DWORD, ctypes.POINTER(w.DWORD), ctypes.c_void_p]
_setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
_k32.CreateFileW.restype = w.HANDLE
_k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
_k32.CloseHandle.argtypes = [w.HANDLE]
_k32.CreateEventW.restype = w.HANDLE
_k32.CreateEventW.argtypes = [ctypes.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR]
_k32.ReadFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.c_void_p]
_k32.WriteFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD), ctypes.c_void_p]
_k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
_k32.GetOverlappedResult.argtypes = [w.HANDLE, ctypes.POINTER(_OVERLAPPED), ctypes.POINTER(w.DWORD), w.BOOL]
_k32.CancelIo.argtypes = [w.HANDLE]
_hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(_GUID)]
_hid.HidD_GetAttributes.argtypes = [w.HANDLE, ctypes.POINTER(_ATTRS)]
_hid.HidD_GetPreparsedData.argtypes = [w.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
_hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
_hid.HidD_GetFeature.argtypes = [w.HANDLE, ctypes.c_void_p, w.ULONG]
_hid.HidD_GetProductString.argtypes = [w.HANDLE, ctypes.c_void_p, w.ULONG]
_hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CAPS)]
_hid.HidP_GetValueCaps.argtypes = [ctypes.c_int, ctypes.POINTER(_VALUE_CAPS), ctypes.POINTER(w.USHORT), ctypes.c_void_p]
_hid.HidP_GetUsageValue.argtypes = [ctypes.c_int, w.USHORT, w.USHORT, w.USHORT, ctypes.POINTER(w.ULONG),
                                    ctypes.c_void_p, ctypes.c_void_p, w.ULONG]
_hid.HidP_GetUsageValue.restype = ctypes.c_long
_hid.HidP_SetUsageValue.argtypes = [ctypes.c_int, w.USHORT, w.USHORT, w.USHORT, w.ULONG, ctypes.c_void_p,
                                    ctypes.c_void_p, w.ULONG]
_hid.HidP_SetUsageValue.restype = ctypes.c_long


def _collections():
    """(path, vendor id, caps) for every HID top-level collection - looked at without opening it for I/O."""
    g = _GUID()
    _hid.HidD_GetHidGuid(ctypes.byref(g))
    info = _setupapi.SetupDiGetClassDevsW(ctypes.byref(g), None, None, 0x12)  # present, device interfaces
    out, i = [], 0
    try:
        while True:
            d = _IFACE()
            d.cbSize = ctypes.sizeof(d)
            if not _setupapi.SetupDiEnumDeviceInterfaces(info, None, ctypes.byref(g), i, ctypes.byref(d)):
                break
            i += 1
            need = w.DWORD()
            _setupapi.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(d), None, 0, ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(need.value)
            ctypes.cast(buf, ctypes.POINTER(w.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if not _setupapi.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(d), buf, need, None, None):
                continue
            path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
            h = _k32.CreateFileW(path, 0, SHARE_RW, None, OPEN_EXISTING, 0, None)  # no access: just look
            if not h or h == INVALID:
                continue
            try:
                pp = ctypes.c_void_p()
                if not _hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
                    continue
                caps = _CAPS()
                _hid.HidP_GetCaps(pp, ctypes.byref(caps))
                _hid.HidD_FreePreparsedData(pp)
                a = _ATTRS()
                a.Size = ctypes.sizeof(a)
                _hid.HidD_GetAttributes(h, ctypes.byref(a))
                out.append((path, a.VendorID, caps))
            finally:
                _k32.CloseHandle(h)
    finally:
        _setupapi.SetupDiDestroyDeviceInfoList(info)
    return out


class _HidPP:
    """Logitech's HID++ 2.0 on the mouse's vendor collection (long 20-byte reports, device index 0xFF)."""

    def __init__(self, path):
        self.h = _k32.CreateFileW(path, GENERIC_RW, SHARE_RW, None, OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
        if not self.h or self.h == INVALID:
            self.h = None
            raise OSError("couldn't open the mouse's Logitech channel")
        self.ev = _k32.CreateEventW(None, True, False, None)
        self.index = 0

    def close(self):
        if self.h:
            _k32.CancelIo(self.h)
            _k32.CloseHandle(self.h)
        if self.ev:
            _k32.CloseHandle(self.ev)
        self.h = self.ev = None

    def _io(self, fn, buf, timeout_ms):
        ov = _OVERLAPPED()
        ov.hEvent = self.ev
        fn(self.h, buf, 20, None, ctypes.byref(ov))
        if _k32.WaitForSingleObject(self.ev, timeout_ms) != 0:
            _k32.CancelIo(self.h)
            return 0
        n = w.DWORD()
        _k32.GetOverlappedResult(self.h, ctypes.byref(ov), ctypes.byref(n), False)
        return n.value

    def ask(self, index, function, params=b"", timeout=0.6):
        """One request and its answer's payload (None if none came, b"" + error code if it was refused)."""
        head = (function << 4) | SWID
        rep = (ctypes.c_ubyte * 20)(0x11, 0xFF, index, head, *params)
        if self._io(_k32.WriteFile, rep, 1000) != 20:
            return None
        end = time.time() + timeout
        while time.time() < end:
            buf = (ctypes.c_ubyte * 20)()
            n = self._io(_k32.ReadFile, buf, max(1, int((end - time.time()) * 1000)))
            if n < 5 or buf[0] != 0x11:
                continue
            if buf[2] == index and buf[3] == head:
                return bytes(buf[4:n])
            if buf[2] == 0xFF and buf[3] == index and buf[4] == head:  # refused
                return None
        return None

    def find_haptics(self):
        r = self.ask(0x00, 0, bytes([HIDPP_HAPTIC >> 8, HIDPP_HAPTIC & 0xFF]))  # IRoot.getFeature
        self.index = r[0] if r else 0
        return bool(self.index)

    def play(self, wave):
        return self.ask(self.index, 4, bytes([wave]), timeout=0.4) is not None


class Haptics:
    """The haptic mouse, opened when it's first needed and again if it went away (switched off, reconnected)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pp_dev = None      # HID++ channel (preferred)
        self.h = self.pp = self.caps = None  # the standard Windows haptics channel (fallback)
        self.ordinals, self.out_caps = {}, {}
        self.status = "not looked for yet"

    # ---- opening ----
    def _close(self):
        if self.pp_dev:
            self.pp_dev.close()
        if self.pp:
            _hid.HidD_FreePreparsedData(self.pp)
        if self.h:
            _k32.CloseHandle(self.h)
        self.pp_dev = None
        self.h = self.pp = self.caps = None
        self.ordinals, self.out_caps = {}, {}

    def _open(self):
        self._close()
        cols = _collections()
        for path, vid, caps in cols:  # Logitech's own channel first
            if vid == 0x046D and caps.UsagePage >= 0xFF00 and caps.OutputReportByteLength == 20:
                try:
                    dev = _HidPP(path)
                except OSError:
                    continue
                if dev.find_haptics():
                    self.pp_dev = dev
                    self.status = "ready (Logitech haptics, at the intensity set in Logi Options+)"
                    return True
                dev.close()
        for path, vid, caps in sorted(cols, key=lambda c: c[1] != 0x046D):  # then the standard channel
            if caps.UsagePage == PAGE_HAPTICS and caps.Usage == U_SIMPLE_CONTROLLER and caps.OutputReportByteLength:
                if self._open_standard(path):
                    self.status = "ready (Windows haptics channel - softer than Logi's)"
                    return True
        self.status = "no haptic mouse found - is the MX Master 4 on, with its latest firmware?"
        return False

    def _open_standard(self, path):
        h = _k32.CreateFileW(path, GENERIC_RW, SHARE_RW, None, OPEN_EXISTING, 0, None)
        if not h or h == INVALID:
            return False
        pp = ctypes.c_void_p()
        if not _hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
            _k32.CloseHandle(h)
            return False
        caps = _CAPS()
        _hid.HidP_GetCaps(pp, ctypes.byref(caps))
        self.h, self.pp, self.caps = h, pp, caps
        self._read_waveforms()
        for c in self._value_caps(HIDP_OUTPUT, caps.NumberOutputValueCaps):
            if c.UsagePage == PAGE_HAPTICS:
                self.out_caps[c.UsageMin] = c
        if self.ordinals and U_MANUAL_TRIGGER in self.out_caps:
            return True
        self._close()
        return False

    def _value_caps(self, kind, n):
        arr = (_VALUE_CAPS * max(1, n))()
        cnt = w.USHORT(n)
        _hid.HidP_GetValueCaps(kind, arr, ctypes.byref(cnt), self.pp)
        return list(arr[:cnt.value])

    def _read_waveforms(self):
        """GET_FEATURE: which waveform each ordinal plays."""
        n = self.caps.FeatureReportByteLength
        lists = [c for c in self._value_caps(HIDP_FEATURE, self.caps.NumberFeatureValueCaps)
                 if c.UsagePage == PAGE_ORDINAL and c.LinkUsagePage == PAGE_HAPTICS and c.LinkUsage == U_WAVEFORM_LIST]
        for c in lists:
            rep = (ctypes.c_ubyte * n)()
            rep[0] = c.ReportID
            if not _hid.HidD_GetFeature(self.h, rep, n):
                continue
            for u in range(c.UsageMin, (c.UsageMax if c.IsRange else c.UsageMin) + 1):
                v = w.ULONG()
                if _hid.HidP_GetUsageValue(HIDP_FEATURE, c.UsagePage, c.LinkCollection, u, ctypes.byref(v), self.pp,
                                           rep, n) & 0xFFFFFFFF == HIDP_STATUS_SUCCESS:
                    self.ordinals.setdefault(v.value, u)

    # ---- tapping ----
    def _standard_report(self, ordinal, level):
        n = self.caps.OutputReportByteLength
        trig = self.out_caps[U_MANUAL_TRIGGER]
        rep = (ctypes.c_ubyte * n)()
        rep[0] = trig.ReportID
        values = {U_MANUAL_TRIGGER: ordinal}
        if U_INTENSITY in self.out_caps:
            c = self.out_caps[U_INTENSITY]
            values[U_INTENSITY] = round(c.LogicalMin + (c.LogicalMax - c.LogicalMin) * level / 4)
        if U_REPEAT in self.out_caps:
            values[U_REPEAT] = 0
        if U_RETRIGGER in self.out_caps:
            values[U_RETRIGGER] = self.out_caps[U_RETRIGGER].LogicalMin
        if U_CUTOFF in self.out_caps:
            values[U_CUTOFF] = self.out_caps[U_CUTOFF].LogicalMax
        for usage, val in values.items():
            c = self.out_caps[usage]
            _hid.HidP_SetUsageValue(HIDP_OUTPUT, PAGE_HAPTICS, c.LinkCollection, usage, val, self.pp, rep, n)
        return rep, n

    def _send(self, level):
        if not (self.pp_dev or self.h) and not self._open():
            return False
        if self.pp_dev:
            return self.pp_dev.play(HIDPP_WAVES.get(level, 0))
        ordinal = self.ordinals.get(WAVEFORMS["step"]) or min(self.ordinals.values())
        rep, n = self._standard_report(ordinal, level)
        done = w.DWORD()
        return bool(_k32.WriteFile(self.h, rep, n, ctypes.byref(done), None)) and done.value == n

    def tap(self, level=4):
        """One tap, level 1 (light) - 4 (max). True if the mouse took it. Looks for the mouse again once if it
        went away (reconnected, switched off and on)."""
        level = max(1, min(4, int(level)))
        with self.lock:
            try:
                if self._send(level):
                    return True
                self._close()
                ok = self._send(level)
                if not ok:
                    self.status = "the haptic mouse didn't take the tap"
                return ok
            except OSError as ex:
                self.status = f"haptics: {ex}"
                self._close()
                return False

    def tap_soon(self, level=4, done=None):
        """tap() without holding up the caller (the switch animation starts right away)."""
        def run():
            ok = self.tap(level)
            if done:
                done(ok)
        threading.Thread(target=run, name="skifte-haptics", daemon=True).start()

    def warm(self):
        """Find and open the mouse ahead of time (in the background), so the first tap isn't late."""
        def run():
            with self.lock:
                if not (self.pp_dev or self.h):
                    try:
                        self._open()
                    except OSError as ex:
                        self.status = f"haptics: {ex}"
        threading.Thread(target=run, name="skifte-haptics-open", daemon=True).start()


if __name__ == "__main__":  # python skifte_haptics.py [1-4]: one tap, to feel it
    import sys
    hp = Haptics()
    print("tap:", hp.tap(int(sys.argv[1]) if len(sys.argv) > 1 else 4), "-", hp.status)
