"""Reference decoder for STM32 serial frames (protocol version 1).

The frame layout is defined in ``firmware/stm32/imu/Inc/imu_packet.h``. The
future Pi bridge node can reuse ``FrameParser``; run this file directly to
print measured IMU samples from a connected board for bench checks::

    python stm32_frames.py /dev/ttyACM0 --baud 460800

Printing requires ``pyserial``; decoding does not.
"""

from __future__ import annotations

import argparse
import binascii
import struct
import sys
from dataclasses import dataclass

SYNC = b"\xAA\x55"
VERSION = 1
TYPE_IMU = 0x01
HEADER = struct.Struct("<2sBBBH")  # sync, version, msg_type, length, seq
CRC = struct.Struct("<H")
IMU_PAYLOAD = struct.Struct("<BQ10f")  # imu_id, timestamp, ax..qw
IMU_NAMES = {0: "body", 1: "kinect"}  # keep in step with IMU_ID_* in imu_packet.h
MAX_PAYLOAD = 255


@dataclass(frozen=True)
class ImuSample:
    """One physical, measured IMU sample in the units documented by the firmware."""

    seq: int  # counts per imu_id
    imu_id: int  # see IMU_NAMES
    timestamp: int  # microseconds, STM32 clock since boot
    ax: float  # m/s^2
    ay: float
    az: float
    gx: float  # rad/s
    gy: float
    gz: float
    qx: float
    qy: float
    qz: float
    qw: float


@dataclass(frozen=True)
class RawFrame:
    """A valid frame whose msg_type this decoder does not interpret."""

    seq: int
    msg_type: int
    payload: bytes


def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE, matching imu_packet_crc16()."""

    return binascii.crc_hqx(data, 0xFFFF)


def encode_imu(sample: ImuSample) -> bytes:
    """Build the frame the firmware would send; used by tests and replay tools."""

    payload = IMU_PAYLOAD.pack(
        sample.imu_id, sample.timestamp, sample.ax, sample.ay, sample.az, sample.gx, sample.gy,
        sample.gz, sample.qx, sample.qy, sample.qz, sample.qw)
    body = HEADER.pack(SYNC, VERSION, TYPE_IMU, len(payload), sample.seq & 0xFFFF)[2:] + payload
    return SYNC + body + CRC.pack(crc16(body))


class FrameParser:
    """Incremental stream parser that resynchronises after noise or corruption."""

    def __init__(self) -> None:
        self._buffer = bytearray()
        self.crc_errors = 0
        self.discarded_bytes = 0
        self.unsupported_versions = 0

    def feed(self, data: bytes) -> list[ImuSample | RawFrame]:
        """Append received bytes and return every complete, valid frame."""

        self._buffer.extend(data)
        frames: list[ImuSample | RawFrame] = []
        while True:
            start = self._buffer.find(SYNC)
            if start < 0:
                keep = 1 if self._buffer.endswith(SYNC[:1]) else 0
                self.discarded_bytes += len(self._buffer) - keep
                del self._buffer[:len(self._buffer) - keep]
                return frames
            if start:
                self.discarded_bytes += start
                del self._buffer[:start]
            if len(self._buffer) < HEADER.size:
                return frames
            _, version, msg_type, length, seq = HEADER.unpack_from(self._buffer)
            total = HEADER.size + length + CRC.size
            if len(self._buffer) < total:
                return frames
            body = bytes(self._buffer[2:HEADER.size + length])
            (crc,) = CRC.unpack_from(self._buffer, HEADER.size + length)
            if crc != crc16(body):
                self.crc_errors += 1
                self.discarded_bytes += 1
                del self._buffer[:1]  # a false sync; search again from the next byte
                continue
            del self._buffer[:total]
            if version != VERSION:
                self.unsupported_versions += 1
                continue
            payload = body[HEADER.size - 2:]
            if msg_type == TYPE_IMU and length == IMU_PAYLOAD.size:
                frames.append(ImuSample(seq, *IMU_PAYLOAD.unpack(payload)))
            else:
                frames.append(RawFrame(seq, msg_type, payload))


def main() -> int:
    """Print decoded IMU samples from a serial port."""

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("port", help="serial device, e.g. /dev/ttyACM0 or COM5")
    parser.add_argument("--baud", type=int, default=460800)
    args = parser.parse_args()
    try:
        import serial  # pyserial
    except ImportError:
        print("Install pyserial to read a serial port: pip install pyserial", file=sys.stderr)
        return 2

    frames = FrameParser()
    last_seq: dict[int, int] = {}
    with serial.Serial(args.port, args.baud, timeout=0.1) as port:
        while True:
            for frame in frames.feed(port.read(512)):
                if not isinstance(frame, ImuSample):
                    continue
                previous = last_seq.get(frame.imu_id)
                gap = 0 if previous is None else (frame.seq - previous - 1) & 0xFFFF
                last_seq[frame.imu_id] = frame.seq
                name = IMU_NAMES.get(frame.imu_id, str(frame.imu_id))
                print(f"{name:>6} seq={frame.seq:5d} t={frame.timestamp:>12d}us "
                      f"a=({frame.ax:+7.3f},{frame.ay:+7.3f},{frame.az:+7.3f}) "
                      f"g=({frame.gx:+7.3f},{frame.gy:+7.3f},{frame.gz:+7.3f}) "
                      f"q=({frame.qx:+.4f},{frame.qy:+.4f},{frame.qz:+.4f},{frame.qw:+.4f})"
                      + (f" dropped={gap}" if gap else ""))


if __name__ == "__main__":
    sys.exit(main())
