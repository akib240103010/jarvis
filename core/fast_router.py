import ctypes
from datetime import datetime
import os
import re
import shutil
import subprocess
import urllib.parse
import webbrowser

from core.local_llm import is_online

OFFLINE_CHECK_TIMEOUT = 0.5

# Known web services intercepted before falling through to app launching or LLMs.
WEB_SITES: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "leetcode": "https://leetcode.com",
    "codeforces": "https://codeforces.com",
    "reddit": "https://www.reddit.com",
    "instagram": "https://www.instagram.com",
    "whatsapp web": "https://web.whatsapp.com",
    "linkedin": "https://www.linkedin.com",
    "stackoverflow": "https://stackoverflow.com",
    "stack overflow": "https://stackoverflow.com",
    "chatgpt": "https://chatgpt.com",
    "spotify web": "https://open.spotify.com",
}

LOCAL_APPS: dict[str, list[str] | str] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "command prompt": ["cmd.exe"],
    "cmd": ["cmd.exe"],
    "powershell": ["powershell.exe"],
    "terminal": ["wt.exe"],
    "file explorer": ["explorer.exe"],
    "explorer": ["explorer.exe"],
    "task manager": ["taskmgr.exe"],
    "settings": "ms-settings:",
    "vs code": "code",
    "vscode": "code",
    "chrome": "chrome",
    "brave": "brave",
    "edge": "msedge",
}

DOMAIN_RE = re.compile(
    r"\b(?:open|go to|launch|visit)\s+((?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?)\b",
    re.I,
)
YOUTUBE_PLAY_RE = re.compile(
    r"\b(?:play|watch)\s+(.+?)\s+on\s+youtube\b|\bsearch\s+youtube\s+for\s+(.+)",
    re.I,
)
WEB_SEARCH_RE = re.compile(
    r"\b(?:search\s+(?:the\s+web\s+|online\s+|google\s+)?for|google|look\s+up)\s+(.+)",
    re.I,
)
WEATHER_RE = re.compile(
    r"\b(?:weather|forecast|temperature\s+outside|rain\s+today|will\s+it\s+rain)\b",
    re.I,
)
LIVE_INFO_RE = re.compile(
    r"\b(?:latest\s+news|today'?s?\s+news|headlines|live\s+score|stock\s+price|"
    r"share\s+price|crypto\s+price|bitcoin\s+price|exchange\s+rate)\b",
    re.I,
)
ONLINE_ACCOUNT_RE = re.compile(
    r"\b(?:check\s+(?:my\s+)?(?:email|gmail|inbox)|send\s+(?:an?\s+)?email)\b",
    re.I,
)

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _clamp(value: int, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, int(value)))


def _require_online(action_label: str) -> str | None:
    """Return an immediate spoken refusal when offline, or None if connected."""
    if not is_online(timeout=OFFLINE_CHECK_TIMEOUT):
        return f"You are offline, so I cannot {action_label} right now."
    return None


def _get_brightness() -> int | None:
    try:
        import screen_brightness_control as sbc

        val = sbc.get_brightness(display=0)
        if isinstance(val, list):
            return int(val[0]) if val else None
        return int(val)
    except Exception:
        pass

    try:
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness | "
                "Select-Object -First 1).CurrentBrightness",
            ],
            text=True,
            timeout=4,
            creationflags=NO_WINDOW,
        ).strip()
        return int(out) if out.isdigit() else None
    except Exception:
        return None


def _set_brightness(target: int) -> str:
    level = _clamp(target)
    try:
        import screen_brightness_control as sbc

        sbc.set_brightness(level)
        return f"Brightness set to {level} percent."
    except Exception:
        pass

    try:
        script = (
            "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods | "
            "Select-Object -First 1; "
            f"if ($m) {{ Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness "
            f"-Arguments @{{Timeout=1; Brightness={level}}} | Out-Null }}"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            check=True,
            timeout=4,
            creationflags=NO_WINDOW,
        )
        return f"Brightness set to {level} percent."
    except Exception:
        return "I could not change the screen brightness on this display."


