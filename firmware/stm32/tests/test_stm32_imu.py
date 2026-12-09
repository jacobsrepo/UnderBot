"""Host tests for the STM32 IMU frame format and Mahony filter.

Run from this directory: ``python -m unittest -v test_stm32_imu``. The C checks
are compiled with the host C compiler and skipped when none is installed. These
tests establish software behaviour only, not sensor accuracy on hardware.
"""

from pathlib import Path
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
FIRMWARE = HERE.parent
sys.path.insert(0, str(FIRMWARE / "tools"))

import stm32_frames as frames  # noqa: E402

SAMPLE = frames.ImuSample(
    seq=0xBEEF, imu_id=1, timestamp=0x0123456789ABCDEF, ax=0.125, ay=-9.5, az=1.75,
    gx=0.01, gy=-0.02, gz=3.0, qx=0.1, qy=-0.2, qz=0.3, qw=0.9273618)


def f32(value):
    """Round a Python float to the nearest binary32 value."""

    return struct.unpack("<f", struct.pack("<f", value))[0]


class FrameFormatTests(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(frames.crc16(b"123456789"), 0x29B1)

    def test_round_trip(self):
        data = frames.encode_imu(SAMPLE)
        self.assertEqual(len(data), 58)
        (decoded,) = frames.FrameParser().feed(data)
        self.assertEqual(decoded.seq, SAMPLE.seq)
        self.assertEqual(frames.IMU_NAMES[decoded.imu_id], "kinect")
        self.assertEqual(decoded.timestamp, SAMPLE.timestamp)
        self.assertEqual(decoded.gz, f32(SAMPLE.gz))
        self.assertEqual(decoded.qw, f32(SAMPLE.qw))

    def test_resynchronises_after_noise_and_split_reads(self):
        data = b"\x00\xAA\x13\x55" + frames.encode_imu(SAMPLE) + b"\xAA" + frames.encode_imu(SAMPLE)
        parser = frames.FrameParser()
        out = []
        for i in range(0, len(data), 5):
            out += parser.feed(data[i:i + 5])
        self.assertEqual(len(out), 2)
        self.assertTrue(all(isinstance(s, frames.ImuSample) for s in out))

    def test_rejects_corrupted_frame(self):
        bad = bytearray(frames.encode_imu(SAMPLE))
        bad[20] ^= 0x01
        parser = frames.FrameParser()
        self.assertEqual(parser.feed(bytes(bad) + frames.encode_imu(SAMPLE))[0].seq, SAMPLE.seq)
        self.assertEqual(parser.feed(b""), [])
        self.assertEqual(parser.crc_errors, 1)

    def test_two_imus_interleaved(self):
        body_imu = frames.ImuSample(**{**SAMPLE.__dict__, "imu_id": 0, "seq": 7})
        data = frames.encode_imu(body_imu) + frames.encode_imu(SAMPLE)
        out = frames.FrameParser().feed(data)
        self.assertEqual([(s.imu_id, s.seq) for s in out], [(0, 7), (1, SAMPLE.seq)])

    def test_unknown_message_type_is_passed_through(self):
        body = struct.pack("<BBBH", frames.VERSION, 0x7F, 2, 9) + b"hi"
        data = frames.SYNC + body + struct.pack("<H", frames.crc16(body))
        (raw,) = frames.FrameParser().feed(data)
        self.assertEqual((raw.msg_type, raw.seq, raw.payload), (0x7F, 9, b"hi"))


@unittest.skipUnless(shutil.which(os.environ.get("CC", "cc")), "no host C compiler")
class FirmwareHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        exe = Path(cls.tmp.name) / "host_test"
        subprocess.run(
            [os.environ.get("CC", "cc"), "-std=c99", "-Wall", "-Wextra", "-Werror",
             "-I", str(FIRMWARE / "imu" / "Inc"), str(HERE / "host_test.c"),
             str(FIRMWARE / "imu" / "Src" / "mahony.c"),
             str(FIRMWARE / "imu" / "Src" / "imu_packet.c"), "-lm", "-o", str(exe)],
            check=True)
        cls.result = subprocess.run([str(exe)], capture_output=True, text=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_c_checks_pass(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)

    def test_c_encoder_matches_python_decoder(self):
        data = bytes.fromhex(self.result.stdout.strip().splitlines()[-1])
        self.assertEqual(data, frames.encode_imu(SAMPLE))


if __name__ == "__main__":
    unittest.main()
