"""Use the Windows camera's own ranges, independent of the video decoder."""
from __future__ import annotations

import ctypes as ct
import sys
import uuid
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass


@dataclass(frozen=True)
class Control:
    low: int
    high: int
    step: int
    default: int
    supports_auto: bool
    value: int
    automatic: bool


# DirectShow IAMCameraControl and IAMVideoProcAmp share GetRange, Set, Get.
CAMERA = "C6E13370-30AC-11D0-A18C-00A0C9118956"
VIDEO = "C6E13360-30AC-11D0-A18C-00A0C9118956"
PROPERTIES = {CAMERA: {"exposure": 4, "focus": 6},
              VIDEO: {"usb_brightness": 0, "usb_contrast": 1, "white_balance": 7}}
AUTO, MANUAL = 1, 2
Ptr, Long = ct.c_void_p, ct.c_long


def _guid(text):
    return (ct.c_ubyte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def _call(obj, slot, *args):
    table = ct.cast(obj, ct.POINTER(ct.POINTER(Ptr))).contents
    fn = ct.WINFUNCTYPE(Long, Ptr, *(type(a) for a in args))(table[slot])
    return fn(obj, *args)


@contextmanager
def _interface(obj, slot, *args):
    result = Ptr()
    if _call(obj, slot, *args, ct.pointer(result)) < 0 or not result:
        yield None
        return
    try:
        yield result
    finally:
        _call(result, 2)  # IUnknown.Release


def _name(moniker):
    bag_id = _guid("55272A00-42CB-11CE-8135-00AA004BB851")
    with _interface(moniker, 9, Ptr(), Ptr(), ct.pointer(bag_id)) as bag:
        if not bag:
            return ""
        variant = (ct.c_uint64 * 3)()
        try:
            if _call(bag, 3, ct.c_wchar_p("FriendlyName"), ct.pointer(variant), Ptr()) >= 0:
                if variant[0] & 0xffff == 8 and variant[1]:  # VT_BSTR
                    return ct.wstring_at(variant[1])
        finally:
            ct.windll.oleaut32.VariantClear(ct.byref(variant))
    return ""


@contextmanager
def _device(name, index):
    ole = ct.windll.ole32
    hr = ole.CoInitializeEx(None, 2)
    if hr < 0 and hr != -2147417850:  # an existing MTA is fine too
        raise OSError(hr)
    with ExitStack() as stack:
        if hr >= 0:
            stack.callback(ole.CoUninitialize)
        enum = Ptr()
        cls = _guid("62BE5D10-60EB-11D0-BD3B-00A0C911CE86")
        iid = _guid("29840822-5B84-11D0-BD3B-00A0C911CE86")
        if ole.CoCreateInstance(ct.byref(cls), None, 1, ct.byref(iid), ct.byref(enum)) < 0:
            raise OSError("DirectShow")
        stack.callback(_call, enum, 2)
        cat = _guid("860BB310-5D01-11D0-BD3B-00A0C911CE86")
        devices = Ptr()
        if _call(enum, 3, ct.pointer(cat), ct.pointer(devices), Long(0)) == 0 and devices:
            stack.callback(_call, devices, 2)
            moniker = Ptr()
            while _call(devices, 3, Long(1), ct.pointer(moniker), Ptr()) == 0:
                try:
                    if _name(moniker) != name:
                        continue
                    if index:
                        index -= 1
                        continue
                    base = _guid("56A86895-0AD4-11CE-B03A-0020AF0BA770")
                    with _interface(moniker, 8, Ptr(), Ptr(), ct.pointer(base)) as camera:
                        yield camera
                    return
                finally:
                    _call(moniker, 2)
        yield None


def adjust(source: str, changes=None) -> dict[str, Control]:
    """Only touch explicitly requested properties. None requests automatic mode."""
    if sys.platform != "win32" or not source.startswith("dshow:"):
        return {}
    from .live import _dshow_slot
    result = {}
    with _device(*_dshow_slot(source[6:].partition("@")[0])) as device:
        if not device:
            return {}
        for iid, props in PROPERTIES.items():
            with _interface(device, 0, ct.pointer(_guid(iid))) as ctrl:
                if not ctrl:
                    continue
                for key, prop in props.items():
                    args = [Long() for _ in range(5)]
                    if _call(ctrl, 3, Long(prop), *(ct.pointer(v) for v in args)) < 0:
                        continue
                    lo, hi, step, default, flags = (v.value for v in args)
                    if hi <= lo or step <= 0 or not flags & MANUAL:
                        continue
                    if changes and key in changes:
                        value = changes[key]
                        if value is None and flags & AUTO:
                            _call(ctrl, 4, Long(prop), Long(default), Long(AUTO))
                        elif isinstance(value, int) and lo <= value <= hi:
                            _call(ctrl, 4, Long(prop), Long(value), Long(MANUAL))
                    value, mode = Long(), Long()
                    if _call(ctrl, 5, Long(prop), ct.pointer(value), ct.pointer(mode)) >= 0:
                        result[key] = Control(lo, hi, step, default, bool(flags & AUTO),
                                              value.value, bool(mode.value & AUTO))
    return result