def _press_media_key(vk_code: int, times: int = 1) -> None:
    user32 = ctypes.windll.user32
    keyeventf_keyup = 0x0002
    for _ in range(max(1, times)):
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, keyeventf_keyup, 0)


def _adjust_volume(delta: int | None = None, target: int | None = None) -> str:
    try:
        from pycaw.pycaw import AudioUtilities

        device = AudioUtilities.GetSpeakers()
        if hasattr(device, "volume_percent"):
            current = int(round(float(device.volume_percent)))
            new_val = _clamp(current + delta if delta is not None else target)
            device.volume_percent = new_val
            return f"Volume set to {new_val} percent."
    except Exception:
        pass

    # Fallback using Windows media keys (each tap adjusts volume by ~2%).
    if delta is not None:
        vk = 0xAF if delta > 0 else 0xAE
        steps = max(1, round(abs(delta) / 2))
        _press_media_key(vk, steps)
        direction = "increased" if delta > 0 else "decreased"
        return f"Volume {direction}."
    return "Volume control library is unavailable right now."


def _set_mute(mute: bool) -> str:
    try:
        from pycaw.pycaw import AudioUtilities

        device = AudioUtilities.GetSpeakers()
        volume = device.EndpointVolume
        volume.SetMute(1 if mute else 0, None)
        return "Audio muted." if mute else "Audio unmuted."
    except Exception:
        _press_media_key(0xAD, 1)
        return "Toggled mute."


def _launch_local_app(alias: str) -> str | None:
    spec = LOCAL_APPS.get(alias)
    if spec is None:
        return None
    try:
        if isinstance(spec, list):
            subprocess.Popen(spec)
        elif spec.endswith(":"):
            os.startfile(spec)
        else:
            exe = shutil.which(spec)
            if exe:
                subprocess.Popen([exe])
            else:
                subprocess.Popen(["cmd", "/c", "start", "", spec], creationflags=NO_WINDOW)
        return f"Opening {alias}."
    except Exception:
        return f"I could not open {alias}."


def check_offline_web_guard(command: str) -> str | None:
    """
    Fast guard for internet-dependent commands.
    Returns a spoken message immediately when offline, or None to continue routing.
    """
    cmd = (command or "").strip().lower()
    if not cmd:
        return None

    if WEATHER_RE.search(cmd):
        return _require_online("check the weather")

    if LIVE_INFO_RE.search(cmd):
        return _require_online("fetch live online information")

    if ONLINE_ACCOUNT_RE.search(cmd):
        return _require_online("access your online email")

    if YOUTUBE_PLAY_RE.search(cmd):
        return _require_online("search or play videos on YouTube")

    if WEB_SEARCH_RE.search(cmd):
        return _require_online("search the web")

    domain_match = DOMAIN_RE.search(cmd)
    if domain_match:
        return _require_online(f"open {domain_match.group(1)}")

    for site_name in WEB_SITES:
        if re.search(rf"\b(?:open|go to|launch|visit)\s+{re.escape(site_name)}\b", cmd):
            return _require_online(f"open {site_name}")

    return None


def _handle_online_command(cmd: str) -> str | None:
    """Execute web-dependent commands only after confirming connectivity."""
    yt_match = YOUTUBE_PLAY_RE.search(cmd)
    if yt_match:
        query = (yt_match.group(1) or yt_match.group(2) or "").strip()
        if query:
            url = f"https://www.youtube.com/results?search_query={urllib.parse.quote_plus(query)}"
            webbrowser.open(url)
            return f"Searching YouTube for {query}."

    search_match = WEB_SEARCH_RE.search(cmd)
    if search_match:
        query = search_match.group(1).strip()
        if query:
            url = f"https://www.google.com/search?q={urllib.parse.quote_plus(query)}"
            webbrowser.open(url)
            return f"Searching Google for {query}."

    domain_match = DOMAIN_RE.search(cmd)
    if domain_match:
        raw_url = domain_match.group(1)
        url = raw_url if raw_url.startswith(("http://", "https://")) else f"https://{raw_url}"
        webbrowser.open(url)
        return f"Opening {raw_url}."

    for site_name, url in WEB_SITES.items():
        if re.search(rf"\b(?:open|go to|launch|visit)\s+{re.escape(site_name)}\b", cmd):
            webbrowser.open(url)
            return f"Opening {site_name}."

    return None


