# %USERPROFILE%\AISuite\jarvis2\voice_engines.py
"""Ears and mouth for JARVIS voice. Mic, wake word, recorder, speech-to-text, text-to-speech.
Every engine is optional: if one is missing or a remote server is off, the next one in the list is used."""
import glob
import io
import json
import os
import queue
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import wave

import numpy as np

RATE, BLOCK = 16000, 1280  # 80 ms frames, what openWakeWord wants


class Unavailable(Exception):
    pass


# ---------------------------------------------------------------- audio in
class Mic:
    def __init__(self, device=None, rate=RATE):
        import sounddevice as sd
        self.q, self.finished = queue.Queue(maxsize=400), False
        self.stream = sd.RawInputStream(samplerate=rate, blocksize=BLOCK, channels=1, dtype="int16",
                                        device=device, callback=self._cb)
        self.stream.start()

    def _cb(self, data, frames, t, status):
        try:
            self.q.put_nowait(np.frombuffer(bytes(data), np.int16).copy())
        except queue.Full:
            pass

    def read(self, timeout=1.0):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def drain(self):
        while not self.q.empty():
            self.q.get_nowait()

    def close(self):
        self.stream.stop()
        self.stream.close()


class FileSource:
    """Feeds audio arrays as if from a mic (tests, --test-wake on a file)."""

    def __init__(self, audio):
        self.audio, self.pos, self.finished = np.asarray(audio, np.int16), 0, False

    def read(self, timeout=None):
        if self.pos + BLOCK > len(self.audio):
            self.finished = True
            return None
        f = self.audio[self.pos:self.pos + BLOCK]
        self.pos += BLOCK
        return f

    def drain(self):
        pass

    def close(self):
        pass


def load_wav(path_or_bytes):
    """-> (float32 mono -1..1, rate)"""
    f = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else path_or_bytes
    with wave.open(f) as w:
        n, ch, sw, rate = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        raw = w.readframes(n)
    dt = {1: np.uint8, 2: np.int16, 4: np.int32}[sw]
    a = np.frombuffer(raw, dt).astype(np.float32)
    a = (a - 128) / 128 if sw == 1 else a / float(2 ** (8 * sw - 1))
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    return a, rate


def to_16k_int16(a, rate):
    if rate != RATE:
        from scipy.signal import resample_poly
        g = np.gcd(rate, RATE)
        a = resample_poly(a, RATE // g, rate // g)
    return (np.clip(a, -1, 1) * 32767).astype(np.int16)


def wav_bytes(int16, rate=RATE):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.asarray(int16, np.int16).tobytes())
    return b.getvalue()


# ---------------------------------------------------------------- wake word
def find_wake_model(name):
    if os.path.isfile(name):
        return name
    import openwakeword
    d = os.path.join(os.path.dirname(openwakeword.__file__), "resources", "models")
    hits = sorted(glob.glob(os.path.join(d, f"{name}*.onnx")))
    if not hits:
        raise Unavailable(f"wake model '{name}' not found in {d}. Use openwakeword==0.4.0 (it ships hey_jarvis)")
    return hits[-1]


class Wake:
    def __init__(self, name="hey_jarvis", threshold=0.5):
        from openwakeword.model import Model
        path = find_wake_model(name)
        try:
            self.model = Model(wakeword_model_paths=[path])  # openwakeword 0.4.x
        except TypeError:
            self.model = Model(wakeword_models=[path], inference_framework="onnx")  # 0.5+
        self.threshold, self.path = threshold, path

    def score(self, frame):
        return float(max(self.model.predict(frame).values()))

    def reset(self):
        self.model.reset()


# ---------------------------------------------------------------- recorder
class Recorder:
    """Records your command after the wake word. Stops after a short silence."""

    def __init__(self, max_s=8, silence_s=0.9, start_timeout_s=4, ratio=3.0, min_rms=250):
        fps = RATE / BLOCK
        self.max_f, self.sil_f, self.start_f = int(max_s * fps), int(silence_s * fps), int(start_timeout_s * fps)
        self.ratio, self.min_rms, self.floor = ratio, min_rms, 120.0

    @staticmethod
    def rms(f):
        return float(np.sqrt(np.mean(f.astype(np.float32) ** 2))) if len(f) else 0.0

    def idle(self, frame):  # call with mic frames while nobody is talking: tracks room noise
        self.floor = 0.98 * self.floor + 0.02 * min(self.rms(frame), 3000)

    def record(self, read):
        thr, got, quiet, started, n = max(self.floor * self.ratio, self.min_rms), [], 0, False, 0
        while n < self.max_f:
            f = read()
            if f is None:
                break
            n += 1
            loud = self.rms(f) > thr
            if not started:
                got = (got + [f])[-3:]  # keep a little pre-roll
                if loud:
                    started, quiet = True, 0
                elif n >= self.start_f:
                    return None
                continue
            got.append(f)
            quiet = 0 if loud else quiet + 1
            if quiet >= self.sil_f:
                break
        return np.concatenate(got) if started else None


