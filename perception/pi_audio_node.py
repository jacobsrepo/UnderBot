"""Pi-side ROS 2 node linking a local microphone and speaker to ROS 2 audio topics."""

import argparse
import json
import math
import os
import queue
import struct
import subprocess
import sys
import threading
import time

SUPPORTED_RATES = (8000, 16000, 24000, 32000, 44100, 48000)
MAX_AUDIO_PACKET_BYTES = 192000  # ~1s of 48 kHz stereo PCM16; prevents unbounded memory use.
STALE_FRAME_NS = 500_000_000  # Drop mic chunks older than 0.5s rather than building latency.


def list_pulse_devices(kind):
    """Return parsed JSON list of PulseAudio 'sources' or 'sinks' via pactl."""
    if kind not in ("sources", "sinks"):
        raise ValueError(f"Unsupported PulseAudio device kind: {kind}")
    output = subprocess.check_output(["pactl", "-f", "json", "list", kind], timeout=8)
    return json.loads(output)


def get_default_pulse_device(kind):
    """Return the default PulseAudio source or sink name, or None if unavailable."""
    cmd = "get-default-source" if kind == "sources" else "get-default-sink"
    try:
        name = subprocess.check_output(["pactl", cmd], timeout=5, text=True).strip()
    except (subprocess.SubprocessError, OSError):
        return None
    return name or None


def select_source(requested=None, allow_monitor=False, sources=None, default_name=None):
    """Pick a PulseAudio microphone source; rejects speaker .monitor sources by default."""
    all_sources = list_pulse_devices("sources") if sources is None else sources
    usable = [
        s for s in all_sources if allow_monitor or not s.get("name", "").endswith(".monitor")
    ]

    if requested:
        exact = [s for s in usable if s.get("name") == requested]
        if exact:
            return exact[0]["name"]
        needle = requested.casefold()
        matches = [
            s
            for s in usable
            if needle in s.get("name", "").casefold()
            or needle in s.get("description", "").casefold()
        ]
        if len(matches) == 1:
            return matches[0]["name"]
        if not matches:
            raise RuntimeError(
                f"No microphone source matched {requested!r}. Run with --list to inspect devices."
            )
        names = ", ".join(s.get("name", "") for s in matches)
        raise RuntimeError(f"Multiple microphone sources matched {requested!r}: {names}")

    default = get_default_pulse_device("sources") if default_name is None else default_name
    if default:
        for s in usable:
            if s.get("name") == default:
                return default
        if not allow_monitor and default.endswith(".monitor"):
            # Fall back to a real non-monitor source if the default is a speaker monitor.
            if usable:
                return usable[0]["name"]
            raise RuntimeError(
                "Default source is a speaker monitor and no physical microphone was found. "
                "Connect a microphone or pass --allow-monitor for loopback testing."
            )

    if usable:
        return usable[0]["name"]
    raise RuntimeError("No PulseAudio microphone source found. Run with --list to inspect devices.")


def select_sink(requested=None, sinks=None, default_name=None):
    """Pick a PulseAudio speaker sink by exact name, substring, or system default."""
    all_sinks = list_pulse_devices("sinks") if sinks is None else sinks
    if not all_sinks:
        raise RuntimeError("No PulseAudio speaker sink found. Run with --list to inspect devices.")

    if requested:
        exact = [s for s in all_sinks if s.get("name") == requested]
        if exact:
            return exact[0]["name"]
        needle = requested.casefold()
        matches = [
            s
            for s in all_sinks
            if needle in s.get("name", "").casefold()
            or needle in s.get("description", "").casefold()
        ]
        if len(matches) == 1:
            return matches[0]["name"]
        if not matches:
            raise RuntimeError(
                f"No speaker sink matched {requested!r}. Run with --list to inspect devices."
            )
        names = ", ".join(s.get("name", "") for s in matches)
        raise RuntimeError(f"Multiple speaker sinks matched {requested!r}: {names}")

    default = get_default_pulse_device("sinks") if default_name is None else default_name
    if default:
        for s in all_sinks:
            if s.get("name") == default:
                return default

    return all_sinks[0]["name"]


def pcm16_rms(data):
    """Compute normalized RMS amplitude (0.0 to 1.0) for little-endian signed 16-bit PCM."""
    sample_count = len(data) // 2
    if sample_count == 0:
        return 0.0
    samples = struct.unpack(f"<{sample_count}h", data[: sample_count * 2])
    mean_sq = sum(s * s for s in samples) / sample_count
    return math.sqrt(mean_sq) / 32768.0


