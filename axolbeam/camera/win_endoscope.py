""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import re
import sys
import time
from uuid import UUID


WINDOWS = sys.platform == "win32"

# GUID_DEVINTERFACE_WINUSB and DEVPKEY_Device_InstanceId from the Windows SDK.
_WINUSB = UUID("dee824ef-729b-4a0e-9c14-b7117d33a817").bytes_le
_INSTANCE = UUID("78c34fc8-104a-4aca-9ea4-524d52996e57").bytes_le + (256).to_bytes(4, "little")
_CAMERA = re.compile(r"USB\\VID_2CE3&PID_3828&MI_(00|01)\\", re.I)


def _system(name):
    return ct.WinDLL(name, use_last_error=True, winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32


def connected():
    if not WINDOWS:
        return 0
    cm = _system("cfgmgr32.dll")
    length = wt.ULONG()
    flags = 0x101  # CM_GETIDLIST_FILTER_ENUMERATOR | CM_GETIDLIST_FILTER_PRESENT
    if cm.CM_Get_Device_ID_List_SizeW(ct.byref(length), "USB", flags) or length.value < 2:
        return 0
    ids = ct.create_unicode_buffer(length.value)
    if cm.CM_Get_Device_ID_ListW("USB", ids, length, flags):
        return 0
    return sum(i.upper().startswith("USB\\VID_2CE3&PID_3828\\") for i in ids[:].split("\0"))


def interfaces():
    """Enumerate present interfaces without opening a device. Group by USB parent, never by order."""
    if not WINDOWS:
        return
    cm = _system("cfgmgr32.dll")
    guid = ct.create_string_buffer(_WINUSB)
    prop = ct.create_string_buffer(_INSTANCE)
    length = wt.ULONG()
    if cm.CM_Get_Device_Interface_List_SizeW(ct.byref(length), guid, None, 0) or length.value < 2:
        return
    names = ct.create_unicode_buffer(length.value)
    if cm.CM_Get_Device_Interface_ListW(guid, None, names, length, 0):
        return
    for name in names[:].split("\0"):
        if not name:
            continue
        instance = ct.create_unicode_buffer(256)
        size, kind = wt.ULONG(ct.sizeof(instance)), wt.ULONG()
        if cm.CM_Get_Device_Interface_PropertyW(name, prop, ct.byref(kind), instance, ct.byref(size), 0):
            continue
        match = _CAMERA.match(instance.value)
        if not match:
            continue
        node, parent = wt.ULONG(), wt.ULONG()
        if cm.CM_Locate_DevNodeW(ct.byref(node), instance, 0) or cm.CM_Get_Parent(ct.byref(parent), node, 0):
            continue
        yield parent.value, match[1], name


def pairs(rows):
    by_device = {}
    for parent, interface, path in rows:
        by_device.setdefault(parent, {})[interface] = path
    return [(v["00"], v["01"]) for v in by_device.values() if "00" in v and "01" in v]


def present():
    return bool(pairs(interfaces()))


class Frames:
    """A transfer has a 12-byte header. The LE length excludes the first 5 bytes.
    Byte 5 identifies the frame. Only complete JPEGs of the same frame are passed on.
    """
    def __init__(self):
        self.data = bytearray()
        self.index = None

    def add(self, packet: bytes) -> bytes | None:
        if (len(packet) <= 12 or not packet.startswith(b"\xaa\xbb\x07")
                or int.from_bytes(packet[3:5], "little") != len(packet) - 5):
            self.data.clear()
            return None
        payload = packet[12:]
        if payload.startswith(b"\xff\xd8"):
            self.index = packet[5]
            self.data.clear()
        elif not self.data or self.index != packet[5]:
            self.data.clear()
            return None
        self.data.extend(payload)
        if len(self.data) > 4 * 1024 * 1024:
            self.data.clear()
        elif self.data.endswith(b"\xff\xd9"):
            jpg = bytes(self.data)
            self.data.clear()
            return jpg
        return None


class _Pipe(ct.Structure):
    _fields_ = [("kind", wt.ULONG), ("address", ct.c_ubyte), ("size", wt.USHORT), ("interval", ct.c_ubyte)]


def _check(ok):
    if not ok:
        raise ct.WinError(ct.get_last_error())


@contextmanager
def _interface(usb, path, number):
    kernel = _system("kernel32.dll")
    kernel.CreateFileW.restype = wt.HANDLE
    # WinUSB requires FILE_FLAG_OVERLAPPED even for synchronous pipe transfers.
    file = wt.HANDLE(kernel.CreateFileW(path, 0xc0000000, 3, None, 3, 0x40000000, None))
    _check(file.value != wt.HANDLE(-1).value)
    h = wt.HANDLE()
    try:
        _check(usb.WinUsb_Initialize(file, ct.byref(h)))
        try:
            # Refuse other camera variants before issuing any stream commands.
            desc = (ct.c_ubyte * 9)()
            _check(usb.WinUsb_QueryInterfaceSettings(h, number, ct.byref(desc)))
            if list(desc[2:8]) != [number, number, 2, 255, 240, number]:
                raise OSError("USB MJPEG: interface")
            addresses = set()
            for n in range(2):
                pipe = _Pipe()
                _check(usb.WinUsb_QueryPipe(h, number, n, ct.byref(pipe)))
                if pipe.kind == 2 and pipe.size == 512:  # bulk
                    addresses.add(pipe.address)
            if addresses != ({0x02, 0x82} if number == 0 else {0x01, 0x81}):
                raise OSError("USB MJPEG: endpoints")
            yield h
        finally:
            usb.WinUsb_Free(h)
    finally:
        kernel.CloseHandle(file)


def _timeout(usb, handle, endpoint, ms):
    duration = wt.ULONG(ms)
    _check(usb.WinUsb_SetPipePolicy(handle, endpoint, 3, ct.sizeof(duration), ct.byref(duration)))


def _start(usb, control, video, stop):
    # Drain a pending status report. No pending report is normal (ERROR_SEM_TIMEOUT).
    _timeout(usb, control, 0x82, 120)
    count = wt.ULONG()
    if not usb.WinUsb_ReadPipe(control, 0x82, ct.create_string_buffer(512), 512, ct.byref(count), None):
        _check(ct.get_last_error() == 121)
    if stop.is_set():
        return
    _check(usb.WinUsb_SetCurrentAlternateSetting(video, 0))
    _check(usb.WinUsb_SetCurrentAlternateSetting(video, 1))
    for handle, ep in ((video, 0x81), (video, 1), (control, 2)):
        _check(usb.WinUsb_ResetPipe(handle, ep))
        _timeout(usb, handle, ep, 900)
    # Fixed volatile preview handshake, observed on endpoints 02 and 01.
    for handle, ep, payload in ((control, 2, bytes.fromhex("ff 55 ff 55 ee 10")),
                                (video, 1, bytes.fromhex("bb aa 05 00 00"))):
        if stop.is_set():
            return
        _check(usb.WinUsb_WritePipe(handle, ep, payload, len(payload), ct.byref(count), None))
        if count.value != len(payload):
            raise OSError("USB MJPEG: short transfer")
        if stop.wait(.06):
            return


def capture(stop, deliver):
    """Run on the shared Feed thread. Release both handles on stop, unplug or timeout."""
    devices = pairs(interfaces())
    if len(devices) != 1 or connected() > 1:
        raise OSError("USB MJPEG: " + str(len(devices)))
    usb = _system("winusb.dll")
    control_path, video_path = devices[0]
    with _interface(usb, control_path, 0) as control, _interface(usb, video_path, 1) as video:
        try:
            _start(usb, control, video, stop)
            buf = ct.create_string_buffer(1024)
            count = wt.ULONG()
            frames = Frames()
            last = time.monotonic()
            while not stop.is_set():
                _check(usb.WinUsb_ReadPipe(video, 0x81, buf, len(buf), ct.byref(count), None))
                jpg = frames.add(buf[:count.value])
                if jpg is not None:
                    if not stop.is_set():
                        deliver(jpg)
                    last = time.monotonic()
                elif time.monotonic() - last > 3:
                    raise TimeoutError("USB MJPEG")
        finally:
            usb.WinUsb_SetCurrentAlternateSetting(video, 0)