# ---------------------------------------------------------------- engine chain with fallback
class Chain:
    """Tries engines in order. One that fails is skipped for `cooldown` seconds (remote server off, etc)."""

    def __init__(self, engines, cooldown=60, log=print):
        self.engines, self.cooldown, self.log, self.bad = engines, cooldown, log, {}

    def names(self):
        return [e.name for e in self.engines]

    def warm(self):
        """Load local models in the background so the first command isn't slow. Never raises."""
        for e in self.engines:
            if hasattr(e, "warm"):
                try:
                    e.warm()
                    self.log(f"[voice] {e.name} warmed up")
                except Exception as ex:  # noqa: BLE001
                    self.log(f"[voice] {e.name} not ready yet: {ex}")

    def call(self, method, *a):
        errs = []
        for e in self.engines:
            if time.time() < self.bad.get(e.name, 0):
                continue
            try:
                out = getattr(e, method)(*a)
                self.bad.pop(e.name, None)
                return out, e.name
            except Exception as x:  # noqa: BLE001 - any engine failure means: try the next one
                self.bad[e.name] = time.time() + self.cooldown
                errs.append(f"{e.name}: {x}")
                self.log(f"[voice] {e.name} failed, next one. ({x})")
        raise Unavailable("; ".join(errs) or "no engine available")


