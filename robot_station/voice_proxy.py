"""Bridge Foxglove microphone turns to desktop Whisper and Kokoro services."""

import argparse
import asyncio
import base64
import binascii
import json
import secrets
import urllib.request

from websockets.asyncio.server import serve


MAX_AUDIO_BYTES = 4_000_000
MAX_TRANSCRIPT_BYTES = 64_000
MAX_TRANSCRIPT_CHARS = 4_000
MAX_TTS_TEXT_CHARS = 2_000
MAX_WAV_BYTES = 16_000_000


def _read_bounded(response, limit):
    """Read at most ``limit`` bytes and fail rather than truncating a reply."""

    body = response.read(limit + 1)
    if len(body) > limit:
        raise ValueError("Voice service response exceeded its size limit")
    return body


def _multipart_audio(audio, boundary):
    """Build the standard Whisper ``/inference`` multipart request body."""

    marker = boundary.encode("ascii")
    return b"".join(
        (
            b"--" + marker + b"\r\n",
            b'Content-Disposition: form-data; name="file"; filename="speech.webm"\r\n',
            b"Content-Type: audio/webm\r\n\r\n",
            audio,
            b"\r\n--" + marker + b"\r\n",
            b'Content-Disposition: form-data; name="response_format"\r\n\r\n',
            b"json\r\n",
            b"--" + marker + b"--\r\n",
        )
    )


def transcribe(whisper_url, audio, timeout=120):
    """Return text transcribed from one WebM recording by Whisper."""

    if not isinstance(audio, bytes) or not 1 <= len(audio) <= MAX_AUDIO_BYTES:
        raise ValueError("Microphone recording is missing or too large")
    boundary = "underbot-" + secrets.token_hex(12)
    request = urllib.request.Request(
        whisper_url,
        data=_multipart_audio(audio, boundary),
        headers={
            "Accept": "application/json",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = _read_bounded(response, MAX_TRANSCRIPT_BYTES)
    payload = json.loads(raw)
    text = payload.get("text") if isinstance(payload, dict) else None
    if not isinstance(text, str):
        raise ValueError("Whisper returned no transcript field")
    text = text.strip()
    if len(text) > MAX_TRANSCRIPT_CHARS:
        raise ValueError("Whisper transcript exceeded its size limit")
    return text


def synthesize(kokoro_url, text, timeout=120):
    """Return one bounded WAV generated from text by Kokoro."""

    if not isinstance(text, str) or not 1 <= len(text.strip()) <= MAX_TTS_TEXT_CHARS:
        raise ValueError("Speech text is missing or too large")
    request = urllib.request.Request(
        kokoro_url,
        data=json.dumps({"text": text.strip()}).encode("utf-8"),
        headers={"Accept": "audio/wav", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        wav = _read_bounded(response, MAX_WAV_BYTES)
        content_type = response.headers.get("Content-Type", "").lower()
    # Checking both the media type and RIFF header prevents an HTML/JSON error
    # page from being handed to the browser as playable audio.
    if not content_type.startswith("audio/") or not (
        len(wav) >= 12 and wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    ):
        raise ValueError("Kokoro returned invalid WAV audio")
    return wav


class VoiceBridge:
    """Handle the small JSON protocol used by the Foxglove custom panel."""

    def __init__(self, whisper_url, kokoro_url):
        self.whisper_url = whisper_url
        self.kokoro_url = kokoro_url

    async def handle(self, client):
        async for raw_message in client:
            message = {}
            try:
                message = json.loads(raw_message)
                if not isinstance(message, dict):
                    raise ValueError("Voice message must be a JSON object")
                message_type = message.get("type")
                if message_type == "transcribe":
                    encoded = message.get("audio")
                    if not isinstance(encoded, str):
                        raise ValueError("Audio must be base64 text")
                    try:
                        audio = base64.b64decode(encoded, validate=True)
                    except (binascii.Error, ValueError) as error:
                        raise ValueError("Audio is not valid base64") from error
                    transcript = await asyncio.to_thread(
                        transcribe, self.whisper_url, audio
                    )
                    await client.send(
                        json.dumps(
                            {"type": "transcription", "text": transcript}
                            if transcript
                            else {"type": "no_speech"}
                        )
                    )
                elif message_type == "speak":
                    wav = await asyncio.to_thread(
                        synthesize, self.kokoro_url, message.get("text")
                    )
                    await client.send(
                        json.dumps(
                            {
                                "type": "audio_chunk",
                                "audio": base64.b64encode(wav).decode("ascii"),
                            }
                        )
                    )
                    await client.send(json.dumps({"type": "done"}))
                else:
                    raise ValueError("Unsupported voice message")
            except Exception as error:
                message_type = (
                    message.get("type") if isinstance(message, dict) else None
                )
                service = {
                    "transcribe": "Whisper",
                    "speak": "Kokoro",
                }.get(message_type, "Voice bridge")
                await client.send(
                    json.dumps(
                        {
                            "type": "error",
                            "message": f"{service} request failed: {type(error).__name__}",
                        }
                    )
                )


async def run_server(port, whisper_url, kokoro_url):
    """Run the browser-facing voice bridge on loopback only."""

    bridge = VoiceBridge(whisper_url, kokoro_url)
    async with serve(
        bridge.handle,
        "127.0.0.1",
        port,
        max_size=6_000_000,
        ping_interval=20,
    ):
        print(
            f"Voice bridge: ws://127.0.0.1:{port}/ws/stream -> "
            f"Whisper {whisper_url}; Kokoro {kokoro_url}",
            flush=True,
        )
        await asyncio.Future()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18443)
    parser.add_argument(
        "--whisper-url", default="http://100.91.10.61:8081/inference"
    )
    parser.add_argument("--kokoro-url", default="http://100.91.10.61:8082/tts")
    args = parser.parse_args()
    asyncio.run(run_server(args.port, args.whisper_url, args.kokoro_url))


if __name__ == "__main__":
    main()
