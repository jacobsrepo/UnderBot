"""Pi-side ROS 2 node linking a local 2D serial LiDAR to ROS 2 LaserScan topics."""

import argparse
import glob
import json
import math
import os
import struct
import sys
import time

LD19_HEADER = 0x54
LD19_VER_LEN = 0x2C
LD19_PACKET_SIZE = 47
LD19_POINTS_PER_PACKET = 12

# Standard CRC-8 lookup table (polynomial 0x4D) used by LD06/LD19/STL27L UART LiDARs.
_LD19_CRC_TABLE = (
    0x00, 0x4D, 0x9A, 0xD7, 0x79, 0x34, 0xE3, 0xAE,
    0xF2, 0xBF, 0x68, 0x25, 0x8B, 0xC6, 0x11, 0x5C,
    0xA9, 0xE4, 0x33, 0x7E, 0xD0, 0x9D, 0x4A, 0x07,
    0x5B, 0x16, 0xC1, 0x8C, 0x22, 0x6F, 0xB8, 0xF5,
    0x1F, 0x52, 0x85, 0xC8, 0x66, 0x2B, 0xFC, 0xB1,
    0xED, 0xA0, 0x77, 0x3A, 0x94, 0xD9, 0x0E, 0x43,
    0xB6, 0xFB, 0x2C, 0x61, 0xCF, 0x82, 0x55, 0x18,
    0x44, 0x09, 0xDE, 0x93, 0x3D, 0x70, 0xA7, 0xEA,
    0x3E, 0x73, 0xA4, 0xE9, 0x47, 0x0A, 0xDD, 0x90,
    0xCC, 0x81, 0x56, 0x1B, 0xB5, 0xF8, 0x2F, 0x62,
    0x97, 0xDA, 0x0D, 0x40, 0xEE, 0xA3, 0x74, 0x39,
    0x65, 0x28, 0xFF, 0xB2, 0x1C, 0x51, 0x86, 0xCB,
    0x21, 0x6C, 0xBB, 0xF6, 0x58, 0x15, 0xC2, 0x8F,
    0xD3, 0x9E, 0x49, 0x04, 0xAA, 0xE7, 0x30, 0x7D,
    0x88, 0xC5, 0x12, 0x5F, 0xF1, 0xBC, 0x6B, 0x26,
    0x7A, 0x37, 0xE0, 0xAD, 0x03, 0x4E, 0x99, 0xD4,
    0x7C, 0x31, 0xE6, 0xAB, 0x05, 0x48, 0x9F, 0xD2,
    0x8E, 0xC3, 0x14, 0x59, 0xF7, 0xBA, 0x6D, 0x20,
    0xD5, 0x98, 0x4F, 0x02, 0xAC, 0xE1, 0x36, 0x7B,
    0x27, 0x6A, 0xBD, 0xF0, 0x5E, 0x13, 0xC4, 0x89,
    0x63, 0x2E, 0xF9, 0xB4, 0x1A, 0x57, 0x80, 0xCD,
    0x91, 0xDC, 0x0B, 0x46, 0xE8, 0xA5, 0x72, 0x3F,
    0xCA, 0x87, 0x50, 0x1D, 0xB3, 0xFE, 0x29, 0x64,
    0x38, 0x75, 0xA2, 0xEF, 0x41, 0x0C, 0xDB, 0x96,
    0x42, 0x0F, 0xD8, 0x95, 0x3B, 0x76, 0xA1, 0xEC,
    0xB0, 0xFD, 0x2A, 0x67, 0xC9, 0x84, 0x53, 0x1E,
    0xEB, 0xA6, 0x71, 0x3C, 0x92, 0xDF, 0x08, 0x45,
    0x19, 0x54, 0x83, 0xCE, 0x60, 0x2D, 0xFA, 0xB7,
    0x5D, 0x10, 0xC7, 0x8A, 0x24, 0x69, 0xBE, 0xF3,
    0xAF, 0xE2, 0x35, 0x78, 0xD6, 0x9B, 0x4C, 0x01,
    0xF4, 0xB9, 0x6E, 0x23, 0x8D, 0xC0, 0x17, 0x5A,
    0x06, 0x4B, 0x9C, 0xD1, 0x7F, 0x32, 0xE5, 0xA8,
)


