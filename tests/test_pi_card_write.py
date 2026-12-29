import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from axolbeam.pi_setup import writer
from axolbeam.pi_setup.images import ImageInfo


class CardWrite(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name, "image")
        self.dst = Path(tmp.name, "card")
        self.raw = b"H" * 512 + b"B" * 777
        self.src.write_bytes(self.raw)
        self.dst.write_bytes(bytes(2048))
        self.info = ImageInfo("Lite", "", hashlib.sha256(self.raw).hexdigest(),
                              len(self.raw), 0, "", "")

    def write(self, callback=None):
        with patch.object(writer, "CHUNK", 512):
            return writer.write(str(self.src), str(self.dst), self.info, callback, device=True)

    def test_partition_table_hidden_during_body_check(self):
        seen = []
        def watch(stage, done, total):
            if stage == "readback" and done < total:
                seen.append(self.dst.read_bytes()[:512])
        self.assertEqual(self.write(watch), len(self.raw))
        self.assertTrue(seen)
        self.assertEqual(set(seen), {bytes(512)})
        self.assertEqual(self.dst.read_bytes()[:1536], self.raw + bytes(247))

    def test_damaged_body_never_publishes_table(self):
        def damage(stage, done, total):
            if stage == "write" and done == total:
                with self.dst.open("r+b") as card:
                    card.seek(700)
                    card.write(b"!")
        with self.assertRaises(writer.ChecksumError):
            self.write(damage)
        self.assertEqual(self.dst.read_bytes()[:512], bytes(512))

    def test_wrong_source_never_publishes_table(self):
        self.info.extract_sha256 = "0" * 64
        with self.assertRaises(writer.ChecksumError):
            self.write()
        self.assertEqual(self.dst.read_bytes()[:512], bytes(512))

    def test_small_image_without_published_hash(self):
        self.src.write_bytes(b"small")
        self.info.extract_sha256 = ""
        self.assertEqual(self.write(), 5)
        self.assertEqual(self.dst.read_bytes()[:512], b"small" + bytes(507))

    def test_bad_first_sector_is_detected(self):
        import os
        sync = os.fsync
        def damage_header(fd):
            sync(fd)
            if os.lseek(fd, 0, os.SEEK_CUR) == 512:
                os.lseek(fd, 0, os.SEEK_SET)
                os.write(fd, bytes(512))
        with patch.object(writer.os, "fsync", damage_header):
            with self.assertRaises(writer.ChecksumError):
                self.write()

    def test_cancel_before_final_sector(self):
        import threading
        stop = threading.Event()
        def cancel(stage, done, total):
            if stage == "readback":
                stop.set()
        with self.assertRaises(writer.Cancelled):
            writer.write(str(self.src), str(self.dst), self.info, cancel, stop, device=True)
        self.assertEqual(self.dst.read_bytes()[:512], bytes(512))
