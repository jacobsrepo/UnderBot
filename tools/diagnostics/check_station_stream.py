"""Verify the local demo topics that drive the Foxglove station panels."""
import json
import time

import rclpy
from sensor_msgs.msg import CompressedImage, Imu
from std_msgs.msg import String
from nav_msgs.msg import Odometry


TOPICS = {
    '/station/status': String,
    '/camera/image/compressed': CompressedImage,
    '/perception/annotated/compressed': CompressedImage,
    '/imu/data': Imu,
    '/odom': Odometry,
}

rclpy.init()
node = rclpy.create_node('underbot_station_stream_check')
counts = {topic: 0 for topic in TOPICS}
subscriptions = []
for topic, message_type in TOPICS.items():
    subscriptions.append(node.create_subscription(
        message_type, topic,
        lambda _message, name=topic: counts.__setitem__(name, counts[name] + 1),
        10,
    ))

deadline = time.monotonic() + 5
while time.monotonic() < deadline and not all(counts.values()):
    rclpy.spin_once(node, timeout_sec=0.1)

print(json.dumps(counts, sort_keys=True))
node.destroy_node()
rclpy.try_shutdown()
if not all(counts.values()):
    raise SystemExit(1)