def crc8_ld19(data):
    """Compute the LD06/LD19 CRC-8 checksum over a byte sequence."""
    crc = 0
    for byte in data:
        crc = _LD19_CRC_TABLE[(crc ^ byte) & 0xFF]
    return crc


def parse_ld19_packet(packet):
    """Parse one 47-byte LD06/LD19 UART packet into polar (angle_deg, distance_m, intensity)."""
    if len(packet) != LD19_PACKET_SIZE:
        raise ValueError(f"Expected {LD19_PACKET_SIZE} bytes, got {len(packet)}.")
    if packet[0] != LD19_HEADER or packet[1] != LD19_VER_LEN:
        raise ValueError(f"Invalid LD19 header bytes: {packet[0]:#x} {packet[1]:#x}.")
    expected_crc = crc8_ld19(packet[:-1])
    if packet[-1] != expected_crc:
        raise ValueError(f"CRC mismatch: got {packet[-1]:#x}, expected {expected_crc:#x}.")

    speed_deg_s, start_angle_cdeg = struct.unpack_from("<HH", packet, 2)
    end_angle_cdeg, timestamp_ms = struct.unpack_from("<HH", packet, 42)

    start_deg = start_angle_cdeg / 100.0
    end_deg = end_angle_cdeg / 100.0
    span_deg = (end_deg - start_deg) % 360.0
    step_deg = span_deg / (LD19_POINTS_PER_PACKET - 1)

    points = []
    offset = 6
    for i in range(LD19_POINTS_PER_PACKET):
        dist_mm, intensity = struct.unpack_from("<HB", packet, offset)
        offset += 3
        angle_deg = (start_deg + step_deg * i) % 360.0
        points.append((angle_deg, dist_mm / 1000.0, float(intensity)))

    return {
        "speed_deg_s": float(speed_deg_s),
        "start_angle_deg": start_deg,
        "end_angle_deg": end_deg,
        "timestamp_ms": timestamp_ms,
        "points": points,
    }


def discover_serial_ports(candidates=None):
    """Return sorted candidate USB/UART serial device paths on Linux/macOS."""
    if candidates is not None:
        return sorted(candidates)
    patterns = (
        "/dev/serial/by-id/*",
        "/dev/ttyUSB*",
        "/dev/ttyACM*",
        "/dev/ttyAMA*",
    )
    found = []
    for pattern in patterns:
        found.extend(sorted(glob.glob(pattern)))
    return found


def select_serial_port(requested=None, candidates=None):
    """Resolve the LiDAR serial port from an explicit path or auto-discovered USB devices."""
    if requested:
        return requested
    ports = discover_serial_ports(candidates)
    if not ports:
        raise RuntimeError(
            "No serial LiDAR port found (/dev/ttyUSB*, /dev/ttyACM*). "
            "Connect the LiDAR or pass --port explicitly."
        )
    return ports[0]


def bin_points_to_laserscan(points, num_beams=360, range_min=0.12, range_max=12.0):
    """Bin polar (angle_deg, distance_m, intensity) points into uniform LaserScan arrays.

    Out-of-range or missing beams are filled with math.inf per ROS 2 LaserScan conventions.
    When multiple readings land in the same angular bin, the nearest valid obstacle wins.
    """
    if num_beams < 1:
        raise ValueError("num_beams must be positive.")
    ranges = [math.inf] * num_beams
    intensities = [0.0] * num_beams
    valid_count = 0

    for angle_deg, distance_m, intensity in points:
        if not math.isfinite(distance_m) or not math.isfinite(angle_deg):
            continue
        if distance_m < range_min or distance_m > range_max:
            continue
        idx = int((angle_deg % 360.0) / 360.0 * num_beams) % num_beams
        if distance_m < ranges[idx]:
            if math.isinf(ranges[idx]):
                valid_count += 1
            ranges[idx] = float(distance_m)
            intensities[idx] = float(intensity)

    return ranges, intensities, valid_count


