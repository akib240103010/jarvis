import io
import threading
import wave

import numpy as np
import openwakeword
from openwakeword.model import Model
import pyaudio
import pygame

from config import WAKE_WORD_MODEL, WAKE_WORD_THRESHOLD

SAMPLE_RATE = 16000
CHUNK_SIZE = 1280  # 80 ms frames required by openWakeWord


def _make_chime(
    frequencies: list[int],
    duration_ms: int = 85,
    volume: float = 0.25,
) -> pygame.mixer.Sound:
    """Generate a smooth multi-tone chime in memory (no external audio files)."""
    if not pygame.mixer.get_init():
        pygame.mixer.init()

    sample_rate = 22050
    segments = []
    for freq in frequencies:
        n_samples = int(sample_rate * (duration_ms / 1000.0))
        t = np.linspace(0, duration_ms / 1000.0, n_samples, endpoint=False)
        tone = np.sin(2 * np.pi * freq * t)

        fade = min(int(sample_rate * 0.015), n_samples // 2)
        envelope = np.ones(n_samples)
        envelope[:fade] = np.linspace(0, 1, fade)
        envelope[-fade:] = np.linspace(1, 0, fade)

        pcm = (tone * envelope * volume * 32767).astype(np.int16)
        segments.append(pcm)

    audio = np.concatenate(segments)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(audio.tobytes())
    buf.seek(0)
    return pygame.mixer.Sound(file=buf)


_wake_chime: pygame.mixer.Sound | None = None
_sleep_chime: pygame.mixer.Sound | None = None


def play_wake_chime() -> None:
    """Rising two-tone chime when Jarvis wakes up."""
    global _wake_chime
    if _wake_chime is None:
        _wake_chime = _make_chime([587, 880])
    _wake_chime.play()
    pygame.time.wait(220)


def play_sleep_chime() -> None:
    """Soft descending chime when returning to idle without a command."""
    global _sleep_chime
    if _sleep_chime is None:
        _sleep_chime = _make_chime([660, 440])
    _sleep_chime.play()
    pygame.time.wait(220)


class WakeWordListener:
    def __init__(self) -> None:
        try:
            self.model = Model(
                wakeword_models=[WAKE_WORD_MODEL],
                inference_framework="onnx",
            )
        except Exception:
            print("Downloading offline wake-word models (one-time setup)...")
            openwakeword.utils.download_models([WAKE_WORD_MODEL])
            self.model = Model(
                wakeword_models=[WAKE_WORD_MODEL],
                inference_framework="onnx",
            )

    def wait_for_wake_word(
        self,
        stop_event: threading.Event | None = None,
        manual_wake_event: threading.Event | None = None,
    ) -> bool:
        """Wait until 'Hey Jarvis' is heard, manual wake triggers, or stop_event fires."""
        self.model.reset()
        pa = pyaudio.PyAudio()
        stream = pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=SAMPLE_RATE,
            input=True,
            frames_per_buffer=CHUNK_SIZE,
        )

        print('\n[Idle] Say "Hey Jarvis"...')
        try:
            while True:
                if stop_event and stop_event.is_set():
                    return False

                if manual_wake_event and manual_wake_event.is_set():
                    manual_wake_event.clear()
                    print("[Manual Wake Triggered]")
                    self.model.reset()
                    return True

                pcm = stream.read(CHUNK_SIZE, exception_on_overflow=False)
                audio = np.frombuffer(pcm, dtype=np.int16)
                prediction = self.model.predict(audio)
                score = max(prediction.values(), default=0.0)

                if score >= WAKE_WORD_THRESHOLD:
                    print(f"[Wake Word Detected] (confidence: {score:.2f})")
                    self.model.reset()
                    return True
        finally:
            stream.stop_stream()
            stream.close()
            pa.terminate()