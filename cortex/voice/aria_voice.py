# %USERPROFILE%\AISuite\aria_voice\aria_voice.py
"""Aria Base ears + voice for JARVIS. One small process, no Docker (Docker's VM eats 2-4 GB of a 16 GB box).

POST /v1/audio/transcriptions   OpenAI-style: multipart "file" (wav) -> {"text": "..."}   faster-whisper
POST /v1/audio/speech           OpenAI-style: {"input": "...", "voice": "bm_george"} -> audio/wav   kokoro-onnx
GET  /health                    {"ok": true, "stt": "cuda"|"cpu"|"off", "tts": true|false}

python aria_voice.py --host 100.x.y.z         your Aria Tailscale IP (tailscale ip -4). Never 0.0.0.0.
python aria_voice.py --host 100.x.y.z --cpu   keep whisper off the GPU (leave all VRAM to Ollama)
python aria_voice.py --check                  what loads, and on what
"""
import argparse
import email
import email.policy
import ipaddress
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

import voice_engines as ve

HERE = Path(__file__).resolve().parent
MAX_UPLOAD = 4 * 1024 * 1024  # ~2 min of 16 kHz wav, JARVIS sends 8 s at most


def cuda_dlls():
    """Windows: pip's nvidia-cublas-cu12 / nvidia-cudnn-cu12 put their DLLs where whisper can't see them. Fix that."""
    if os.name != "nt":
        return []
    import site
    found = []
    for sp in site.getsitepackages() + [site.getusersitepackages()]:
        for d in Path(sp, "nvidia").glob("*/bin"):
            os.add_dll_directory(str(d))
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
            found.append(str(d))
    return found


class Ears:
    """faster-whisper. Tries the GPU, falls back to CPU int8 if CUDA libs are missing or VRAM is full."""

    def __init__(self, model="small.en", cpu=False):
        self.model, self.cpu, self.where, self.stt, self.lock = model, cpu, "off", None, threading.Lock()
        self.failed = None

    def load(self):
        if not self.cpu:
            cuda_dlls()
        tries = [("cpu", "int8")] if self.cpu else [("cuda", "int8_float16"), ("cuda", "int8"), ("cpu", "int8")]
        errs = []
        for device, ct in tries:
            try:
                stt = ve.LocalSTT(self.model, device, ct)
                stt.warm()  # a missing cuDNN DLL only shows up on the first real transcribe
                self.stt, self.where = stt, device
                return device
            except Exception as e:  # noqa: BLE001
                errs.append(f"{device}/{ct}: {e.__class__.__name__}: {e}"[:200])
        self.failed = "whisper would not load. " + " | ".join(errs)
        raise ve.Unavailable(self.failed)

    def transcribe(self, int16):
        with self.lock:  # one at a time: keeps RAM/VRAM flat
            if self.stt is None:
                if self.failed:  # don't retry CUDA on every command; restart aria_voice after fixing it
                    raise ve.Unavailable(self.failed)
                self.load()
            return self.stt.transcribe(int16)


class Mouth:
    def __init__(self, model, voices, voice="bm_george", lang="en-gb"):
        self.k, self.voice, self.lock = ve.KokoroLocal(model, voices, voice, lang, base=str(HERE)), voice, threading.Lock()

    def ready(self):
        return all(os.path.isfile(p) for p in self.k.paths)

    def synth(self, text, voice=None, speed=1.0):
        with self.lock:
            self.k.voice, self.k.speed = voice or self.voice, float(speed or 1.0)
            a, rate = self.k.synth(text)
        return ve.wav_bytes(np.clip(np.asarray(a) * 32767, -32768, 32767).astype(np.int16), rate)


def parse_multipart(ctype, body):
    msg = email.message_from_bytes(b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body, policy=email.policy.HTTP)
    out = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if name:
            out[name] = part.get_payload(decode=True)
    return out


def make_handler(ears, mouth):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json"):
            b = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True, "stt": ears.where, "tts": mouth.ready()})
            self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.headers.get("Origin"):  # a web page trying to use it; JARVIS never sends Origin
                return self._send(403, {"error": "no browsers"})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > MAX_UPLOAD:
                return self._send(413, {"error": "empty or too big"})
            body = self.rfile.read(n)
            try:
                if self.path == "/v1/audio/transcriptions":
                    f = parse_multipart(self.headers.get("Content-Type", ""), body).get("file")
                    if not f:
                        return self._send(400, {"error": "no file"})
                    return self._send(200, {"text": ears.transcribe(ve.to_16k_int16(*ve.load_wav(f)))})
                if self.path == "/v1/audio/speech":
                    b = json.loads(body)
                    text = str(b.get("input", ""))[:2000]
                    if not text.strip():
                        return self._send(400, {"error": "no input"})
                    return self._send(200, mouth.synth(text, b.get("voice"), b.get("speed")), "audio/wav")
            except ve.Unavailable as e:
                return self._send(503, {"error": str(e)})
            except Exception as e:  # noqa: BLE001 - bad wav/json: tell the caller, keep serving
                return self._send(400, {"error": f"{e.__class__.__name__}: {e}"[:300]})
            self._send(404, {"error": "not found"})

    return H


def safe_host(host):
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        sys.exit(f"--host must be an IP address (your Tailscale one: tailscale ip -4), not {host!r}")
    if ip.is_unspecified:
        sys.exit("refusing 0.0.0.0: that opens Aria's ears to the whole LAN. Use the Tailscale IP.")
    if not (ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")):
        sys.exit(f"refusing {host}: use 127.0.0.1 or Aria's Tailscale IP (100.x.y.z), not a LAN address.")
    return host


def serve(ears, mouth, host, port):
    srv = ThreadingHTTPServer((host, port), make_handler(ears, mouth))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main(argv=None):
    ap = argparse.ArgumentParser(description="Aria Base speech server for JARVIS")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--model", default="small.en", help="whisper size: base.en (lighter) or small.en")
    ap.add_argument("--cpu", action="store_true", help="whisper on CPU only, all VRAM stays with Ollama")
    ap.add_argument("--kokoro", default="models/kokoro-v1.0.int8.onnx")
    ap.add_argument("--voices", default="models/voices-v1.0.bin")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    ears, mouth = Ears(a.model, a.cpu), Mouth(a.kokoro, a.voices)
    if a.check:
        try:
            print("whisper:", a.model, "on", ears.load())
        except ve.Unavailable as e:
            print("whisper: MISSING", e)
        return print("kokoro files:", "ready" if mouth.ready() else f"MISSING {mouth.k.paths}")
    host = safe_host(a.host)
    print(f"loading whisper {a.model}...", flush=True)
    try:
        print("whisper on", ears.load(), flush=True)
    except ve.Unavailable as e:
        print(f"[aria_voice] {e}\n  speech-to-text off; JARVIS will use Cortex's own whisper.", flush=True)
    print("kokoro:", "ready" if mouth.ready() else "files missing, /v1/audio/speech will answer 503", flush=True)
    serve(ears, mouth, host, a.port)
    print(f"Aria voice on http://{host}:{a.port}  (Ctrl+C to stop)", flush=True)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