def summarize_obstacles(ranges, angle_min=0.0, angle_increment=None):
    """Return minimum valid range (meters) overall and in front/left/rear/right sectors."""
    n = len(ranges)
    if n == 0:
        return {"min_range_m": None, "sectors": {}}
    inc = (2.0 * math.pi / n) if angle_increment is None else angle_increment

    sectors = {"front": math.inf, "left": math.inf, "rear": math.inf, "right": math.inf}
    overall = math.inf

    for i, dist in enumerate(ranges):
        if not math.isfinite(dist) or dist <= 0.0:
            continue
        if dist < overall:
            overall = dist
        deg = math.degrees(angle_min + i * inc) % 360.0
        if deg < 45.0 or deg >= 315.0:
            sector = "front"
        elif deg < 135.0:
            sector = "left"
        elif deg < 225.0:
            sector = "rear"
        else:
            sector = "right"
        if dist < sectors[sector]:
            sectors[sector] = dist

    return {
        "min_range_m": None if math.isinf(overall) else round(overall, 3),
        "sectors": {
            k: (None if math.isinf(v) else round(v, 3)) for k, v in sectors.items()
        },
    }


def parse_control_command(raw_json):
    """Parse a JSON control message on /underbot/lidar/control."""
    payload = json.loads(raw_json)
    if not isinstance(payload, dict):
        raise ValueError("Control payload must be a JSON object.")
    if "enabled" not in payload:
        return {}
    if not isinstance(payload["enabled"], bool):
        raise ValueError("Control field 'enabled' must be a boolean.")
    return {"enabled": payload["enabled"]}


class LD19SerialReader:
    """Reads 360-degree scans from an LD06/LD19/STL27L UART LiDAR using pyserial."""

    def __init__(self, port, baud=230400, timeout=0.5):
        self.port = port
        self.baud = baud
        self.timeout = timeout
        self._serial = None
        self._buf = bytearray()

    def open(self):
        if self._serial is not None:
            return
        import serial

        self._serial = serial.Serial(self.port, baudrate=self.baud, timeout=self.timeout)
        self._buf.clear()

    def close(self):
        if self._serial is not None:
            try:
                self._serial.close()
            except OSError:
                pass
            self._serial = None
        self._buf.clear()

    def read_scan(self, max_packets=60):
        """Accumulate packets until one 360-degree wrap completes and return polar points."""
        if self._serial is None:
            raise RuntimeError("LD19 serial port is not open.")
        points = []
        last_start = None
        packets_read = 0

        while packets_read < max_packets:
            chunk = self._serial.read(LD19_PACKET_SIZE * 2)
            if not chunk:
                break
            self._buf.extend(chunk)

            while len(self._buf) >= LD19_PACKET_SIZE:
                hdr_idx = self._buf.find(bytes((LD19_HEADER, LD19_VER_LEN)))
                if hdr_idx < 0:
                    self._buf.clear()
                    break
                if hdr_idx > 0:
                    del self._buf[:hdr_idx]
                if len(self._buf) < LD19_PACKET_SIZE:
                    break
                raw_pkt = bytes(self._buf[:LD19_PACKET_SIZE])
                del self._buf[:LD19_PACKET_SIZE]
                try:
                    parsed = parse_ld19_packet(raw_pkt)
                except ValueError:
                    continue
                packets_read += 1
                start_deg = parsed["start_angle_deg"]
                if last_start is not None and start_deg < last_start and points:
                    return points
                last_start = start_deg
                points.extend(parsed["points"])

        return points


