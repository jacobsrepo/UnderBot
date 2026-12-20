"""Portable unit tests for the Pi Microsoft Kinect RGB+depth ROS 2 node."""

import unittest

import pi_kinect_node as kinect


class KinectConversionAndSummaryTests(unittest.TestCase):
    def test_raw_disparity_to_mm_handles_invalid_and_valid(self):
        self.assertEqual(kinect.kinect_raw_to_mm(0), 0)
        self.assertEqual(kinect.kinect_raw_to_mm(2047), 0)
        dist_mm = kinect.kinect_raw_to_mm(600)
        self.assertGreater(dist_mm, 500)
        self.assertLess(dist_mm, 5000)

    def test_camera_info_defaults_mark_uncalibrated(self):
        info = kinect.build_camera_info_dict(640, 480)
        self.assertEqual(info["frame_id"], "camera_optical_frame")
        self.assertEqual(len(info["k"]), 9)
        self.assertEqual(len(info["p"]), 12)
        self.assertFalse(info["calibrated"])

    def test_summarize_depth_mm_zones_and_center(self):
        # 6x9 synthetic depth image in millimeters: left=800, center=1500, right=2200
        rows = []
        for _ in range(6):
            rows.append([800, 800, 800, 1500, 1500, 1500, 2200, 2200, 2200])
        summary = kinect.summarize_depth_mm(rows)
        self.assertEqual(summary["valid_ratio"], 1.0)
        self.assertEqual(summary["center_depth_m"], 1.5)
        self.assertEqual(
            summary["zones_m"],
            {"left": 0.8, "center": 1.5, "right": 2.2},
        )

    def test_summarize_depth_mm_ignores_out_of_range(self):
        rows = [[0, 100, 9000], [0, 0, 0]]
        summary = kinect.summarize_depth_mm(rows)
        self.assertEqual(summary["valid_ratio"], 0.0)
        self.assertIsNone(summary["center_depth_m"])
        self.assertEqual(summary["zones_m"], {"left": None, "center": None, "right": None})

    def test_parse_control_command_validates_types_and_tilt_bounds(self):
        parsed = kinect.parse_control_command(
            '{"enabled": true, "depth_enabled": false, "tilt_deg": 15}'
        )
        self.assertEqual(parsed, {"enabled": True, "depth_enabled": False, "tilt_deg": 15.0})

        with self.assertRaisesRegex(ValueError, "between -30.0 and 30.0"):
            kinect.parse_control_command('{"tilt_deg": 45}')
        with self.assertRaises(ValueError):
            kinect.parse_control_command('{"depth_enabled": 1}')
        with self.assertRaises(ValueError):
            kinect.parse_control_command('{"tilt_deg": true}')


if __name__ == "__main__":
    unittest.main()
