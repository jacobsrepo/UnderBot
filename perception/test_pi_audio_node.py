"""Portable unit tests for the Pi microphone and speaker ROS 2 audio node."""

import struct
import unittest

import pi_audio_node as node


class DeviceSelectionTests(unittest.TestCase):
    def test_select_source_rejects_monitor_by_default(self):
        sources = [
            {"name": "auto_null.monitor", "description": "Monitor of Dummy Output"},
        ]
        with self.assertRaisesRegex(RuntimeError, "speaker monitor"):
            node.select_source(sources=sources, default_name="auto_null.monitor")

    def test_select_source_falls_back_from_monitor_default_to_real_mic(self):
        sources = [
            {"name": "mac_speaker.monitor", "description": "Monitor of MacBook_Speakers"},
            {"name": "mac_mic", "description": "MacBook_Microphone"},
        ]
        chosen = node.select_source(sources=sources, default_name="mac_speaker.monitor")
        self.assertEqual(chosen, "mac_mic")

    def test_select_source_matches_substring(self):
        sources = [
            {"name": "alsa_input.usb-046d_Webcam", "description": "USB Microphone"},
            {"name": "mac_mic", "description": "MacBook_Microphone"},
        ]
        self.assertEqual(node.select_source("usb", sources=sources), "alsa_input.usb-046d_Webcam")

    def test_select_source_allows_monitor_when_explicitly_enabled(self):
        sources = [{"name": "auto_null.monitor", "description": "Monitor"}]
        chosen = node.select_source(
            allow_monitor=True, sources=sources, default_name="auto_null.monitor"
        )
        self.assertEqual(chosen, "auto_null.monitor")

    def test_select_sink_uses_default_or_substring(self):
        sinks = [
            {"name": "alsa_output.platform-bcm2835", "description": "Built-in Audio"},
            {"name": "mac_speaker", "description": "MacBook_Speakers"},
        ]
        self.assertEqual(
            node.select_sink(sinks=sinks, default_name="mac_speaker"),
            "mac_speaker",
        )
        self.assertEqual(
            node.select_sink("built-in", sinks=sinks),
            "alsa_output.platform-bcm2835",
        )


class PacketAndControlTests(unittest.TestCase):
    def test_pcm16_rms_silence_and_full_scale(self):
        self.assertEqual(node.pcm16_rms(b""), 0.0)
        self.assertEqual(node.pcm16_rms(b"\x00\x00" * 10), 0.0)
        loud = struct.pack("<4h", 16384, -16384, 16384, -16384)
        self.assertAlmostEqual(node.pcm16_rms(loud), 0.5, places=4)

    def test_validate_playback_packet_accepts_valid_pcm16(self):
        pcm = struct.pack("<8h", *([1000] * 8))
        ok, reason = node.validate_playback_packet("pcm-s16", 16000, 1, pcm, 16000, 1)
        self.assertTrue(ok)
        self.assertEqual(reason, "")

    def test_validate_playback_packet_rejects_bad_format_or_rate(self):
        pcm = b"\x00\x00\x00\x00"
        ok, reason = node.validate_playback_packet("opus", 16000, 1, pcm, 16000, 1)
        self.assertFalse(ok)
        self.assertIn("pcm-s16", reason)

        ok, reason = node.validate_playback_packet("pcm-s16", 48000, 1, pcm, 16000, 1)
        self.assertFalse(ok)
        self.assertIn("Sample rate mismatch", reason)

        ok, reason = node.validate_playback_packet("pcm-s16", 16000, 1, b"\x00\x01\x02", 16000, 1)
        self.assertFalse(ok)
        self.assertIn("not aligned", reason)

    def test_parse_control_command(self):
        self.assertEqual(
            node.parse_control_command('{"mic_enabled": false, "speaker_enabled": true}'),
            {"mic_enabled": False, "speaker_enabled": True},
        )
        with self.assertRaises(ValueError):
            node.parse_control_command('{"mic_enabled": "yes"}')
        with self.assertRaises(ValueError):
            node.parse_control_command("[]")

    def test_pulse_commands_match_expected_flags(self):
        rec_cmd = node.build_parec_command("mac_mic", 16000, 1)
        self.assertEqual(rec_cmd[0], "parec")
        self.assertIn("--device=mac_mic", rec_cmd)
        self.assertIn("--rate=16000", rec_cmd)
        self.assertIn("--channels=1", rec_cmd)

        play_cmd = node.build_paplay_command("mac_speaker", 16000, 1)
        self.assertEqual(play_cmd[0], "paplay")
        self.assertIn("--device=mac_speaker", play_cmd)
        self.assertIn("--rate=16000", play_cmd)
        self.assertIn("--channels=1", play_cmd)


if __name__ == "__main__":
    unittest.main()
