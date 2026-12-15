"""Check first-page protection and readback with a memory model, never a real probe."""
import hashlib
from pathlib import Path
import struct
import sys
import tempfile
import unittest

KB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KB))
import probe

IMAGE = KB.parent / "prebuilt/KB84_flash.bin"
BLANK = b"\xff" * probe.PAGE
EXPECTED = IMAGE.read_bytes().ljust(probe.PAGE, b"\xff")


class Memory:
    def __init__(self, initial, corrupt=False):
        self.page = initial
        self.corrupt = corrupt
        self.writes = 0
        self.stopped = False

    def reset(self, halt):
        self.stopped = halt

    def halted(self):
        return self.stopped

    def exec_command(self, command):
        if command != "InvalidateCache":
            raise ValueError(command)

    def memory_read32(self, address, count):
        if address == 0x40022018 and count == 1:
            return [0]
        if address != probe.FLASH or count != 2048:
            raise ValueError("Invalid read")
        return struct.unpack("<2048I", self.page)

    def flash(self, data, address):
        if address != probe.FLASH or len(data) > probe.PAGE or not self.stopped:
            raise ValueError("Invalid write")
        self.writes += 1
        self.page = data.ljust(probe.PAGE, b"\xff")
        if self.corrupt:
            self.page = self.page[:-1] + b"\x00"


class FirstPage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.backup = Path(temp.name)

    def test_blank_and_repeat(self):
        m = Memory(BLANK)
        probe.program(m, IMAGE, None, self.backup)
        self.assertEqual(m.page, EXPECTED)
        probe.program(m, IMAGE, None, self.backup)
        self.assertEqual(m.writes, 1)
        self.assertFalse(m.stopped)

    def test_nonblank(self):
        old = b"\xaa" * probe.PAGE
        m = Memory(old)
        sha = hashlib.sha256(old).hexdigest()
        for invalid in (None, "b" * 64):
            with self.assertRaisesRegex(RuntimeError, "Nonblank"):
                probe.program(m, IMAGE, invalid, self.backup)
            self.assertFalse(m.stopped)
            self.assertEqual(m.writes, 0)
            self.assertEqual((self.backup / (sha + ".bin")).read_bytes(), old)
        probe.program(m, IMAGE, sha, self.backup)
        self.assertEqual(m.page, EXPECTED)
        self.assertEqual(m.writes, 1)

    def test_corrupt(self):
        m = Memory(BLANK, corrupt=True)
        with self.assertRaisesRegex(RuntimeError, "verify failed"):
            probe.program(m, IMAGE, None, self.backup)
        self.assertFalse(m.stopped)

    def test_size(self):
        m = Memory(BLANK)
        oversized = self.backup / "oversized.bin"
        oversized.write_bytes(EXPECTED + bytes(8))
        with self.assertRaisesRegex(RuntimeError, "not a supported"):
            probe.program(m, oversized, None, self.backup)
        self.assertEqual(m.writes, 0)


if __name__ == "__main__":
    print("Simulation only. No device access.", flush=True)
    unittest.main(buffer=True)
