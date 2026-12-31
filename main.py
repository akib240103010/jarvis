from __future__ import annotations

import os
import socket
import sys
import threading
import time
import traceback
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
os.chdir(BASE_DIR)

# pythonw.exe runs with no terminal, so stdout/stderr are None.
# Redirecting prevents libraries from crashing silently and logs errors.
if sys.stdout is None or sys.stderr is None:
    log_file = open(
        os.path.join(BASE_DIR, "jarvis.log"),
        "a",
        encoding="utf-8",
        buffering=1,
    )
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

SLEEP_PHRASES = (
    "exit",
    "quit",
    "stop jarvis",
    "goodbye",
    "go to sleep",
    "sleep mode",
)
RESET_PHRASES = (
    "clear memory",
    "reset conversation",
    "new chat",
)

MAIN_LOCK_PORT = 47622
_instance_lock: socket.socket | None = None


def _log(message: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[Main {stamp}] {message}", flush=True)


def _drain_lock_probes(sock: socket.socket) -> None:
    """Close incoming port probes immediately so the listen backlog never fills."""
    while True:
        try:
            conn, _ = sock.accept()
            conn.close()
        except OSError:
            break


def _acquire_main_lock() -> bool:
    """Allow only one main.py instance at a time via an exclusive localhost port."""
    global _instance_lock
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind(("127.0.0.1", MAIN_LOCK_PORT))
        sock.listen(5)
        _instance_lock = sock
        threading.Thread(target=_drain_lock_probes, args=(sock,), daemon=True).start()
        return True
    except OSError:
        sock.close()
        return False


def _release_main_lock() -> None:
    global _instance_lock
    sock = _instance_lock
    _instance_lock = None
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass


def main() -> None:
    _log("Loading Jarvis modules...")
    from core.brain import JarvisBrain
    from core.fast_router import try_fast_command
    from core.listener import WakeWordListener, play_sleep_chime, play_wake_chime
    from core.local_llm import clear_local_memory, is_online, think_local
    from core.stt import listen
    from core.tts import speak
    from memory.store import init_db, pop_due_reminders
    from ui.hud import JarvisHUD
    from ui.tray import JarvisTray

    _log("Starting main() and initializing database...")
    init_db()

    stop_event = threading.Event()
    manual_wake_event = threading.Event()

    hud: JarvisHUD | None = None
    tray: JarvisTray | None = None
    brain: JarvisBrain | None = None

    def request_shutdown() -> None:
        if stop_event.is_set():
            return
        _log("Shutdown requested.")
        stop_event.set()
        if tray:
            tray.stop()
        if hud:
            hud.quit()

    def trigger_manual_wake() -> None:
        manual_wake_event.set()

    def clear_chat_memory() -> None:
        if brain:
            brain.clear_memory()
        clear_local_memory()
        if hud:
            hud.set_state("idle", "Short-term chat memory cleared.")

    def confirm_action(question: str) -> bool:
        """Ask the user for spoken confirmation before executing a risky action."""
        if hud:
            hud.show()
            hud.set_state("confirm", question)
        speak(question)
        play_wake_chime()
        answer = listen()

        if not answer:
            play_sleep_chime()
            return False

        reject_words = ("no", "cancel", "stop", "don't", "abort", "never")
        confirm_words = ("yes", "yeah", "yep", "confirm", "sure", "proceed", "go ahead", "do it")

        if any(word in answer for word in reject_words):
            return False
        return any(word in answer for word in confirm_words)

    def reminder_watcher() -> None:
        """Check SQLite every 5 seconds and announce due reminders on the HUD and speakers."""
        while not stop_event.wait(5.0):
            try:
                due = pop_due_reminders()
                for item in due:
                    msg = item["message"]
                    print(f"\n[Reminder Triggered] {msg}", flush=True)
                    if hud:
                        hud.show()
                        hud.set_state("reminder", f"Reminder: {msg}")
                    play_wake_chime()
                    speak(f"Reminder: {msg}")
                    if hud and not stop_event.is_set():
                        hud.set_state("idle", 'Say "Hey Jarvis" or click the MIC orb')
            except Exception as e:
                _log(f"Reminder watcher error: {e}")

    def assistant_loop() -> None:
        nonlocal brain
        try:
            _log("Initializing JarvisBrain...")
            if hud:
                hud.set_state("thinking", "Starting Jarvis systems...")

            try:
                brain = JarvisBrain(confirm_callback=confirm_action)
            except Exception as e:
                _log(f"Gemini init unavailable ({e}); continuing in offline mode.")
                brain = None

            _log("Loading WakeWordListener...")
            listener = WakeWordListener()

            greeting = (
                "Jarvis is online and ready."
                if (brain is not None and is_online())
                else "Jarvis is ready in offline mode."
            )
            if hud:
                hud.set_state("speaking", greeting)
            speak(greeting)

            while not stop_event.is_set():
                if hud:
                    hud.set_state("idle", 'Say "Hey Jarvis" or click the MIC orb')

                woke = listener.wait_for_wake_word(
                    stop_event=stop_event,
                    manual_wake_event=manual_wake_event,
                )
                if not woke or stop_event.is_set():
                    break

                if hud:
                    hud.show()
                    hud.set_state("listening", "Listening for your command...")
                play_wake_chime()

                t0 = time.perf_counter()
                command = listen()
                t_stt = time.perf_counter() - t0
                if stop_event.is_set():
                    break

                if not command:
                    play_sleep_chime()
                    continue

                if any(phrase in command for phrase in SLEEP_PHRASES):
                    if hud:
                        hud.set_state("speaking", "Going to sleep. Say Hey Jarvis anytime.")
                    speak("Going to sleep. Say Hey Jarvis whenever you need me.")
                    request_shutdown()
                    break

                if any(phrase in command for phrase in RESET_PHRASES):
                    clear_chat_memory()
                    if hud:
                        hud.set_state("speaking", "Short-term chat memory cleared.")
                    speak("Short-term conversation cleared. Your long-term memories are still saved.")
                    continue

                if hud:
                    hud.set_state("thinking", f"You: {command}")

                t1 = time.perf_counter()
                try:
                    reply = try_fast_command(command)
                except Exception as e:
                    _log(f"Fast router error: {e}")
                    reply = None

                route = "FAST"
                if reply is None:
                    if brain is not None and is_online():
                        try:
                            reply = brain.think(command)
                            route = "GEMINI"
                        except Exception as e:
                            _log(f"Gemini failed ({e}); falling back to Ollama.")
                            reply = think_local(command)
                            route = "OLLAMA"
                    else:
                        reply = think_local(command)
                        route = "OLLAMA"
                t_act = time.perf_counter() - t1

                if stop_event.is_set():
                    break

                if hud:
                    hud.set_state("speaking", reply)
                _log(f"[{route}] {reply}")
                t2 = time.perf_counter()
                speak(reply)
                t_tts = time.perf_counter() - t2

                _log(f"Timing [{route}] -> STT: {t_stt:.2f}s | Action: {t_act:.2f}s | TTS: {t_tts:.2f}s")
        except Exception as e:
            _log(f"Assistant loop error: {e}")
            traceback.print_exc()

    _log("Creating HUD and system tray...")
    hud = JarvisHUD(
        on_manual_wake=trigger_manual_wake,
        on_quit=request_shutdown,
        theme="dark",
    )
    tray = JarvisTray(
        on_toggle_hud=hud.toggle,
        on_manual_wake=trigger_manual_wake,
        on_toggle_theme=hud.toggle_theme,
        on_clear_memory=clear_chat_memory,
        on_quit=request_shutdown,
    )

    tray.start()
    threading.Thread(target=reminder_watcher, daemon=True).start()
    threading.Thread(target=assistant_loop, daemon=True).start()

    try:
        _log("Starting HUD loop...")
        hud.run()
        _log("HUD loop exited normally.")
    except KeyboardInterrupt:
        _log("Interrupted by keyboard.")
        request_shutdown()
    except Exception as e:
        _log(f"HUD loop error: {e}")
        traceback.print_exc()
    finally:
        stop_event.set()
        tray.stop()
        _log("Main cleanup complete.")


if __name__ == "__main__":
    if not _acquire_main_lock():
        _log("Jarvis is already running. Exiting duplicate instance.")
        sys.exit(0)
    try:
        main()
    finally:
        _release_main_lock()