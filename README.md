# Jarvis — Hybrid Online/Offline Desktop Voice Assistant

A dual-mode Windows desktop voice assistant built in Python. Jarvis handles local system commands immediately through a fast router, answers general queries with Google Gemini (with tool calling) when online, and automatically falls back to a GPU-accelerated local Ollama model (`qwen2.5:3b`) when offline or if an API call raises an error.

> **Demo:** Add a 45–60 second recording here showing `"Hey Jarvis"` opening the HUD, one local command, and one spoken online/offline reply. Drag an `.mp4` or `.gif` directly into GitHub's README editor to embed it inline.

---

## Key Features

- **Hybrid AI Routing:** Checks a local fast command router first, calls Google Gemini online with function calling, and falls back to local `qwen2.5:3b` via Ollama whenever offline or when Gemini fails.
- **Offline-Capable Voice Pipeline:** Uses `openWakeWord` for wake-word detection, local Whisper for speech-to-text, and synchronous Windows SAPI5 COM (with `System.Speech` fallback) for reliable audio output.
- **Single-Instance & Mic-Contention Guard:** `main.py` acquires an exclusive localhost TCP lock on `127.0.0.1:47622` (`SO_EXCLUSIVEADDRUSE`) *before* importing heavy voice/ML modules, so duplicate launches exit immediately. A background Task Scheduler watcher (`wake_watcher.py`) probes the same port before spawning Jarvis.
- **Desktop HUD & System Tray:** Multi-threaded overlay with dark/light theme toggling, manual wake button, memory reset, and quit controls.
- **Persistent SQLite Memory:** Stores notes, long-term facts, and reminders polled every 5 seconds with HUD notifications and spoken alerts.
- **Safety Prompts:** Requests spoken confirmation (`confirm_action`) before executing risky tool calls.
- **Background Diagnostics:** Logs per-turn timings (`STT`, `Action`, `TTS`) and redirects stdout/stderr to `jarvis.log` when launched headlessly under `pythonw.exe`.

---

## Architecture

```text
"Hey Jarvis" / Manual Wake Orb
              │
              ▼
   wake_watcher.py (optional Task Scheduler standby)
     └─ Probes 127.0.0.1:47622; skips launch if already open
              │
              ▼
   main.py (acquires exclusive lock on 127.0.0.1:47622 pre-import)
     ├─ ui/hud.py + ui/tray.py        (desktop overlay & tray controls)
     ├─ reminder_watcher thread       (polls SQLite every 5s)
     └─ assistant_loop thread
          │
          ▼
     Whisper STT (core/stt.py)
          │
          ▼
     Fast Router (core/fast_router.py) ── matched ──► Instant local action [FAST]
          │
          └─ unmatched
               │
               ├── online & brain ready ─► Gemini + tool calls [GEMINI]
               │                               └─ on error (raises) ─┐
               └── offline / fallback ◄──────────────────────────────┘
                          │
                          ▼
               Ollama qwen2.5:3b (core/local_llm.py) [OLLAMA]
                          │
                          ▼
               Windows SAPI5 TTS (core/tts.py) + HUD display
```

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Language & Runtime** | Python 3.12 (Windows 11) |
| **Cloud LLM & Tool Calling** | Google Gemini API (`google-genai`) |
| **Local LLM** | Ollama (`qwen2.5:3b`, `10m` keep-alive at `127.0.0.1:11434`) |
| **Wake Word & STT** | `openWakeWord`, local Whisper |
| **Text-to-Speech** | Windows SAPI5 COM (`System.Speech` fallback) |
| **Persistence** | SQLite (`memory/store.py`) |
| **Concurrency / IPC** | `threading`, exclusive TCP port lock (`47622`), Windows Task Scheduler |
| **Desktop UI** | Custom HTML/Python HUD (`ui/hud.html`, `ui/hud.py`) & system tray (`ui/tray.py`) |

---

## Sample Local Performance

Measured during local runs on Windows 11 with an RTX 4050 GPU (actual times vary by hardware, audio length, and network conditions):

- **Whisper STT transcription:** `~0.52–0.55s` after recording stops
- **Local Ollama (`qwen2.5:3b`, warm cache):** `~0.71s` response generation

---

## Project Structure