def validate_playback_packet(
    audio_format, sample_rate, channels, data, expected_rate, expected_channels
):
    """Validate an incoming RawAudio packet before writing it to the speaker pipeline."""
    if audio_format != "pcm-s16":
        return False, f"Unsupported audio format {audio_format!r}; expected 'pcm-s16'."
    if sample_rate != expected_rate:
        return False, f"Sample rate mismatch: got {sample_rate} Hz, expected {expected_rate} Hz."
    if channels != expected_channels:
        return False, f"Channel mismatch: got {channels}, expected {expected_channels}."
    if not data:
        return False, "Empty audio payload."
    if len(data) > MAX_AUDIO_PACKET_BYTES:
        return False, f"Audio packet exceeds {MAX_AUDIO_PACKET_BYTES} byte limit."
    frame_bytes = 2 * expected_channels
    if len(data) % frame_bytes != 0:
        return False, f"PCM16 payload length {len(data)} is not aligned to {frame_bytes} bytes."
    return True, ""


def parse_control_command(raw_json):
    """Parse a JSON control message into optional boolean mic_enabled/speaker_enabled flags."""
    payload = json.loads(raw_json)
    if not isinstance(payload, dict):
        raise ValueError("Control payload must be a JSON object.")
    result = {}
    for key in ("mic_enabled", "speaker_enabled"):
        if key in payload:
            if not isinstance(payload[key], bool):
                raise ValueError(f"Control field {key!r} must be a boolean.")
            result[key] = payload[key]
    return result


def build_parec_command(source, rate, channels, latency_ms=40):
    """Construct the parec CLI command for raw PCM16 microphone capture."""
    return [
        "parec",
        f"--device={source}",
        "--raw",
        "--format=s16le",
        f"--rate={rate}",
        f"--channels={channels}",
        f"--latency-msec={latency_ms}",
    ]


def build_paplay_command(sink, rate, channels, latency_ms=40):
    """Construct the paplay CLI command for raw PCM16 speaker playback."""
    return [
        "paplay",
        f"--device={sink}",
        "--raw",
        "--format=s16le",
        f"--rate={rate}",
        f"--channels={channels}",
        f"--latency-msec={latency_ms}",
    ]


def _terminate_process(proc):
    if proc is None:
        return
    if proc.stdin:
        try:
            proc.stdin.close()
        except OSError:
            pass
    if proc.stdout:
        try:
            proc.stdout.close()
        except OSError:
            pass
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=1.0)


