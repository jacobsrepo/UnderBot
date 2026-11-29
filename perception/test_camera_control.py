import unittest
from unittest.mock import Mock

import numpy as np
import rclpy
from std_msgs.msg import String

from camera_node import Camera


class CameraControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rclpy.init()

    @classmethod
    def tearDownClass(cls):
        rclpy.try_shutdown()

    def setUp(self):
        self.cap = Mock()
        self.cap.open.return_value = True
        self.cap.read.return_value = (True, np.zeros((24, 32, 3), dtype=np.uint8))
        self.node = Camera(self.cap, 2, 700, 'test camera', 15., 640, 480)

    def tearDown(self):
        self.node.destroy_node()

    def test_off_releases_capture_and_on_reopens_it(self):
        self.node.on_request(String(data='{"enabled":false}'))
        self.assertFalse(self.node.enabled)
        self.cap.release.assert_called_once()
        self.node.capture()
        self.cap.read.assert_not_called()

        self.node.on_request(String(data='{"enabled":true}'))
        self.assertTrue(self.node.enabled)
        self.cap.open.assert_called_once_with(2, 700)
        self.node.capture()
        self.assertEqual(self.node.frames, 1)

    def test_invalid_request_does_not_change_state(self):
        self.node.on_request(String(data='{"enabled":"false"}'))
        self.assertTrue(self.node.enabled)
        self.cap.release.assert_not_called()


if __name__ == '__main__':
    unittest.main()