import os
import subprocess
import urllib.parse
import webbrowser

import psutil

# Map friendly spoken names -> Windows launch commands
APP_COMMANDS: dict[str, list[str] | str] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "file explorer": ["explorer.exe"],
    "explorer": ["explorer.exe"],
    "task manager": ["taskmgr.exe"],
    "terminal": ["wt.exe"],
    "powershell": ["powershell.exe"],
    "cmd": ["cmd.exe"],
    "command prompt": ["cmd.exe"],
    "chrome": ["cmd", "/c", "start", "", "chrome"],
    "google chrome": ["cmd", "/c", "start", "", "chrome"],
    "edge": ["cmd", "/c", "start", "", "msedge"],
    "microsoft edge": ["cmd", "/c", "start", "", "msedge"],
    "vs code": ["cmd", "/c", "start", "", "code"],
    "vscode": ["cmd", "/c", "start", "", "code"],
    "code": ["cmd", "/c", "start", "", "code"],
    "spotify": ["cmd", "/c", "start", "", "spotify:"],
    "settings": "ms-settings:",
}

# Map friendly spoken names -> executable process names for closing
APP_PROCESSES: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["CalculatorApp.exe", "calc.exe"],
    "calc": ["CalculatorApp.exe", "calc.exe"],
    "paint": ["mspaint.exe"],
    "chrome": ["chrome.exe"],
    "google chrome": ["chrome.exe"],
    "edge": ["msedge.exe"],
    "microsoft edge": ["msedge.exe"],
    "vs code": ["Code.exe"],
    "vscode": ["Code.exe"],
    "spotify": ["Spotify.exe"],
}

# Shortcut websites
WEBSITE_SHORTCUTS: dict[str, str] = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "github": "https://github.com",
    "gmail": "https://mail.google.com",
    "linkedin": "https://www.linkedin.com",
    "leetcode": "https://leetcode.com",
    "codeforces": "https://codeforces.com",
}


def open_app(app_name: str) -> str:
    """Open a Windows desktop application by common name (e.g., 'notepad', 'chrome', 'vs code')."""
    key = app_name.lower().strip()
    target = APP_COMMANDS.get(key)

    try:
        if isinstance(target, str):
            os.startfile(target)
        elif isinstance(target, list):
            subprocess.Popen(target)
        else:
            # Fallback: let Windows resolve registered app names
            subprocess.Popen(["cmd", "/c", "start", "", key])
        return f"Opening {app_name}."
    except Exception as e:
        return f"I couldn't open {app_name}: {e}"


def close_app(app_name: str) -> str:
    """Close a running Windows application by common name (e.g., 'notepad', 'chrome')."""
    key = app_name.lower().strip()
    targets = APP_PROCESSES.get(key, [f"{key}.exe"])
    target_set = {name.lower() for name in targets}

    closed = 0
    for proc in psutil.process_iter(["name"]):
        try:
            proc_name = (proc.info["name"] or "").lower()
            if proc_name in target_set:
                proc.terminate()
                closed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    if closed > 0:
        return f"Closed {app_name}."
    return f"{app_name} does not appear to be running."


def open_website(site: str) -> str:
    """Open a website in the default browser using a shortcut name or URL."""
    cleaned = site.lower().strip()
    url = WEBSITE_SHORTCUTS.get(cleaned)

    if not url:
        if cleaned.startswith(("http://", "https://")):
            url = cleaned
        elif "." in cleaned:
            url = f"https://{cleaned}"
        else:
            url = f"https://www.{cleaned}.com"

    webbrowser.open(url)
    return f"Opening {site} in your browser."


def search_web(query: str, engine: str = "google") -> str:
    """Search Google or YouTube in the default web browser."""
    encoded = urllib.parse.quote_plus(query.strip())
    eng = engine.lower().strip()

    if eng == "youtube":
        url = f"https://www.youtube.com/results?search_query={encoded}"
        webbrowser.open(url)
        return f"Searching YouTube for {query}."

    url = f"https://www.google.com/search?q={encoded}"
    webbrowser.open(url)
    return f"Searching Google for {query}."


if __name__ == "__main__":
    import time

    print("--- Testing app_launcher.py ---")
    print(open_app("notepad"))
    time.sleep(2)
    print(close_app("notepad"))