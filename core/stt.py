import re
import threading
import time

import numpy as np
import speech_recognition as sr
from faster_whisper import WhisperModel

MODEL_SIZE = "base.en"  # About 140-150 MB; switch to "small.en" for higher accuracy
DEVICE = "cpu"
COMPUTE_TYPE = "int8"
CPU_THREADS = 4  # Overrides OMP_NUM_THREADS=1 in main.py for faster CPU transcription

_recognizer = sr.Recognizer()
_recognizer.pause_threshold = 0.55
_recognizer.non_speaking_duration = 0.35
_recognizer.dynamic_energy_threshold = False
_calibrated = False

_model: WhisperModel | None = None
_model_lock = threading.Lock()


def _get_model() -> WhisperModel | None:
    global _model
    if _model is not None:
        return _model
    with _model_lock:
        if _model is not None:
            return _model
        try:
            _model = WhisperModel(
                MODEL_SIZE,
                device=DEVICE,
                compute_type=COMPUTE_TYPE,
                cpu_threads=CPU_THREADS,
                local_files_only=True,
            )
            print(f"[STT] Loaded local Whisper '{MODEL_SIZE}' model.", flush=True)
            return _model
        except Exception:
            try:
                print(f"[STT] Downloading Whisper '{MODEL_SIZE}' (one-time setup)...", flush=True)
                _model = WhisperModel(
                    MODEL_SIZE,
                    device=DEVICE,
                    compute_type=COMPUTE_TYPE,
                    cpu_threads=CPU_THREADS,
                    local_files_only=False,
                )
                return _model
            except Exception as e:
                print(f"[STT Error] Could not load Whisper '{MODEL_SIZE}': {e}", flush=True)
                return None


# Warm up the model in the background so the first command feels snappy
threading.Thread(target=_get_model, daemon=True).start()


def listen(timeout: int = 6, phrase_time_limit: int = 7) -> str:
    """Capture one command and transcribe it offline via faster-whisper."""
    global _calibrated
    model = _get_model()
    if model is None:
        return ""

    try:
        with sr.Microphone() as source:
            if not _calibrated:
                _recognizer.adjust_for_ambient_noise(source, duration=0.4)
                # Keep threshold in a sensible range so brief noise doesn't block speech
                _recognizer.energy_threshold = max(80, min(_recognizer.energy_threshold, 300))
                _calibrated = True
                print(f"[STT] Mic threshold set to {int(_recognizer.energy_threshold)}", flush=True)

            print("Listening...", flush=True)
            t0 = time.perf_counter()
            try:
                audio = _recognizer.listen(
                    source,
                    timeout=timeout,
                    phrase_time_limit=phrase_time_limit,
                )
            except sr.WaitTimeoutError:
                print(
                    f"[STT] Timeout: no speech above threshold {int(_recognizer.energy_threshold)} "
                    f"within {timeout}s.",
                    flush=True,
                )
                return ""
            t_rec = time.perf_counter() - t0
    except OSError as e:
        print(f"[STT Mic Error] {e}", flush=True)
        return ""

    pcm = audio.get_raw_data(convert_rate=16000, convert_width=2)
    if len(pcm) < 3200:  # Ignore short clicks under ~0.1 s
        print(f"[STT] Ignored short audio ({len(pcm)} bytes).", flush=True)
        return ""

    audio_np = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
    peak = float(np.max(np.abs(audio_np)))

    t1 = time.perf_counter()
    try:
        segments, _ = model.transcribe(
            audio_np,
            language="en",
            beam_size=1,
            without_timestamps=True,
            condition_on_previous_text=False,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip().lower()
        text = re.sub(r"[?.!,]+$", "", text).strip()
        t_stt = time.perf_counter() - t1

        if not text:
            print(
                f"[STT] Whisper returned empty text "
                f"[rec: {t_rec:.2f}s | whisper: {t_stt:.2f}s | peak: {peak:.3f}]",
                flush=True,
            )
            return ""
        print(
            f"You: {text}  [rec: {t_rec:.2f}s | whisper: {t_stt:.2f}s | peak: {peak:.3f}]",
            flush=True,
        )
        return text
    except Exception as e:
        print(f"[STT Error] {e}", flush=True)
        return ""