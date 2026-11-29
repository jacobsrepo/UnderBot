"""Verify live track and AI world-state contracts without printing identities."""
import argparse
import json
import os
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--domain', type=int, default=75)
    parser.add_argument('--seconds', type=float, default=10)
    args = parser.parse_args()
    os.environ['ROS_DOMAIN_ID'] = str(args.domain)
    os.environ['ROS_AUTOMATIC_DISCOVERY_RANGE'] = 'LOCALHOST'
    if os.name == 'nt':
        os.environ.setdefault('RMW_IMPLEMENTATION', 'rmw_cyclonedds_cpp')
        os.environ.setdefault('CYCLONEDDS_URI', '<CycloneDDS><Domain><General><Interfaces><NetworkInterface address="127.0.0.1"/></Interfaces><AllowMulticast>false</AllowMulticast></General></Domain></CycloneDDS>')

    import rclpy
    from rclpy.qos import qos_profile_sensor_data
    from std_msgs.msg import String

    rclpy.init()
    node = rclpy.create_node('underbot_tracking_stream_check')
    result = {}

    def tracks(message):
        value = json.loads(message.data)
        result['tracks'] = {
            'tracking_enabled': value['tracking_enabled'],
            'tracker': value['tracker'],
            'tracking_session_id': value['tracking_session_id'],
            'visible_tracks': len(value['tracks']),
        }

    def world(message):
        value = json.loads(message.data)
        result['world_state'] = {
            'fresh': value['fresh'],
            'tracked_object_count': value['tracked_object_count'],
            'visible_tracks': len(value['visible_tracks']),
            'positions_available': value['positions_available'],
        }

    subscriptions = [
        node.create_subscription(String, '/perception/emeet/tracks', tracks, qos_profile_sensor_data),
        node.create_subscription(String, '/station/ai/world_state', world, 10),
    ]
    deadline = time.monotonic() + args.seconds
    while time.monotonic() < deadline and len(result) < 2:
        rclpy.spin_once(node, timeout_sec=0.2)
    print(json.dumps(result, indent=2))
    node.destroy_node()
    rclpy.try_shutdown()
    if len(result) != 2 or result['tracks']['tracking_enabled'] is not True:
        raise SystemExit('Tracking or AI world-state data missing')


if __name__ == '__main__':
    main()