class MicrophoneStream:
    """Streams live PCM16 frames from PulseAudio parec into a bounded queue without recording."""

    def __init__(self, source, rate=16000, channels=1, chunk_ms=20):
        self.source = source
        self.rate = rate
        self.channels = channels
        self.chunk_bytes = max(2 * channels, (rate * channels * 2 * chunk_ms) // 1000)
        self.packets = queue.Queue(maxsize=10)
        self.dropped = 0
        self.state = "stopped"
        self.last_error = ""
        self._proc = None
        self._thread = None
        self._stop_event = threading.Event()

    def start(self):
        if self._proc is not None and self._proc.poll() is None:
            return
        self._stop_event.clear()
        self.last_error = ""
        cmd = build_parec_command(self.source, self.rate, self.channels)
        self._proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        self.state = "capturing"
        self._thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._thread.start()

    def _reader_loop(self):
        proc = self._proc
        try:
            while not self._stop_event.is_set() and proc and proc.stdout:
                chunk = proc.stdout.read(self.chunk_bytes)
                if not chunk:
                    break
                stamp = time.time_ns()
                try:
                    self.packets.put_nowait((stamp, chunk))
                except queue.Full:
                    self.dropped += 1
        except OSError as exc:
            self.last_error = str(exc)
        finally:
            if not self._stop_event.is_set():
                self.state = "error" if self.last_error else "stopped"

    def stop(self):
        self._stop_event.set()
        _terminate_process(self._proc)
        self._proc = None
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        while not self.packets.empty():
            try:
                self.packets.get_nowait()
            except queue.Empty:
                break
        self.state = "stopped"


class SpeakerStream:
    """Writes validated PCM16 packets to PulseAudio paplay on a dedicated writer thread."""

    def __init__(self, sink, rate=16000, channels=1):
        self.sink = sink
        self.rate = rate
        self.channels = channels
        self.packets = queue.Queue(maxsize=25)
        self.dropped = 0
        self.played = 0
        self.state = "stopped"
        self.last_error = ""
        self._proc = None
        self._thread = None
        self._stop_event = threading.Event()

    def start(self):
        if self._proc is not None and self._proc.poll() is None:
            return
        self._stop_event.clear()
        self.last_error = ""
        cmd = build_paplay_command(self.sink, self.rate, self.channels)
        self._proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        self.state = "ready"
        self._thread = threading.Thread(target=self._writer_loop, daemon=True)
        self._thread.start()

    def enqueue(self, pcm_bytes):
        """Queue PCM16 bytes for non-blocking playback; drops if queue is full or stopped."""
        if self.state not in ("ready", "playing"):
            self.dropped += 1
            return False
        try:
            self.packets.put_nowait(pcm_bytes)
            return True
        except queue.Full:
            self.dropped += 1
            return False

    def _writer_loop(self):
        proc = self._proc
        try:
            while not self._stop_event.is_set() and proc and proc.stdin:
                try:
                    chunk = self.packets.get(timeout=0.2)
                except queue.Empty:
                    if self.state == "playing":
                        self.state = "ready"
                    continue
                self.state = "playing"
                proc.stdin.write(chunk)
                proc.stdin.flush()
                self.played += 1
        except (BrokenPipeError, OSError) as exc:
            self.last_error = str(exc)
            if not self._stop_event.is_set():
                self.state = "error"

    def stop(self):
        self._stop_event.set()
        _terminate_process(self._proc)
        self._proc = None
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None
        while not self.packets.empty():
            try:
                self.packets.get_nowait()
            except queue.Empty:
                break
        self.state = "stopped"


def print_devices():
    """Print available PulseAudio microphones and speakers for device selection."""
    sources = list_pulse_devices("sources")
    sinks = list_pulse_devices("sinks")
    default_source = get_default_pulse_device("sources")
    default_sink = get_default_pulse_device("sinks")

    print("Microphones (PulseAudio sources):")
    for s in sources:
        name = s.get("name", "")
        desc = s.get("description", "")
        tag = []
        if name == default_source:
            tag.append("DEFAULT")
        if name.endswith(".monitor"):
            tag.append("MONITOR")
        suffix = f" [{' '.join(tag)}]" if tag else ""
        print(f"  - {name}  ({desc}){suffix}")

    print("\nSpeakers (PulseAudio sinks):")
    for s in sinks:
        name = s.get("name", "")
        desc = s.get("description", "")
        suffix = " [DEFAULT]" if name == default_sink else ""
        print(f"  - {name}  ({desc}){suffix}")


def run_node(args):
    """Start the ROS 2 node connecting the Pi microphone and speaker to ROS topics."""
    source = select_source(args.source, allow_monitor=args.allow_monitor)
    sink = select_sink(args.sink)

    if args.check:
        print(
            json.dumps(
                {
                    "source": source,
                    "sink": sink,
                    "sample_rate": args.rate,
                    "channels": args.channels,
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
    from foxglove_msgs.msg import RawAudio
    from rclpy.qos import QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String

    rclpy.init()
    node = rclpy.create_node("underbot_pi_audio")

    audio_qos = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)
    mic_pub = node.create_publisher(RawAudio, args.mic_topic, audio_qos)
    status_pub = node.create_publisher(String, args.status_topic, 1)

    mic = MicrophoneStream(source=source, rate=args.rate, channels=args.channels)
    speaker = SpeakerStream(sink=sink, rate=args.rate, channels=args.channels)

    state = {
        "mic_enabled": not args.no_mic,
        "speaker_enabled": not args.no_speaker,
        "mic_packets": 0,
        "last_rms": 0.0,
        "last_error": "",
    }

    def apply_stream_state():
        if state["mic_enabled"]:
            mic.start()
        else:
            mic.stop()
        if state["speaker_enabled"]:
            speaker.start()
        else:
            speaker.stop()

    def on_speaker_audio(msg):
        if not state["speaker_enabled"]:
            return
        payload = bytes(msg.data)
        ok, reason = validate_playback_packet(
            msg.format,
            int(msg.sample_rate),
            int(msg.number_of_channels),
            payload,
            args.rate,
            args.channels,
        )
        if not ok:
            speaker.dropped += 1
            state["last_error"] = reason
            return
        speaker.enqueue(payload)

    def on_control(msg):
        try:
            updates = parse_control_command(msg.data)
        except (json.JSONDecodeError, ValueError) as exc:
            state["last_error"] = f"Invalid control message: {exc}"
            return
        changed = False
        for key in ("mic_enabled", "speaker_enabled"):
            if key in updates and state[key] != updates[key]:
                state[key] = updates[key]
                changed = True
        if changed:
            apply_stream_state()

    node.create_subscription(RawAudio, args.speaker_topic, on_speaker_audio, audio_qos)
    node.create_subscription(String, args.control_topic, on_control, 10)

    apply_stream_state()
    node.get_logger().info(
        f"Pi audio node ready: mic={source} -> {args.mic_topic}, "
        f"speaker={sink} <- {args.speaker_topic} ({args.rate} Hz, {args.channels}ch)"
    )

    last_status = 0.0
    try:
        while rclpy.ok():
            rclpy.spin_once(node, timeout_sec=0.02)

            if state["mic_enabled"]:
                try:
                    stamp, data = mic.packets.get_nowait()
                except queue.Empty:
                    data = None
                if data is not None:
                    if time.time_ns() - stamp > STALE_FRAME_NS:
                        mic.dropped += 1
                    else:
                        msg = RawAudio()
                        msg.timestamp.sec, msg.timestamp.nanosec = divmod(stamp, 1_000_000_000)
                        msg.data = data
                        msg.format = "pcm-s16"
                        msg.sample_rate = args.rate
                        msg.number_of_channels = args.channels
                        mic_pub.publish(msg)
                        state["mic_packets"] += 1
                        state["last_rms"] = pcm16_rms(data)

            now = time.monotonic()
            if now - last_status >= 1.0:
                report = {
                    "mic_enabled": state["mic_enabled"],
                    "speaker_enabled": state["speaker_enabled"],
                    "mic_state": mic.state,
                    "speaker_state": speaker.state,
                    "source": source,
                    "sink": sink,
                    "sample_rate": args.rate,
                    "channels": args.channels,
                    "mic_packets": state["mic_packets"],
                    "speaker_packets": speaker.played,
                    "mic_dropped": mic.dropped,
                    "speaker_dropped": speaker.dropped,
                    "rms": round(state["last_rms"], 5),
                    "last_error": state["last_error"] or mic.last_error or speaker.last_error,
                    "recording": False,
                }
                status_pub.publish(String(data=json.dumps(report)))
                last_status = now
    except KeyboardInterrupt:
        pass
    finally:
        mic.stop()
        speaker.stop()
        status_pub.publish(
            String(
                data=json.dumps(
                    {
                        "mic_enabled": False,
                        "speaker_enabled": False,
                        "mic_state": "stopped",
                        "speaker_state": "stopped",
                        "recording": False,
                    }
                )
            )
        )
        node.destroy_node()
        rclpy.shutdown()


def build_arg_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="List PulseAudio sources and sinks")
    parser.add_argument("--check", action="store_true", help="Print resolved devices and exit")
    parser.add_argument("--source", default=None, help="PulseAudio source name or substring")
    parser.add_argument("--sink", default=None, help="PulseAudio sink name or substring")
    parser.add_argument(
        "--allow-monitor",
        action="store_true",
        help="Allow .monitor sources as microphone input (loopback testing only)",
    )
    parser.add_argument("--rate", type=int, choices=SUPPORTED_RATES, default=16000)
    parser.add_argument("--channels", type=int, choices=(1, 2), default=1)
    parser.add_argument("--mic-topic", default="/underbot/audio/mic")
    parser.add_argument("--speaker-topic", default="/underbot/audio/speaker")
    parser.add_argument("--control-topic", default="/underbot/audio/control")
    parser.add_argument("--status-topic", default="/underbot/audio/status")
    parser.add_argument("--no-mic", action="store_true", help="Start with microphone disabled")
    parser.add_argument("--no-speaker", action="store_true", help="Start with speaker disabled")
    parser.add_argument("--domain", type=int, default=None, help="Optional ROS_DOMAIN_ID override")
    parser.add_argument(
        "--localhost-only",
        action="store_true",
        help="Restrict ROS 2 discovery to localhost",
    )
    return parser


def main():
    args = build_arg_parser().parse_args()
    if args.list:
        print_devices()
        return
    run_node(args)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
