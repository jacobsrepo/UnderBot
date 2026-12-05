"""Pi-side ROS 2 node linking a local Microsoft Kinect (RGB + depth) to ROS 2 topics."""

import argparse
import io
import json
import math
import os
import statistics
import sys
import time

MIN_TILT_DEG = -30.0
MAX_TILT_DEG = 30.0
DEFAULT_DEPTH_MIN_MM = 400
DEFAULT_DEPTH_MAX_MM = 4500


def kinect_raw_to_mm(raw_disparity):
    """Convert a Kinect v1 11-bit raw depth disparity value (0..2047) to millimeters.

    Returns 0 for invalid or saturated readings (<= 0 or >= 2047).
    """
    if raw_disparity <= 0 or raw_disparity >= 2047:
        return 0
    # Standard Stephane Magnenat / libfreenect Kinect v1 inverse-disparity approximation.
    meters = 0.1236 * math.tan(raw_disparity / 2842.5 + 1.1863)
    if not math.isfinite(meters) or meters <= 0.0:
        return 0
    return int(round(meters * 1000.0))


def build_camera_info_dict(
    width=640,
    height=480,
    fx=525.0,
    fy=525.0,
    cx=319.5,
    cy=239.5,
    frame_id="camera_optical_frame",
):
    """Return nominal pinhole CameraInfo fields for Kinect v1 (uncalibrated defaults)."""
    return {
        "frame_id": frame_id,
        "width": int(width),
        "height": int(height),
        "distortion_model": "plumb_bob",
        "d": [0.0, 0.0, 0.0, 0.0, 0.0],
        "k": [fx, 0.0, cx, 0.0, fy, cy, 0.0, 0.0, 1.0],
        "r": [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0],
        "p": [fx, 0.0, cx, 0.0, 0.0, fy, cy, 0.0, 0.0, 0.0, 1.0, 0.0],
        "calibrated": False,
    }