class RPLidarReader:
    """Reads 360-degree scans from a Slamtec RPLIDAR (A1/A2/A3) via the rplidar package."""

    def __init__(self, port, baud=115200):
        self.port = port
        self.baud = baud
        self._lidar = None
        self._iter = None

    def open(self):
        if self._lidar is not None:
            return
        from rplidar import RPLidar

        self._lidar = RPLidar(self.port, baudrate=self.baud)
        self._iter = self._lidar.iter_scans()

    def close(self):
        if self._lidar is not None:
            try:
                self._lidar.stop()
                self._lidar.stop_motor()
                self._lidar.disconnect()
            except Exception:
                pass
            self._lidar = None
            self._iter = None

    def read_scan(self):
        if self._iter is None:
            raise RuntimeError("RPLIDAR is not open.")
        raw_scan = next(self._iter)
        return [(angle_deg, dist_mm / 1000.0, float(quality)) for quality, angle_deg, dist_mm in raw_scan]


def create_reader(driver, port, baud):
    """Instantiate the selected LiDAR serial driver."""
    if driver == "ld19":
        return LD19SerialReader(port=port, baud=baud or 230400)
    if driver == "rplidar":
        return RPLidarReader(port=port, baud=baud or 115200)
    raise ValueError(f"Unsupported LiDAR driver: {driver!r}")


def run_node(args):
    """Start the ROS 2 node publishing LaserScan and status telemetry from the Pi LiDAR."""
    port = select_serial_port(args.port)
    driver = "ld19" if args.driver == "auto" else args.driver
    baud = args.baud or (230400 if driver == "ld19" else 115200)

    if args.check:
        print(
            json.dumps(
                {
                    "driver": driver,
                    "port": port,
                    "baud": baud,
                    "frame_id": args.frame_id,
                    "num_beams": args.beams,
                    "range_min_m": args.range_min,
                    "range_max_m": args.range_max,
                },
                indent=2,
            )
        )
        return

    if args.domain is not None:
        os.environ["ROS_DOMAIN_ID"] = str(args.domain)
    if args.localhost_only:
        os.environ["ROS_AUTOMATIC_DISCOVERY_RANGE"] = "LOCALHOST"

    import rclpy
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from sensor_msgs.msg import LaserScan
    from std_msgs.msg import String

    rclpy.init()
    node = rclpy.create_node("underbot_pi_lidar")
    scan_qos = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)
    scan_pub = node.create_publisher(LaserScan, args.scan_topic, scan_qos)
    status_pub = node.create_publisher(String, args.status_topic, 1)

    reader = create_reader(driver, port, baud)
    state = {
        "enabled": not args.start_disabled,
        "state": "stopped",
        "scan_count": 0,
        "valid_points": 0,
        "summary": {"min_range_m": None, "sectors": {}},
        "last_error": "",
    }

    def apply_enabled():
        if state["enabled"]:
            try:
                reader.open()
                state["state"] = "scanning"
                state["last_error"] = ""
            except Exception as exc:
                state["state"] = "error"
                state["last_error"] = str(exc)
        else:
            reader.close()
            state["state"] = "stopped"

    def on_control(msg):
        try:
            updates = parse_control_command(msg.data)
        except (json.JSONDecodeError, ValueError) as exc:
            state["last_error"] = f"Invalid control message: {exc}"
            return
        if "enabled" in updates and updates["enabled"] != state["enabled"]:
            state["enabled"] = updates["enabled"]
            apply_enabled()

    node.create_subscription(String, args.control_topic, on_control, 10)
    apply_enabled()
    node.get_logger().info(
        f"Pi LiDAR node ready: driver={driver}, port={port}@{baud} -> {args.scan_topic} "
        f"(frame={args.frame_id})"
    )

    last_status = 0.0
    last_scan_time = time.monotonic()
    hz = 0.0
    angle_increment = (2.0 * math.pi) / args.beams

    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.01)

            if state["enabled"] and state["state"] == "scanning":
                try:
                    points = reader.read_scan()
                except Exception as exc:
                    state["state"] = "error"
                    state["last_error"] = str(exc)
                    reader.close()
                    points = []

                if points:
                    now_ns = time.time_ns()
                    ranges, intensities, valid_count = bin_points_to_laserscan(
                        points,
                        num_beams=args.beams,
                        range_min=args.range_min,
                        range_max=args.range_max,
                    )
                    msg = LaserScan()
                    msg.header.stamp.sec, msg.header.stamp.nanosec = divmod(now_ns, 1_000_000_000)
                    msg.header.frame_id = args.frame_id
                    msg.angle_min = 0.0
                    msg.angle_max = 2.0 * math.pi - angle_increment
                    msg.angle_increment = angle_increment
                    msg.range_min = float(args.range_min)
                    msg.range_max = float(args.range_max)
                    msg.ranges = ranges
                    msg.intensities = intensities

                    now_mono = time.monotonic()
                    dt = now_mono - last_scan_time
                    if dt > 0:
                        hz = 1.0 / dt
                        msg.scan_time = float(dt)
                        msg.time_increment = float(dt / args.beams)
                    last_scan_time = now_mono

                    scan_pub.publish(msg)
                    state["scan_count"] += 1
                    state["valid_points"] = valid_count
                    state["summary"] = summarize_obstacles(ranges, 0.0, angle_increment)

            now = time.monotonic()
            if now - last_status >= 1.0:
                report = {
                    "enabled": state["enabled"],
                    "state": state["state"],
                    "driver": driver,
                    "port": port,
                    "baud": baud,
                    "frame_id": args.frame_id,
                    "scan_count": state["scan_count"],
                    "hz": round(hz, 2),
                    "valid_points": state["valid_points"],
                    "min_range_m": state["summary"]["min_range_m"],
                    "sectors": state["summary"]["sectors"],
                    "last_error": state["last_error"],
                }
                status_pub.publish(String(data=json.dumps(report)))
                last_status = now
    except KeyboardInterrupt:
        pass
    finally:
        reader.close()
        status_pub.publish(
            String(data=json.dumps({"enabled": False, "state": "stopped", "frame_id": args.frame_id}))
        )
        node.destroy_node()
        rclpy.shutdown()


