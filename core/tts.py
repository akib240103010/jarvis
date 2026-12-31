import os
import re
import subprocess
import threading

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_tts_lock = threading.Lock()

# Speech rate: -10 (slowest) to 10 (fastest); 1 sounds crisp for a voice assistant.
TTS_RATE = int(os.getenv("JARVIS_TTS_RATE", "1"))
TTS_VOLUME = int(os.getenv("JARVIS_TTS_VOLUME", "100"))
TTS_VOICE_HINT = os.getenv("JARVIS_TTS_VOICE", "").strip().lower()


def _clean_for_speech(text: str) -> str:
    """Strip reasoning tags, markdown, and extra whitespace before speaking."""
    if not text:
        return ""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    cleaned = re.sub(r"<think>.*$", "", cleaned, flags=re.S)
    cleaned = re.sub(r"[*`#_~>]+", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _speak_sapi_com(text: str) -> None:
    """Speak synchronously offline via Windows SAPI5 COM (pywin32)."""
    import pythoncom
    import win32com.client

    com_ready = False
    speaker = None
    try:
        pythoncom.CoInitialize()
        com_ready = True
        speaker = win32com.client.Dispatch("SAPI.SpVoice")
        speaker.Rate = max(-10, min(10, TTS_RATE))
        speaker.Volume = max(0, min(100, TTS_VOLUME))

        if TTS_VOICE_HINT:
            voices = speaker.GetVoices()
            for i in range(voices.Count):
                voice = voices.Item(i)
                if TTS_VOICE_HINT in voice.GetDescription().lower():
                    speaker.Voice = voice
                    break

        # Flag 0 = synchronous (blocks until the entire utterance finishes).
        speaker.Speak(text, 0)
    finally:
        speaker = None
        if com_ready:
            pythoncom.CoUninitialize()


def _speak_powershell(text: str) -> None:
    """Fallback offline speech using built-in Windows System.Speech."""
    env = os.environ.copy()
    env["JARVIS_TTS_TEXT"] = text
    if TTS_VOICE_HINT:
        env["JARVIS_TTS_VOICE"] = TTS_VOICE_HINT

    ps_script = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Rate = {max(-10, min(10, TTS_RATE))}; "
        f"$s.Volume = {max(0, min(100, TTS_VOLUME))}; "
        "$hint = $env:JARVIS_TTS_VOICE; "
        "if ($hint) { "
        "  $match = $s.GetInstalledVoices() | "
        "    Where-Object { $_.Enabled -and $_.VoiceInfo.Name.ToLower().Contains($hint.ToLower()) } | "
        "    Select-Object -First 1; "
        "  if ($match) { $s.SelectVoice($match.VoiceInfo.Name) } "
        "}; "
        "$s.Speak($env:JARVIS_TTS_TEXT)"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        env=env,
        timeout=120,
        creationflags=NO_WINDOW,
        check=True,
    )


def speak(text: str) -> None:
    """Read text aloud reliably in both offline and online modes on Windows."""
    clean_text = _clean_for_speech(text)
    if not clean_text:
        return

    with _tts_lock:
        try:
            _speak_sapi_com(clean_text)
            return
        except Exception as e:
            print(f"[TTS SAPI Warning] {e}; falling back to System.Speech.", flush=True)

        try:
            _speak_powershell(clean_text)
        except Exception as e:
            print(f"[TTS Error] Offline speech failed: {e}", flush=True)


def list_voices() -> list[str]:
    """Return installed offline Windows voice names."""
    try:
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Add-Type -AssemblyName System.Speech; "
                "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
                "Where-Object { $_.Enabled } | ForEach-Object { $_.VoiceInfo.Name }",
            ],
            text=True,
            timeout=15,
            creationflags=NO_WINDOW,
        )
        return [line.strip() for line in out.splitlines() if line.strip()]
    except Exception as e:
        print(f"[TTS Error] Could not list voices: {e}", flush=True)
        return []