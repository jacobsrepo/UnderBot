"""Portable unit tests for the Pi 2D LiDAR ROS 2 node."""

import math
import struct
import unittest

import pi_lidar_node as lidar


def _make_ld19_packet(start_deg=10.0, end_deg=21.0, dist_mm=1500, intensity=200, speed=3600):
    payload = bytearray()
    payload.extend(struct.pack("<BBHH", lidar.LD19_HEADER, lidar.LD19_VER_LEN, speed, int(start_deg * 100)))
    for _ in range(lidar.LD19_POINTS_PER_PACKET):
        payload.extend(struct.pack("<HB", dist_mm, intensity))
    payload.extend(struct.pack("<HH", int(end_deg * 100), 1234))
    payload.append(lidar.crc8_ld19(payload))
    return bytes(payload)


class LD19PacketTests(unittest.TestCase):
    def test_parse_valid_ld19_packet(self):
        raw = _make_ld19_packet(start_deg=0.0, end_deg=11.0, dist_mm=2000, intensity=180)
        parsed = lidar.parse_ld19_packet(raw)
        self.assertEqual(len(parsed["points"]), 12)
        self.assertAlmostEqual(parsed["points"][0][0], 0.0, places=3)
        self.assertAlmostEqual(parsed["points"][-1][0], 11.0, places=3)
        self.assertAlmostEqual(parsed["points"][0][1], 2.0, places=3)
        self.assertEqual(parsed["points"][0][2], 180.0)

    def test_parse_rejects_corrupted_crc(self):
        raw = bytearray(_make_ld19_packet())
        raw[-1] ^= 0xFF
        with self.assertRaisesRegex(ValueError, "CRC mismatch"):
            lidar.parse_ld19_packet(bytes(raw))

    def test_parse_rejects_wrong_length(self):
        with self.assertRaisesRegex(ValueError, "Expected 47 bytes"):
            lidar.parse_ld19_packet(b"\x54\x2c\x00")


class ScanBinningAndSummaryTests(unittest.TestCase):
    def test_bin_points_keeps_nearest_obstacle_and_filters_out_of_range(self):
        points = [
            (0.2, 1.8, 100.0),
            (0.4, 0.9, 220.0),  # Closer reading in bin 0 should win.
            (90.0, 0.05, 50.0),  # Below range_min -> ignored.
            (180.0, 20.0, 50.0),  # Above range_max -> ignored.
            (270.0, 3.5, 150.0),
        ]
        ranges, intensities, valid = lidar.bin_points_to_laserscan(
            points, num_beams=360, range_min=0.12, range_max=12.0
        )
        self.assertEqual(valid, 2)
        self.assertAlmostEqual(ranges[0], 0.9, places=3)
        self.assertEqual(intensities[0], 220.0)
        self.assertTrue(math.isinf(ranges[90]))
        self.assertTrue(math.isinf(ranges[180]))
        self.assertAlmostEqual(ranges[270], 3.5, places=3)

    def test_summarize_obstacles_by_sector(self):
        ranges = [math.inf] * 360
        ranges[0] = 0.75    # front
        ranges[90] = 1.25   # left
        ranges[180] = 2.50  # rear
        ranges[270] = 0.60  # right
        summary = lidar.summarize_obstacles(ranges)
        self.assertEqual(summary["min_range_m"], 0.6)
        self.assertEqual(
            summary["sectors"],
            {"front": 0.75, "left": 1.25, "rear": 2.5, "right": 0.6},
        )

    def test_serial_port_selection_and_control(self):
        self.assertEqual(
            lidar.select_serial_port(candidates=["/dev/ttyUSB1", "/dev/ttyUSB0"]),
            "/dev/ttyUSB0",
        )
        with self.assertRaisesRegex(RuntimeError, "No serial LiDAR port"):
            lidar.select_serial_port(candidates=[])
        self.assertEqual(lidar.parse_control_command('{"enabled": false}'), {"enabled": False})
        with self.assertRaises(ValueError):
            lidar.parse_control_command('{"enabled": "no"}')


if __name__ == "__main__":
    unittest.main()
