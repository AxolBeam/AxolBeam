import importlib.util
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from axolbeam.camera import endoscope_protocol as protocol
from axolbeam.camera import win_endoscope
from axolbeam.pi_setup import provision


def load_reader():
    path = Path(provision.ROOT, "install/pi/files/cam/head_camera.py")
    spec = importlib.util.spec_from_file_location("head_camera", path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, endoscope_protocol=protocol):
        spec.loader.exec_module(module)
    return module


class HeadCamera(unittest.TestCase):
    def test_setup_archive_contains_reader_without_external_driver(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "pi.tar.gz")
            provision.build_bundle(str(path))
            with tarfile.open(path) as archive:
                self.assertEqual(set(archive.getnames()), set(provision.bundle_files()))
                self.assertIn("install/pi/files/cam/head_camera.py", archive.getnames())
                self.assertIn("axolbeam/camera/endoscope_protocol.py", archive.getnames())
                self.assertNotIn("install/pi/files/cam/endoskop.py", archive.getnames())
                self.assertNotIn(b"\r", archive.extractfile("install/pi/cameras.sh").read())
            optional = Path(tmp, "driver.py")
            optional.write_text("# optional")
            provision.build_bundle(str(path), endoskop=str(optional))
            with tarfile.open(path) as archive:
                self.assertEqual(archive.extractfile("install/pi/files/cam/endoskop.py").read(), b"# optional")

    def test_only_exact_camera_interfaces(self):
        class Interface(list):
            bInterfaceClass, bInterfaceSubClass, bNumEndpoints = 255, 240, 2

        module = load_reader()
        cfg = {}
        for i in [0, 1]:
            interface = Interface(SimpleNamespace(bEndpointAddress=addr, bmAttributes=2, wMaxPacketSize=512)
                                  for addr in [2-i, 130-i])
            interface.bInterfaceProtocol = i
            cfg[i, i] = interface
        self.assertTrue(module.compatible(cfg))
        cfg[1, 1][0].wMaxPacketSize = 64
        self.assertFalse(module.compatible(cfg))
        self.assertFalse(module.compatible({}))

    def test_usb_frames_and_multiple_clients(self):
        def packet(idx, data):
            return (b"\xaa\xbb\x07" + (len(data)+7).to_bytes(2, "little")
                    + bytes([idx]) + bytes(6) + data)

        self.assertIs(win_endoscope.Frames, protocol.Frames)
        frames = protocol.Frames()
        start, end = b"\xff\xd8abc", b"xyz\xff\xd9"
        self.assertIsNone(frames.add(packet(3, start)))
        self.assertIsNone(frames.add(packet(4, end)))
        self.assertIsNone(frames.add(packet(4, start)))
        jpeg = frames.add(packet(4, end))
        self.assertEqual(jpeg, start + end)
        camera = load_reader().Camera()
        camera.publish(jpeg)
        for _ in range(2):
            self.assertEqual(camera.next_frame(0, 0), (1, jpeg))
        self.assertEqual(camera.next_frame(1, 0), (1, None))
        camera.publish(None)
        self.assertEqual(camera.next_frame(0, 0), (0, None))
