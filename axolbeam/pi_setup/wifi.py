"""Refresh the Windows WLAN cache without changing the connected network."""
import ctypes as ct
import sys


class _Interface(ct.Structure):
    _fields_ = [("guid", ct.c_ubyte * 16), ("description", ct.c_wchar * 256),
                ("state", ct.c_uint32)]


class _Interfaces(ct.Structure):
    _fields_ = [("count", ct.c_uint32), ("index", ct.c_uint32), ("items", _Interface * 1)]


def request_scan() -> str:
    """Queue an asynchronous scan on each adapter. No profile or password access."""
    if sys.platform != "win32":
        return "unavailable"
    try:
        api = ct.windll.wlanapi
        handle, version = ct.c_void_p(), ct.c_uint32()
        if api.WlanOpenHandle(2, None, ct.byref(version), ct.byref(handle)):
            return "unavailable"
        try:
            data = ct.POINTER(_Interfaces)()
            if api.WlanEnumInterfaces(handle, None, ct.byref(data)):
                return "unavailable"
            try:
                items = ct.cast(data.contents.items, ct.POINTER(_Interface))
                codes = [api.WlanScan(handle, ct.byref(items[i].guid), None, None, None)
                         for i in range(data.contents.count)]
                return "" if 0 in codes else "location" if 5 in codes else "unavailable"
            finally:
                api.WlanFreeMemory(data)
        finally:
            api.WlanCloseHandle(handle, None)
    except (AttributeError, OSError):
        return "unavailable"