def try_fast_command(command: str) -> str | None:
    """
    Handle fast local commands and guard web commands when offline.
    Returns a spoken string when handled, or None to fall through to Gemini / Ollama.
    """
    cmd = (command or "").strip().lower()
    if not cmd:
        return None

    # 1. Local commands stay instantaneous (no network check needed).
    if re.search(r"\b(?:what(?:'s| is) the time|current time|time is it|tell me the time)\b", cmd):
        now = datetime.now().strftime("%I:%M %p").lstrip("0")
        return f"It is {now}."

    if re.search(r"\b(?:what(?:'s| is) the date|today'?s? date|what day is it)\b", cmd):
        return datetime.now().strftime("Today is %A, %B %d, %Y.").replace(" 0", " ")

    # Brightness controls
    if "brightness" in cmd or re.search(r"\bdim\s+(?:the\s+)?screen\b", cmd):
        m_set = re.search(r"\b(?:set|change)\s+(?:the\s+)?brightness\s+(?:to|at)\s+(\d{1,3})", cmd)
        if m_set:
            return _set_brightness(int(m_set.group(1)))

        m_num = re.search(r"(\d{1,3})", cmd)
        step = int(m_num.group(1)) if m_num else 20
        current = _get_brightness()

        if re.search(r"\b(?:increase|raise|turn up|brighten|up)\b", cmd):
            return _set_brightness((current if current is not None else 50) + step)
        if re.search(r"\b(?:decrease|lower|turn down|dim|down)\b", cmd):
            return _set_brightness((current if current is not None else 50) - step)
        if m_num:
            return _set_brightness(int(m_num.group(1)))
        if current is not None:
            return f"Brightness is currently {current} percent."

    # Mute / unmute & volume controls
    if re.search(r"\bunmute\b", cmd):
        return _set_mute(False)
    if re.search(r"\bmute\b", cmd):
        return _set_mute(True)

    if "volume" in cmd:
        m_set = re.search(r"\b(?:set|change)\s+(?:the\s+)?volume\s+(?:to|at)\s+(\d{1,3})", cmd)
        if m_set:
            return _adjust_volume(target=int(m_set.group(1)))
        m_num = re.search(r"(\d{1,3})", cmd)
        step = int(m_num.group(1)) if m_num else 10
        if re.search(r"\b(?:increase|raise|turn up|up|louder)\b", cmd):
            return _adjust_volume(delta=step)
        if re.search(r"\b(?:decrease|lower|turn down|down|quieter)\b", cmd):
            return _adjust_volume(delta=-step)

    # Lock screen
    if re.search(r"\block\s+(?:my\s+)?(?:pc|laptop|computer|screen)\b", cmd):
        ctypes.windll.user32.LockWorkStation()
        return "Locking your screen."

    # 2. Offline guard: block web-dependent commands immediately before opening anything or stalling.
    guard_reply = check_offline_web_guard(cmd)
    if guard_reply is not None:
        return guard_reply

    # 3. Online web actions (only reached when is_online() returned True).
    online_reply = _handle_online_command(cmd)
    if online_reply is not None:
        return online_reply

    # 4. Local desktop applications (work offline).
    for alias in sorted(LOCAL_APPS, key=len, reverse=True):
        if re.search(rf"\b(?:open|launch|start)\s+{re.escape(alias)}\b", cmd):
            return _launch_local_app(alias)

    return None