def _post(url, body, ctype, timeout):
    req = urllib.request.Request(url, data=body, headers={"Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # nosec B310 - your own remote speech URL from voice.json
        return r.read()


# ---------------------------------------------------------------- speech to text
def patient_hf():
    """Hugging Face gives up after 10 s of no data. On slow Wi-Fi that kills the whisper download."""
    os.environ.setdefault("HF_HUB_DOWNLOAD_TIMEOUT", "120")
    os.environ.setdefault("HF_HUB_ETAG_TIMEOUT", "60")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def fetch_whisper(size="base.en", tries=12, wait=time.sleep, download=None):
    """Download a whisper model, resuming after every drop. Finished files stay in the
    Hugging Face cache and half files are resumed, so a retry or a rerun never starts over."""
    patient_hf()
    if download is None:
        from faster_whisper.utils import download_model as download
    try:
        for n in range(1, tries + 1):
            try:
                path = download(size)
                print(f"whisper {size} ready: {path}", flush=True)
                return 0
            except Exception as e:  # network drops show up as many different error types
                if n == tries:
                    print(f"whisper {size} still not finished after {tries} tries: {e}\n"
                          "Nothing is lost. Run the installer again later and it picks up where it stopped.",
                          flush=True)
                    return 1
                pause = min(60, 5 * n)
                print(f"  try {n}/{tries} dropped ({type(e).__name__}). Keeping what downloaded, "
                      f"resuming in {pause}s...", flush=True)
                wait(pause)
    except KeyboardInterrupt:
        print("\nStopped. What downloaded is kept; run this again to resume.", flush=True)
        return 1


class LocalSTT:
    name = "local"

    def __init__(self, model="base.en", device="cpu", compute_type="int8"):
        self.args, self.m = (model, device, compute_type), None

    def load(self):
        if self.m is None:
            patient_hf()  # before the import: huggingface_hub reads these once, when it loads
            try:
                from faster_whisper import WhisperModel
            except ImportError as e:
                raise Unavailable("pip install faster-whisper") from e
            model, device, ct = self.args
            self.m = WhisperModel(model, device=device, compute_type=ct)
        return self.m

    def warm(self):
        self.load()
        self.transcribe(np.zeros(RATE // 2, np.int16))

    def transcribe(self, int16):
        self.load()
        segs, _ = self.m.transcribe(int16.astype(np.float32) / 32768, language="en", beam_size=1,
                                    condition_on_previous_text=False)
        return " ".join(s.text.strip() for s in segs).strip()


class RemoteSTT:
    """Any OpenAI-style /v1/audio/transcriptions server (e.g. speaches on your Home Base)."""
    name = "remote"

    def __init__(self, url, model="small.en", timeout_s=6):
        self.url, self.model, self.timeout = url, model, timeout_s

    def transcribe(self, int16):
        if not self.url:
            raise Unavailable("no remote url set")
        k = uuid.uuid4().hex
        parts = [f'--{k}\r\nContent-Disposition: form-data; name="model"\r\n\r\n{self.model}\r\n'.encode(),
                 f'--{k}\r\nContent-Disposition: form-data; name="language"\r\n\r\nen\r\n'.encode(),
                 f'--{k}\r\nContent-Disposition: form-data; name="file"; filename="cmd.wav"\r\n'
                 f'Content-Type: audio/wav\r\n\r\n'.encode() + wav_bytes(int16) + b"\r\n", f"--{k}--\r\n".encode()]
        out = _post(self.url, b"".join(parts), f"multipart/form-data; boundary={k}", self.timeout)
        return json.loads(out)["text"].strip()


# ---------------------------------------------------------------- text to speech
class KokoroRemote:
    """Kokoro-FastAPI or any OpenAI-style /v1/audio/speech server (e.g. on your Home Base)."""
    name = "kokoro_remote"

    def __init__(self, url, voice="bm_george", timeout_s=6, speed=1.0):
        self.url, self.voice, self.timeout, self.speed = url, voice, timeout_s, speed

    def synth(self, text):
        if not self.url:
            raise Unavailable("no remote url set")
        body = json.dumps({"model": "kokoro", "input": text, "voice": self.voice,
                           "response_format": "wav", "speed": self.speed}).encode()
        return load_wav(_post(self.url, body, "application/json", self.timeout))


class KokoroLocal:
    name = "kokoro"

    def __init__(self, model, voices, voice="bm_george", lang="en-gb", speed=1.0, base="."):
        self.paths = [p if os.path.isabs(p) else os.path.join(base, p) for p in (model, voices)]
        self.voice, self.lang, self.speed, self.k = voice, lang, speed, None

    def synth(self, text):
        if self.k is None:
            if not all(os.path.isfile(p) for p in self.paths):
                raise Unavailable(f"kokoro files missing: {self.paths}")
            from kokoro_onnx import Kokoro
            self.k = Kokoro(*self.paths)
        return self.k.create(text, voice=self.voice, speed=self.speed, lang=self.lang)


class Piper:
    """piper-tts (GPL) run as its own process, so JARVIS's code stays yours."""
    name = "piper"

    def __init__(self, model, base="."):
        self.model = model if os.path.isabs(model) else os.path.join(base, model)

    def synth(self, text):
        if not os.path.isfile(self.model):
            raise Unavailable(f"piper voice missing: {self.model}")
        fd, out = tempfile.mkstemp(suffix=".wav")
        os.close(fd)
        try:
            subprocess.run([sys.executable, "-m", "piper", "-m", self.model, "-f", out, "--", text],  # nosec B603
                           check=True, capture_output=True, timeout=60)
            with open(out, "rb") as f:
                return load_wav(f.read())
        finally:
            os.remove(out)


class Sapi:
    """Windows' built-in voice. Always there on Windows, zero downloads. Speaks directly."""
    name = "sapi"
    direct = True

    def synth(self, text):
        if os.name != "nt":
            raise Unavailable("SAPI is Windows only")
        ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$s.Speak($env:JARVIS_SAY)")
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],  # nosec B603 - text via env
                       env=dict(os.environ, JARVIS_SAY=text), check=True, capture_output=True, timeout=120)
        return None


class PrintTTS:
    name = "print"

    def synth(self, text):
        print(f"JARVIS: {text}", flush=True)
        return None


# ---------------------------------------------------------------- audio out
class Player:
    def play(self, a, rate):
        import sounddevice as sd
        sd.play(np.asarray(a, np.float32), rate)
        sd.wait()


class NullPlayer:
    def __init__(self):
        self.played = []

    def play(self, a, rate):
        self.played.append((len(a), rate))


def chime(rate=RATE):
    t = np.arange(int(rate * 0.07)) / rate
    tone = lambda hz: 0.18 * np.sin(2 * np.pi * hz * t) * np.hanning(len(t))  # noqa: E731
    return np.concatenate([tone(880), tone(1320)]).astype(np.float32), rate