def build_arg_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List detected serial ports and exit")
    parser.add_argument("--check", action="store_true", help="Print resolved LiDAR config and exit")
    parser.add_argument("--driver", choices=("auto", "ld19", "rplidar"), default="auto")
    parser.add_argument("--port", default=None, help="Serial device path (e.g. /dev/ttyUSB0)")
    parser.add_argument("--baud", type=int, default=None, help="Override serial baud rate")
    parser.add_argument("--frame-id", default="lidar_scan_frame")
    parser.add_argument("--beams", type=int, default=360)
    parser.add_argument("--range-min", type=float, default=0.12)
    parser.add_argument("--range-max", type=float, default=12.0)
    parser.add_argument("--scan-topic", default="/underbot/lidar/scan")
    parser.add_argument("--control-topic", default="/underbot/lidar/control")
    parser.add_argument("--status-topic", default="/underbot/lidar/status")
    parser.add_argument("--start-disabled", action="store_true", help="Start idle until enabled via control topic")
    parser.add_argument("--domain", type=int, default=None, help="Optional ROS_DOMAIN_ID override")
    parser.add_argument("--localhost-only", action="store_true", help="Restrict ROS 2 discovery to localhost")
    return parser


def main():
    args = build_arg_parser().parse_args()
    if args.list:
        ports = discover_serial_ports()
        if not ports:
            print("No serial ports found.")
        else:
            print("Candidate serial ports:")
            for p in ports:
                print(f"  - {p}")
        return
    run_node(args)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
