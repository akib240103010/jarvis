from ctypes import POINTER, cast
import ctypes
from datetime import datetime
from pathlib import Path
import subprocess

import comtypes
from comtypes import CLSCTX_ALL
import psutil
import pyautogui
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
import screen_brightness_control as sbc


def _get_volume_interface():
    """Return the Windows master volume interface (supports old and new pycaw)."""
    comtypes.CoInitialize()
    speakers = AudioUtilities.GetSpeakers()
    if hasattr(speakers, "EndpointVolume"):
        return speakers.EndpointVolume
    interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def get_volume() -> str:
    """Get the current Windows system volume percentage and mute status."""
    try:
        volume = _get_volume_interface()
        percent = round(volume.GetMasterVolumeLevelScalar() * 100)
        muted = bool(volume.GetMute())
        state = "and muted" if muted else ""
        return f"System volume is at {percent} percent {state}.".strip()
    except Exception as e:
        return f"I couldn't read the system volume: {e}"


def set_volume(level: int) -> str:
    """Set the Windows system volume to a percentage from 0 to 100."""
    try:
        clamped = max(0, min(100, int(level)))
        volume = _get_volume_interface()
        volume.SetMasterVolumeLevelScalar(clamped / 100.0, None)
        if clamped > 0 and volume.GetMute():
            volume.SetMute(0, None)
        return f"Volume set to {clamped} percent."
    except Exception as e:
        return f"I couldn't change the volume: {e}"


def mute_volume(mute: bool = True) -> str:
    """Mute or unmute the Windows system audio. Pass True to mute, False to unmute."""
    try:
        volume = _get_volume_interface()
        volume.SetMute(1 if mute else 0, None)
        return "Audio muted." if mute else "Audio unmuted."
    except Exception as e:
        return f"I couldn't change the mute state: {e}"


def get_brightness() -> str:
    """Get the current laptop display brightness percentage."""
    try:
        levels = sbc.get_brightness()
        current = levels[0] if isinstance(levels, list) else levels
        return f"Screen brightness is at {current} percent."
    except Exception as e:
        return f"I couldn't read the screen brightness: {e}"


def set_brightness(level: int) -> str:
    """Set the laptop screen brightness to a percentage from 0 to 100."""
    try:
        clamped = max(0, min(100, int(level)))
        sbc.set_brightness(clamped)
        return f"Screen brightness set to {clamped} percent."
    except Exception as e:
        return f"I couldn't change the screen brightness: {e}"


def get_system_stats() -> str:
    """Return current CPU usage, RAM usage, and laptop battery status."""
    cpu = psutil.cpu_percent(interval=0.4)
    ram = psutil.virtual_memory().percent
    battery = psutil.sensors_battery()

    if battery is not None:
        plug_status = "plugged in" if battery.power_plugged else "on battery"
        battery_text = f"Battery is at {round(battery.percent)} percent and {plug_status}."
    else:
        battery_text = "No battery detected."

    return f"CPU usage is {round(cpu)} percent, RAM usage is {round(ram)} percent. {battery_text}"


def take_screenshot() -> str:
    """Capture a full-screen screenshot and save it in Pictures/Jarvis_Screenshots."""
    try:
        save_dir = Path.home() / "Pictures" / "Jarvis_Screenshots"
        save_dir.mkdir(parents=True, exist_ok=True)
        filename = f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        filepath = save_dir / filename
        pyautogui.screenshot(str(filepath))
        return f"Screenshot saved to Pictures under Jarvis Screenshots as {filename}."
    except Exception as e:
        return f"I couldn't take a screenshot: {e}"


def lock_screen() -> str:
    """Lock the Windows workstation immediately."""
    try:
        ctypes.windll.user32.LockWorkStation()
        return "Locking your screen now."
    except Exception as e:
        return f"I couldn't lock the screen: {e}"


def power_action(action: str, confirmed: bool = False) -> str:
    """Run a power action ('sleep', 'restart', or 'shutdown'). Requires confirmed=True."""
    act = action.lower().strip()
    if act not in ("sleep", "restart", "shutdown"):
        return "Unsupported power action. Use sleep, restart, or shutdown."

    if not confirmed:
        return f"Safety block: ask the user to confirm before running {act}."

    if act == "sleep":
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        return "Putting the PC to sleep."
    if act == "restart":
        subprocess.Popen(["shutdown", "/r", "/t", "5"])
        return "Restarting the PC in 5 seconds."
    subprocess.Popen(["shutdown", "/s", "/t", "5"])
    return "Shutting down the PC in 5 seconds."


if __name__ == "__main__":
    print("--- Testing system_ops.py ---")
    print(get_volume())
    print(get_brightness())
    print(get_system_stats())
    print(take_screenshot())