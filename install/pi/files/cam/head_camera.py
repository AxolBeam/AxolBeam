"""MJPEG passthrough for a single 2ce3:3828 head camera on the Raspberry Pi."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler

from endoscope_protocol import Frames, START_CONTROL, START_VIDEO


def compatible(cfg):
    """Reject other variants before sending any preview messages."""
    for number, endpoints in ((0, {2, 0x82}), (1, {1, 0x81})):
        try:
            interface = cfg[number, number]
        except KeyError:
            return False
        if (interface.bInterfaceClass, interface.bInterfaceSubClass,
                interface.bInterfaceProtocol, interface.bNumEndpoints) != (255, 240, number, 2):
            return False
        if {ep.bEndpointAddress for ep in interface
                if ep.bmAttributes & 3 == 2 and ep.wMaxPacketSize == 512} != endpoints:
            return False
    return True


def capture(publish, stop):
    import usb.core
    import usb.util

    devices = list(usb.core.find(find_all=True, idVendor=0x2CE3, idProduct=0x3828))
    if len(devices) != 1:
        raise OSError("Expected one USB head camera")
    dev = devices[0]
    streaming = False
    try:
        if not compatible(dev.get_active_configuration()):
            raise OSError("Unsupported head camera interface")
        for number in (0, 1):
            usb.util.claim_interface(dev, number)
        try:
            dev.read(0x82, 512, timeout=120)
        except usb.core.USBTimeoutError:
            pass
        dev.set_interface_altsetting(1, 0)
        dev.set_interface_altsetting(1, 1)
        streaming = True
        for endpoint in (0x81, 1, 2):
            dev.clear_halt(endpoint)
        for endpoint, message in ((2, START_CONTROL), (1, START_VIDEO)):
            if dev.write(endpoint, message, timeout=900) != len(message):
                raise OSError("Incomplete head camera request")
            time.sleep(.06)
        frames = Frames()
        last = time.monotonic()
        while not stop.is_set():
            jpeg = frames.add(bytes(dev.read(0x81, 1024, timeout=1000)))
            if jpeg is not None:
                publish(jpeg)
                last = time.monotonic()
            elif time.monotonic() - last > 3:
                raise TimeoutError("No complete JPEG")
    finally:
        try:
            if streaming:
                dev.set_interface_altsetting(1, 0)
        finally:
            usb.util.dispose_resources(dev)


class Camera:
    """One reader for all clients. Never queue old frames behind a slow client."""
    def __init__(self):
        self.ready = threading.Condition()
        self.stop = threading.Event()
        self.sequence = 0
        self.jpeg = None

    def publish(self, jpeg):
        with self.ready:
            self.jpeg = jpeg
            self.sequence += 1
            self.ready.notify_all()

    def run(self):
        while not self.stop.is_set():
            try:
                capture(self.publish, self.stop)
            except OSError as exc:
                self.publish(None)
                print(f"Head camera: {exc}", flush=True)
                self.stop.wait(2)

    def next_frame(self, previous, timeout=4):
        with self.ready:
            if not self.ready.wait_for(lambda: self.sequence != previous and self.jpeg is not None, timeout):
                return previous, None
            return self.sequence, self.jpeg


cam = Camera()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.connection.settimeout(5)
        if self.path == "/status":
            body = json.dumps({"connected": cam.jpeg is not None, "frames": cam.sequence}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path != "/stream":
            self.send_error(404)
            return
        seq, jpeg = cam.next_frame(0)
        if jpeg is None:
            self.send_error(503)
            return
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            while jpeg is not None:
                header = f"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n\r\n"
                self.wfile.write(header.encode("ascii") + jpeg + b"\r\n")
                seq, jpeg = cam.next_frame(seq)
        except OSError:
            pass  # The preview closed or the connection timed out.