```text
jarvis/
├── core/
│   ├── brain.py          # Gemini client, manual tool-calling loop, error re-raise for fallback
│   ├── fast_router.py    # Fast local command matcher (runs before any LLM call)
│   ├── listener.py       # Wake-word listener and wake/sleep audio chimes
│   ├── local_llm.py      # Ollama client (qwen2.5:3b), connectivity check, local chat memory
│   ├── stt.py            # Local Whisper speech-to-text capture
│   └── tts.py            # Synchronous Windows SAPI5 / System.Speech output
├── memory/
│   └── store.py          # SQLite schema and queries for notes, facts, and reminders
├── tools/
│   ├── app_launcher.py   # Launch/close desktop apps and open websites
│   ├── productivity.py   # Notes, reminders, facts, and weather tools
│   └── system_ops.py     # Local Windows system actions
├── ui/
│   ├── hud.html          # Desktop HUD markup/styles
│   ├── hud.py            # HUD window controller and theme switching
│   └── tray.py           # System tray menu (HUD, wake, theme, clear memory, quit)
├── .gitignore            # Excludes .env, logs, __pycache__, SQLite DBs, and backup files
├── config.py             # API config, model choice, history limit, and system prompt
├── main.py               # Entry point, routing pipeline, worker threads, and port 47622 lock
├── requirements.txt      # Python dependencies
└── wake_watcher.py       # Standby wake-word watcher with port 47622 overlap guard
```

---

## Voice Commands & Controls

- **Wake phrase:** `"Hey Jarvis"` (or `"Hey Jarvis, wake up"` in standby watcher mode), or click the **MIC** orb / tray **Manual Wake** option.
- **Clear short-term chat memory:** `"clear memory"`, `"reset conversation"`, `"new chat"` *(long-term SQLite facts remain saved)*.
- **Exit / sleep Jarvis:** `"exit"`, `"quit"`, `"stop jarvis"`, `"goodbye"`, `"go to sleep"`, `"sleep mode"`.
- **Tray menu:** Toggle HUD, Manual Wake, Toggle Theme (dark/light), Clear Memory, Quit.

---

## Getting Started (Windows)

### Prerequisites

- Windows 10 or Windows 11 with a working microphone and speakers
- Python 3.12
- [Ollama](https://ollama.com/) installed locally
- A Google Gemini API key (optional — Jarvis still runs offline with Ollama)

### 1. Clone and create a virtual environment

```powershell
git clone [https://github.com/akib240103010/jarvis.git](https://github.com/akib240103010/jarvis.git)
cd jarvis
python -m venv C:\venvs\jarvis
C:\venvs\jarvis\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Pull the local model

```powershell
ollama pull qwen2.5:3b
```

Verify Ollama is responding at `http://127.0.0.1:11434`. Keeping models warm (e.g., `10m`) avoids cold-start latency between voice turns.

### 3. Configure environment variables

Create a `.env` file in the project root (already ignored by `.gitignore`) with your Gemini key matching the variable loaded in `config.py`:

```env
GEMINI_API_KEY=your_gemini_api_key_here
```

### 4. Run Jarvis

```powershell
python main.py
```

### 5. Optional: Background Wake Watcher (Task Scheduler)

To keep Jarvis listening in the background on login without opening a console window:

1. Create a Task Scheduler task named **`Jarvis Wake Watcher`** pointing to `C:\venvs\jarvis\Scripts\pythonw.exe` with argument `wake_watcher.py` and **Start in** set to the repository folder.
2. Under **Properties → Settings**, set **If the task is already running** to **Do not start a new instance** (`IgnoreNew`).
3. Logs are written to `watcher.log`, and headless `main.py` output is written to `jarvis.log`.

---

## Limitations & Roadmap

- **Windows-specific:** Audio output (`SAPI5`), Task Scheduler integration, and local system tools currently target Windows.
- **Offline knowledge boundary:** `qwen2.5:3b` runs entirely locally with no live web search, weather, or current-events access when offline.
- **Packaging:** Currently runs from source rather than a signed Windows `.exe` installer.
- **Planned improvements:** Add a short embedded demo GIF/video, automated unit tests for `fast_router.py` and `memory/store.py`, and configurable hotkeys for push-to-talk.

---

## Author

**Akib Aftab** — B.Tech CSE (AI & Data Science), IIIT Manipur  
GitHub: [@akib240103010](https://github.com/akib240103010)