def summarize_depth_mm(
    depth_rows,
    min_mm=DEFAULT_DEPTH_MIN_MM,
    max_mm=DEFAULT_DEPTH_MAX_MM,
):
    """Compute center median depth and left/center/right zone minimum distances (meters).

    Accepts any 2D sequence or numpy array of millimeter depth values (height x width).
    """
    height = len(depth_rows)
    if height == 0:
        return {"valid_ratio": 0.0, "center_depth_m": None, "zones_m": {}}
    width = len(depth_rows[0])
    if width == 0:
        return {"valid_ratio": 0.0, "center_depth_m": None, "zones_m": {}}

    # Stride sampling keeps pure-Python fallback fast on 640x480 frames while staying exact on small arrays.
    row_step = max(1, height // 60)
    col_step = max(1, width // 80)

    c_r0, c_r1 = height * 2 // 5, height * 3 // 5
    c_c0, c_c1 = width * 2 // 5, width * 3 // 5
    z1 = width // 3
    z2 = (2 * width) // 3

    total = 0
    valid = 0
    center_vals = []
    zones = {"left": math.inf, "center": math.inf, "right": math.inf}

    for r in range(0, height, row_step):
        row = depth_rows[r]
        for c in range(0, width, col_step):
            total += 1
            val = int(row[c])
            if val < min_mm or val > max_mm:
                continue
            valid += 1
            if c_r0 <= r <= c_r1 and c_c0 <= c <= c_c1:
                center_vals.append(val)
            zone = "left" if c < z1 else ("center" if c < z2 else "right")
            if val < zones[zone]:
                zones[zone] = val

    center_m = round(statistics.median(center_vals) / 1000.0, 3) if center_vals else None
    zones_m = {
        k: (None if math.isinf(v) else round(v / 1000.0, 3)) for k, v in zones.items()
    }
    return {
        "valid_ratio": round(valid / total, 3) if total else 0.0,
        "center_depth_m": center_m,
        "zones_m": zones_m,
    }


def parse_control_command(raw_json):
    """Parse JSON commands on /underbot/kinect/control with safe tilt bounds."""
    payload = json.loads(raw_json)
    if not isinstance(payload, dict):
        raise ValueError("Control payload must be a JSON object.")
    result = {}
    for key in ("enabled", "depth_enabled"):
        if key in payload:
            if not isinstance(payload[key], bool):
                raise ValueError(f"Control field {key!r} must be a boolean.")
            result[key] = payload[key]
    if "tilt_deg" in payload:
        tilt = payload["tilt_deg"]
        if isinstance(tilt, bool) or not isinstance(tilt, (int, float)) or not math.isfinite(tilt):
            raise ValueError("Control field 'tilt_deg' must be a finite number.")
        if tilt < MIN_TILT_DEG or tilt > MAX_TILT_DEG:
            raise ValueError(
                f"Control field 'tilt_deg' must be between {MIN_TILT_DEG} and {MAX_TILT_DEG}."
            )
        result["tilt_deg"] = float(tilt)
    return result


def encode_rgb_jpeg(rgb_array, quality=80):
    """Encode an HxWx3 RGB numpy array to JPEG bytes using OpenCV or Pillow."""
    try:
        import cv2

        bgr = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)
        ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        if not ok:
            raise RuntimeError("OpenCV JPEG encoding failed.")
        return buf.tobytes()
    except ImportError:
        from PIL import Image

        out = io.BytesIO()
        Image.fromarray(rgb_array, mode="RGB").save(out, format="JPEG", quality=int(quality))
        return out.getvalue()


def detect_available_driver(requested="auto"):
    """Return 'freenect' or 'opencv' based on installed drivers and explicit preference."""
    if requested != "auto":
        return requested
    try:
        import freenect  # noqa: F401

        return "freenect"
    except ImportError:
        pass
    try:
        import cv2  # noqa: F401

        return "opencv"
    except ImportError:
        pass
    raise RuntimeError(
        "Neither 'freenect' (libfreenect) nor 'cv2' (OpenCV) is installed. "
        "Install libfreenect Python bindings on the Pi for Kinect RGB+depth."
    )


class FreenectKinectReader:
    """Captures RGB and 16-bit millimeter depth frames from a Kinect v1 via libfreenect."""

    def __init__(self, device_index=0):
        self.device_index = device_index
        self._freenect = None

    def open(self):
        import freenect

        self._freenect = freenect

    def read_frames(self, want_depth=True):
        if self._freenect is None:
            raise RuntimeError("Freenect driver is not open.")
        rgb_res = self._freenect.sync_get_video(index=self.device_index)
        if rgb_res is None:
            raise RuntimeError("Failed to read RGB frame from Kinect (check USB power/permissions).")
        rgb = rgb_res[0]

        depth_mm = None
        if want_depth:
            depth_res = self._freenect.sync_get_depth(
                index=self.device_index, format=self._freenect.DEPTH_MM
            )
            if depth_res is not None:
                depth_mm = depth_res[0]
        return rgb, depth_mm

    def set_tilt(self, tilt_deg):
        if self._freenect is None:
            return
        ctx = self._freenect.init()
        dev = self._freenect.open_device(ctx, self.device_index)
        try:
            self._freenect.set_tilt_degs(dev, float(tilt_deg))
        finally:
            self._freenect.close_device(dev)
            self._freenect.shutdown(ctx)

    def close(self):
        if self._freenect is not None:
            try:
                self._freenect.sync_stop()
            except Exception:
                pass
            self._freenect = None


class OpenCVKinectFallbackReader:
    """RGB-only OpenCV VideoCapture fallback when libfreenect is unavailable."""

    def __init__(self, device_index=0, width=640, height=480):
        self.device_index = device_index
        self.width = width
        self.height = height
        self._cap = None

    def open(self):
        if self._cap is not None:
            return
        import cv2

        cap = cv2.VideoCapture(self.device_index)
        if not cap.isOpened():
            raise RuntimeError(f"Could not open OpenCV camera index {self.device_index}.")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self._cap = cap

    def read_frames(self, want_depth=True):
        if self._cap is None:
            raise RuntimeError("OpenCV camera is not open.")
        import cv2

        ok, bgr = self._cap.read()
        if not ok or bgr is None:
            raise RuntimeError("Failed to read frame from OpenCV camera.")
        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        return rgb, None

    def set_tilt(self, tilt_deg):
        raise RuntimeError("Tilt control requires the 'freenect' Kinect driver.")

    def close(self):
        if self._cap is not None:
            try:
                self._cap.release()
            except Exception:
                pass
            self._cap = None


def create_reader(driver, device_index=0):
    """Instantiate the selected Kinect driver."""
    if driver == "freenect":
        return FreenectKinectReader(device_index=device_index)
    if driver == "opencv":
        return OpenCVKinectFallbackReader(device_index=device_index)
    raise ValueError(f"Unsupported Kinect driver: {driver!r}")


def run_node(args):
    """Start the ROS 2 node publishing Kinect RGB, depth, CameraInfo, and status."""
    driver = detect_available_driver(args.driver)

    if args.check:
        print(
            json.dumps(
                {
                    "driver": driver,
                    "device_index": args.device_index,
                    "frame_id": args.frame_id,
                    "fps": args.fps,
                    "depth_enabled": not args.no_depth,
                    "camera_info": build_camera_info_dict(frame_id=args.frame_id),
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
    from sensor_msgs.msg import CameraInfo, CompressedImage, Image
    from std_msgs.msg import String

    rclpy.init()
    node = rclpy.create_node("underbot_pi_kinect")
    sensor_qos = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)

    rgb_pub = node.create_publisher(CompressedImage, args.rgb_topic, sensor_qos)
    depth_pub = node.create_publisher(Image, args.depth_topic, sensor_qos)
    info_pub = node.create_publisher(CameraInfo, args.camera_info_topic, sensor_qos)
    status_pub = node.create_publisher(String, args.status_topic, 1)

    reader = create_reader(driver, device_index=args.device_index)
    state = {
        "enabled": not args.start_disabled,
        "depth_enabled": not args.no_depth,
        "state": "stopped",
        "rgb_frames": 0,
        "depth_frames": 0,
        "depth_summary": {"valid_ratio": 0.0, "center_depth_m": None, "zones_m": {}},
        "last_error": "",
    }

    def apply_enabled():
        if state["enabled"]:
            try:
                reader.open()
                state["state"] = "streaming"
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
        if "depth_enabled" in updates:
            state["depth_enabled"] = updates["depth_enabled"]
        if "enabled" in updates and updates["enabled"] != state["enabled"]:
            state["enabled"] = updates["enabled"]
            apply_enabled()
        if "tilt_deg" in updates:
            try:
                reader.set_tilt(updates["tilt_deg"])
            except Exception as exc:
                state["last_error"] = f"Tilt failed: {exc}"

    node.create_subscription(String, args.control_topic, on_control, 10)
    apply_enabled()
    node.get_logger().info(
        f"Pi Kinect node ready: driver={driver}, rgb={args.rgb_topic}, "
        f"depth={args.depth_topic} (frame={args.frame_id})"
    )

    frame_period = 1.0 / max(1.0, float(args.fps))
    last_frame_mono = 0.0
    last_status_mono = 0.0
    fps = 0.0

    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.01)
            now_mono = time.monotonic()

            if (
                state["enabled"]
                and state["state"] == "streaming"
                and (now_mono - last_frame_mono) >= frame_period
            ):
                try:
                    rgb, depth_mm = reader.read_frames(want_depth=state["depth_enabled"])
                except Exception as exc:
                    state["state"] = "error"
                    state["last_error"] = str(exc)
                    reader.close()
                    rgb, depth_mm = None, None

                if rgb is not None:
                    now_ns = time.time_ns()
                    sec, nanosec = divmod(now_ns, 1_000_000_000)

                    rgb_msg = CompressedImage()
                    rgb_msg.header.stamp.sec = sec
                    rgb_msg.header.stamp.nanosec = nanosec
                    rgb_msg.header.frame_id = args.frame_id
                    rgb_msg.format = "jpeg"
                    rgb_msg.data = encode_rgb_jpeg(rgb, quality=args.jpeg_quality)
                    rgb_pub.publish(rgb_msg)
                    state["rgb_frames"] += 1

                    height, width = int(rgb.shape[0]), int(rgb.shape[1])
                    info_dict = build_camera_info_dict(
                        width=width, height=height, frame_id=args.frame_id
                    )
                    info_msg = CameraInfo()
                    info_msg.header.stamp.sec = sec
                    info_msg.header.stamp.nanosec = nanosec
                    info_msg.header.frame_id = args.frame_id
                    info_msg.width = info_dict["width"]
                    info_msg.height = info_dict["height"]
                    info_msg.distortion_model = info_dict["distortion_model"]
                    info_msg.d = info_dict["d"]
                    info_msg.k = info_dict["k"]
                    info_msg.r = info_dict["r"]
                    info_msg.p = info_dict["p"]
                    info_pub.publish(info_msg)

                    if depth_mm is not None:
                        depth_msg = Image()
                        depth_msg.header.stamp.sec = sec
                        depth_msg.header.stamp.nanosec = nanosec
                        depth_msg.header.frame_id = args.frame_id
                        depth_msg.height = int(depth_mm.shape[0])
                        depth_msg.width = int(depth_mm.shape[1])
                        depth_msg.encoding = "16UC1"
                        depth_msg.is_bigendian = 0
                        depth_msg.step = int(depth_mm.shape[1]) * 2
                        depth_msg.data = depth_mm.astype("<u2", copy=False).tobytes()
                        depth_pub.publish(depth_msg)
                        state["depth_frames"] += 1
                        state["depth_summary"] = summarize_depth_mm(depth_mm)

                    if last_frame_mono > 0.0:
                        dt = now_mono - last_frame_mono
                        if dt > 0:
                            fps = 1.0 / dt
                    last_frame_mono = now_mono

            if now_mono - last_status_mono >= 1.0:
                report = {
                    "enabled": state["enabled"],
                    "depth_enabled": state["depth_enabled"],
                    "state": state["state"],
                    "driver": driver,
                    "frame_id": args.frame_id,
                    "rgb_frames": state["rgb_frames"],
                    "depth_frames": state["depth_frames"],
                    "fps": round(fps, 2),
                    "valid_depth_ratio": state["depth_summary"]["valid_ratio"],
                    "center_depth_m": state["depth_summary"]["center_depth_m"],
                    "zones_m": state["depth_summary"]["zones_m"],
                    "calibrated": False,
                    "last_error": state["last_error"],
                }
                status_pub.publish(String(data=json.dumps(report)))
                last_status_mono = now_mono
    except KeyboardInterrupt:
        pass
    finally:
        reader.close()
        status_pub.publish(
            String(
                data=json.dumps(
                    {
                        "enabled": False,
                        "depth_enabled": False,
                        "state": "stopped",
                        "frame_id": args.frame_id,
                    }
                )
            )
        )
        node.destroy_node()
        rclpy.shutdown()


def build_arg_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Print resolved Kinect config and exit")
    parser.add_argument("--driver", choices=("auto", "freenect", "opencv"), default="auto")
    parser.add_argument("--device-index", type=int, default=0)
    parser.add_argument("--frame-id", default="camera_optical_frame")
    parser.add_argument("--fps", type=float, default=15.0)
    parser.add_argument("--jpeg-quality", type=int, default=80)
    parser.add_argument("--rgb-topic", default="/underbot/kinect/rgb/image_raw/compressed")
    parser.add_argument("--depth-topic", default="/underbot/kinect/depth/image_raw")
    parser.add_argument("--camera-info-topic", default="/underbot/kinect/camera_info")
    parser.add_argument("--control-topic", default="/underbot/kinect/control")
    parser.add_argument("--status-topic", default="/underbot/kinect/status")
    parser.add_argument("--no-depth", action="store_true", help="Stream RGB only without depth")
    parser.add_argument("--start-disabled", action="store_true", help="Start idle until enabled via control topic")
    parser.add_argument("--domain", type=int, default=None, help="Optional ROS_DOMAIN_ID override")
    parser.add_argument("--localhost-only", action="store_true", help="Restrict ROS 2 discovery to localhost")
    return parser


def main():
    args = build_arg_parser().parse_args()
    run_node(args)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
