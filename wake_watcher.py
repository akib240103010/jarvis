from collections import deque
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

BASE_DIR = Path(__file__).resolve().parent
os.chdir(BASE_DIR)

# Redirect print output to a log when running silently via pythonw.exe
if sys.stdout is None or sys.stderr is None:
    log_file = open(BASE_DIR / "watcher.log", "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file

# Prevent the OpenBLAS memory crash on Windows
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

import numpy as np
import openwakeword
from openwakeword.model import Model
import pyaudio
import speech_recognition as sr

from config import WAKE_WORD_MODEL, WAKE_WORD_THRESHOLD

# --- Settings ---
SAMPLE_RATE = 16000
CHUNK_SIZE = 1280          # 80 ms frames required by openWakeWord
PRE_CHUNKS = 20            # ~1.6 s audio kept BEFORE trigger ("hey jarvis")
POST_CHUNKS = 35           # ~2.8 s audio captured AFTER trigger ("wake up")

REQUIRE_WAKE_PHRASE = False # Set False to open offline on just "Hey Jarvis"
WAKE_PHRASES = (
    "wake up",
    "wakeup",
    "open",
    "show yourself",
    "come online",
    "start up",
    "turn on",
)
LOCK_PORT = 47621          # Prevents running two watchers at once

_sibling_python = Path(sys.executable).with_name("python.exe")
PYTHON_EXE = str(_sibling_python if _sibling_python.exists() else sys.executable)


def acquire_single_instance_lock() -> socket.socket | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", LOCK_PORT))
        sock.listen(1)
        return sock
    except OSError:
        sock.close()
        return None


def load_wake_model() -> Model:
    try:
        return Model(wakeword_models=[WAKE_WORD_MODEL], inference_framework="onnx")
    except Exception:
        openwakeword.utils.download_models([WAKE_WORD_MODEL])
        return Model(wakeword_models=[WAKE_WORD_MODEL], inference_framework="onnx")


def open_mic() -> tuple[pyaudio.PyAudio, pyaudio.Stream]:
    pa = pyaudio.PyAudio()
    stream = pa.open(
        format=pyaudio.paInt16,
        channels=1,
        rate=SAMPLE_RATE,
        input=True,
        frames_per_buffer=CHUNK_SIZE,
    )
    return pa, stream


def close_mic(pa: pyaudio.PyAudio | None, stream: pyaudio.Stream | None) -> None:
    if stream is not None:
        try:
            stream.stop_stream()
            stream.close()
        except Exception:
            pass
    if pa is not None:
        try:
            pa.terminate()
        except Exception:
            pass


def matches_wake_phrase(recognizer: sr.Recognizer, pcm_bytes: bytes) -> bool:
    if not REQUIRE_WAKE_PHRASE:
        return True
    try:
        audio = sr.AudioData(pcm_bytes, SAMPLE_RATE, 2)
        text = recognizer.recognize_google(audio).lower().strip()
        print(f"[Watcher] Heard: {text}")
        return any(phrase in text for phrase in WAKE_PHRASES)
    except sr.UnknownValueError:
        print("[Watcher] Could not clearly transcribe follow-up phrase.")
        return False
    except sr.RequestError as e:
        print(f"[Watcher] Speech recognition error: {e}")
        return False


MAIN_LOCK_PORT = 47622


def _is_main_running(port: int = MAIN_LOCK_PORT) -> bool:
    """Return True if main.py is already holding its single-instance port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def launch_jarvis_and_wait() -> None:
    if _is_main_running():
        print("[Watcher] Jarvis is already running; skipping duplicate launch.", flush=True)
        while _is_main_running():
            time.sleep(1.5)
        return
    print("[Watcher] Launching Jarvis HUD...")
    time.sleep(0.3)  # Let Windows release the microphone cleanly

    try:
        with open(BASE_DIR / "jarvis.log", "a", encoding="utf-8", buffering=1) as log_fh:
            log_fh.write("\n--- Launching main.py ---\n")
            log_fh.flush()
            proc = subprocess.Popen(
                [PYTHON_EXE, "-u", str(BASE_DIR / "main.py")],
                cwd=str(BASE_DIR),
                stdin=subprocess.DEVNULL,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            code = proc.wait()
        print(f"[Watcher] Jarvis closed (exit code {code}). Returning to standby.")
    except Exception as e:
        print(f"[Watcher] Failed to launch main.py: {e}")
    time.sleep(1.5)


def main() -> None:
    lock_sock = acquire_single_instance_lock()
    if lock_sock is None:
        print("[Watcher] Already running in the background. Exiting duplicate.")
        return

    model = load_wake_model()
    recognizer = sr.Recognizer()
    pre_buffer: deque[bytes] = deque(maxlen=PRE_CHUNKS)

    pa: pyaudio.PyAudio | None = None
    stream: pyaudio.Stream | None = None
    print('[Watcher] Standby active. Say "Hey Jarvis, wake up" to open the HUD.')

    try:
        while True:
            try:
                if stream is None:
                    pa, stream = open_mic()
                    model.reset()
                    pre_buffer.clear()

                pcm = stream.read(CHUNK_SIZE, exception_on_overflow=False)
                pre_buffer.append(pcm)

                audio_np = np.frombuffer(pcm, dtype=np.int16)
                prediction = model.predict(audio_np)
                score = max(prediction.values(), default=0.0)

                if score < WAKE_WORD_THRESHOLD:
                    continue

                print(f"[Watcher] 'Hey Jarvis' detected ({score:.2f}). Checking phrase...")
                post_chunks = [
                    stream.read(CHUNK_SIZE, exception_on_overflow=False)
                    for _ in range(POST_CHUNKS)
                ]
                pcm_all = b"".join(pre_buffer) + b"".join(post_chunks)
                pre_buffer.clear()
                model.reset()

                if matches_wake_phrase(recognizer, pcm_all):
                    # Release microphone cleanly before handing over to main.py
                    close_mic(pa, stream)
                    pa, stream = None, None
                    launch_jarvis_and_wait()

            except OSError as e:
                print(f"[Watcher] Mic interrupted ({e}). Reconnecting in 2s...")
                close_mic(pa, stream)
                pa, stream = None, None
                time.sleep(2.0)

    except KeyboardInterrupt:
        print("\n[Watcher] Stopped manually.")
    finally:
        close_mic(pa, stream)
        lock_sock.close()


if __name__ == "__main__":
    main()