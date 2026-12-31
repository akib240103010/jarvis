import json
import os
import re
import socket
import threading
import urllib.error
import urllib.request

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434/api/chat")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")  # Also works with "qwen3:4b-instruct"
MAX_HISTORY = 6
REQUEST_TIMEOUT = 60.0
KEEP_ALIVE = os.getenv("OLLAMA_KEEP_ALIVE", "10m")

SYSTEM_PROMPT = (
    "You are Jarvis, a concise offline desktop voice assistant. "
    "Answer directly in 1 short sentence (under 20 words unless asked for details). "
    "Do not use markdown, bullet points, or emojis. "
    "If a request needs live internet data, say briefly that you are offline."
)

_history: list[dict[str, str]] = []
_lock = threading.Lock()


def is_online(timeout: float = 0.8) -> bool:
    """Fast TCP check to avoid stalling on Gemini timeouts when offline."""
    try:
        with socket.create_connection(("1.1.1.1", 53), timeout=timeout):
            return True
    except OSError:
        return False


def clear_local_memory() -> None:
    with _lock:
        _history.clear()


def _strip_think_tags(text: str) -> str:
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    cleaned = re.sub(r"<think>.*$", "", cleaned, flags=re.S)
    cleaned = re.sub(r"[*`#_~>]+", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def think_local(prompt: str) -> str:
    """Send a prompt to local Ollama when offline or when Gemini fails."""
    user_text = (prompt or "").strip()
    if not user_text:
        return ""

    with _lock:
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *_history[-MAX_HISTORY:],
            {"role": "user", "content": user_text},
        ]

    payload = json.dumps(
        {
            "model": OLLAMA_MODEL,
            "messages": messages,
            "stream": False,
            "keep_alive": KEEP_ALIVE,  # Keeps the model warm between voice commands
            "options": {
                "num_predict": 120,
                "num_ctx": 1024,  # Smaller context window reduces VRAM and RAM usage
            },
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        raw_reply = (data.get("message") or {}).get("content", "")
        reply = _strip_think_tags(raw_reply)
        if not reply:
            return "I did not get a response from the local model."

        with _lock:
            _history.append({"role": "user", "content": user_text})
            _history.append({"role": "assistant", "content": reply})
            if len(_history) > MAX_HISTORY * 2:
                del _history[:-MAX_HISTORY * 2]
        return reply
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace").strip()
        print(f"[Ollama HTTP {e.code}] {detail}", flush=True)
        if e.code == 404:
            return f"Local model {OLLAMA_MODEL} is not downloaded yet."
        if e.code == 500 and (
            "out of memory" in detail.lower() or "unable to allocate" in detail.lower()
        ):
            return "The local model ran out of memory. Close heavy apps or switch to a smaller model."
        return "The local model returned an error."
    except urllib.error.URLError:
        return "I am offline and Ollama is not running. Local system commands still work."
    except TimeoutError:
        return "The local model took too long to respond."
    except Exception as e:
        print(f"[Ollama Error] {e}", flush=True)
        return "I hit an error talking to the local model."