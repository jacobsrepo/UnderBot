#!/usr/bin/env python3
"""Warm KittenTTS v0.8 (pure CPU ONNX) HTTP service on 127.0.0.1:8082."""

import io
import json
import os
import re
import threading
import wave
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import espeakng_loader
from phonemizer.backend.espeak.wrapper import EspeakWrapper

EspeakWrapper.set_library(espeakng_loader.get_library_path())
os.environ["ESPEAK_DATA_PATH"] = espeakng_loader.get_data_path()
if hasattr(EspeakWrapper, "set_data_path"):
    EspeakWrapper.set_data_path(espeakng_loader.get_data_path())

import numpy as np
import onnxruntime as ort
import phonemizer
from huggingface_hub import hf_hub_download

HOST = os.environ.get("TTS_HOST", "127.0.0.1")
PORT = int(os.environ.get("TTS_PORT", "8082"))
MODEL_NAME = os.environ.get("KITTEN_MODEL", "KittenML/kitten-tts-micro-0.8")
DEFAULT_VOICE = os.environ.get("KITTEN_VOICE", "Jasper")
DEFAULT_SPEED = float(os.environ.get("KITTEN_SPEED", "1.0"))
SAMPLE_RATE = 24000

SYMBOLS = list(
    '$;:,.!?¡¿—…"«»"" '
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    "ɑɐɒæɓʙβɔɕçɗɖðʤəɘɚɛɜɝɞɟʄɡɠɢʛɦɧħɥʜɨɪʝɭɬɫɮʟɱɯɰŋɳɲɴøɵɸθœɶʘɹɺɾɻʀʁɽʂʃʈʧʉʊʋⱱʌɣɤʍχʎʏʑʐʒʔʡʕʢǀǁǂǃˈˌːˑʼʴʰʱʲʷˠˤ˞↓↑→↗↘'̩'ᵻ"
)
SYMBOL_MAP = {c: i for i, c in enumerate(SYMBOLS)}

_cfg_path = hf_hub_download(MODEL_NAME, "config.json")
_cfg = json.loads(open(_cfg_path, encoding="utf-8").read())
_model_path = hf_hub_download(MODEL_NAME, _cfg["model_file"])
_voices_path = hf_hub_download(MODEL_NAME, _cfg["voices"])

_voices = np.load(_voices_path)
_voice_aliases = _cfg.get("voice_aliases", {})
_speed_priors = _cfg.get("speed_priors", {})
_available_voices = list(_voice_aliases.keys()) or list(_voices.files)

_sess_opts = ort.SessionOptions()
_sess_opts.intra_op_num_threads = 4
_session = ort.InferenceSession(_model_path, sess_options=_sess_opts, providers=["CPUExecutionProvider"])
_phonemizer = phonemizer.backend.EspeakBackend(
    language="en-us", preserve_punctuation=True, with_stress=True
)
_lock = threading.Lock()


def _chunk_text(text: str, max_len: int = 260) -> list:
    parts = []
    for sent in re.split(r"(?<=[.!?])\s+", text.strip()):
        sent = sent.strip()
        if not sent:
            continue
        if len(sent) <= max_len:
            parts.append(sent)
            continue
        words = sent.split()
        cur = ""
        for w in words:
            if cur and len(cur) + 1 + len(w) > max_len:
                parts.append(cur)
                cur = w
            else:
                cur = f"{cur} {w}".strip()
        if cur:
            parts.append(cur)
    return parts or [text.strip()]


def _synth_chunk(chunk: str, voice_key: str, speed: float) -> np.ndarray:
    ph = _phonemizer.phonemize([chunk])[0]
    ph_toks = " ".join(re.findall(r"\w+|[^\w\s]", ph))
    ids = [0] + [SYMBOL_MAP[c] for c in ph_toks if c in SYMBOL_MAP] + [10, 0]
    ref_id = min(len(chunk), _voices[voice_key].shape[0] - 1)
    ref_s = _voices[voice_key][ref_id : ref_id + 1]
    out = _session.run(
        None,
        {
            "input_ids": np.array([ids], dtype=np.int64),
            "style": ref_s,
            "speed": np.array([speed], dtype=np.float32),
        },
    )[0]
    audio = np.asarray(out, dtype=np.float32).reshape(-1)
    if audio.shape[0] > 5000:
        audio = audio[:-5000]
    return audio


def synthesize_wav(text: str, voice: str = DEFAULT_VOICE, speed: float = DEFAULT_SPEED) -> bytes:
    vkey = _voice_aliases.get(voice, voice)
    if vkey not in _voices.files:
        vkey = _voice_aliases.get(DEFAULT_VOICE, "expr-voice-2-m")
    sp = float(speed) * float(_speed_priors.get(vkey, 1.0))

    chunks = _chunk_text(text)
    with _lock:
        pieces = [_synth_chunk(c, vkey, sp) for c in chunks]
    audio = np.concatenate(pieces) if len(pieces) > 1 else pieces[0]
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2")

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


# Warm up ONNX + phonemizer on startup
synthesize_wav("Ready.")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _send(self, status: int, content_type: str, body: bytes):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?", 1)[0] == "/health":
            payload = json.dumps({
                "ok": True,
                "model": MODEL_NAME,
                "voice": DEFAULT_VOICE,
                "available_voices": _available_voices,
                "sample_rate": SAMPLE_RATE,
            }).encode("utf-8")
            self._send(HTTPStatus.OK, "application/json; charset=utf-8", payload)
            return
        self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"not_found"}')

    def do_POST(self):
        if self.path.split("?", 1)[0] != "/tts":
            self._send(HTTPStatus.NOT_FOUND, "application/json", b'{"error":"not_found"}')
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(min(length, 32768))
            data = json.loads(raw.decode("utf-8"))
            text = str(data.get("text") or "").strip()
            voice = str(data.get("voice") or DEFAULT_VOICE)
            speed = float(data.get("speed") or DEFAULT_SPEED)
        except Exception:
            self._send(HTTPStatus.BAD_REQUEST, "application/json", b'{"error":"invalid_json"}')
            return
        if not text:
            self._send(HTTPStatus.BAD_REQUEST, "application/json", b'{"error":"empty_text"}')
            return
        try:
            wav_bytes = synthesize_wav(text, voice=voice, speed=speed)
            self._send(HTTPStatus.OK, "audio/wav", wav_bytes)
        except Exception as exc:
            err = json.dumps({"error": str(exc)}).encode("utf-8")
            self._send(HTTPStatus.INTERNAL_SERVER_ERROR, "application/json", err)


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    srv = ReusableThreadingHTTPServer((HOST, PORT), Handler)
    print(f"KittenTTS v0.8 listening on http://{HOST}:{PORT} model={MODEL_NAME} voice={DEFAULT_VOICE}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
