import base64
import io
import json
import unittest
from unittest.mock import patch

from voice_proxy import VoiceBridge, synthesize, transcribe


class Response(io.BytesIO):
    def __init__(self, body, content_type="application/json"):
        super().__init__(body)
        self.headers = {"Content-Type": content_type}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def wav_bytes(payload=b"\x00\x00"):
    return b"RIFF" + (len(payload) + 4).to_bytes(4, "little") + b"WAVE" + payload


class VoiceBackendTests(unittest.TestCase):
    def test_whisper_uses_bounded_multipart_file(self):
        response = Response(b'{"text":"  hello robot  "}')
        with patch("urllib.request.urlopen", return_value=response) as call:
            self.assertEqual(
                transcribe("http://desktop:8081/inference", b"webm"),
                "hello robot",
            )
        request = call.call_args.args[0]
        self.assertEqual(request.method, "POST")
        body = request.data.decode()
        self.assertIn('name="file"; filename="speech.webm"', body)
        self.assertIn('name="response_format"', body)
        self.assertIn("json", body)
        self.assertIn(
            "multipart/form-data; boundary=", request.headers["Content-type"]
        )

    def test_whisper_rejects_bad_or_oversized_results(self):
        with patch("urllib.request.urlopen", return_value=Response(b"{}")):
            with self.assertRaises(ValueError):
                transcribe("http://desktop/inference", b"webm")
        with self.assertRaises(ValueError):
            transcribe("http://desktop/inference", b"")
        with self.assertRaises(ValueError):
            transcribe("http://desktop/inference", b"x" * 4_000_001)

    def test_kokoro_uses_json_and_returns_wav(self):
        audio = wav_bytes()
        response = Response(audio, "audio/wav")
        with patch("urllib.request.urlopen", return_value=response) as call:
            self.assertEqual(synthesize("http://desktop:8082/tts", " Hello "), audio)
        request = call.call_args.args[0]
        self.assertEqual(json.loads(request.data), {"text": "Hello"})
        self.assertEqual(request.headers["Content-type"], "application/json")

    def test_kokoro_rejects_non_audio_reply(self):
        response = Response(b'{"error":"offline"}', "application/json")
        with patch("urllib.request.urlopen", return_value=response):
            with self.assertRaises(ValueError):
                synthesize("http://desktop/tts", "Hello")


class FakeClient:
    def __init__(self, messages):
        self.messages = messages
        self.sent = []

    def __aiter__(self):
        self.iterator = iter(self.messages)
        return self

    async def __anext__(self):
        try:
            return next(self.iterator)
        except StopIteration as error:
            raise StopAsyncIteration from error

    async def send(self, message):
        self.sent.append(json.loads(message))


class VoiceBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_transcribe_and_speak_protocol(self):
        client = FakeClient(
            [
                json.dumps(
                    {
                        "type": "transcribe",
                        "audio": base64.b64encode(b"webm").decode(),
                    }
                ),
                json.dumps({"type": "speak", "text": "Ready"}),
            ]
        )
        audio = wav_bytes(b"speech")
        with patch("voice_proxy.transcribe", return_value="move robot one"), patch(
            "voice_proxy.synthesize", return_value=audio
        ):
            await VoiceBridge("http://whisper", "http://kokoro").handle(client)
        self.assertEqual(
            client.sent[0], {"type": "transcription", "text": "move robot one"}
        )
        self.assertEqual(client.sent[1]["type"], "audio_chunk")
        self.assertEqual(base64.b64decode(client.sent[1]["audio"]), audio)
        self.assertEqual(client.sent[2], {"type": "done"})

    async def test_no_speech_and_failure_are_explicit(self):
        client = FakeClient(
            [
                json.dumps(
                    {
                        "type": "transcribe",
                        "audio": base64.b64encode(b"webm").decode(),
                    }
                ),
                json.dumps({"type": "speak", "text": "Ready"}),
            ]
        )
        with patch("voice_proxy.transcribe", return_value=""), patch(
            "voice_proxy.synthesize", side_effect=TimeoutError
        ):
            await VoiceBridge("http://whisper", "http://kokoro").handle(client)
        self.assertEqual(client.sent[0], {"type": "no_speech"})
        self.assertEqual(client.sent[1]["type"], "error")
        self.assertIn("Kokoro request failed", client.sent[1]["message"])


if __name__ == "__main__":
    unittest.main()
