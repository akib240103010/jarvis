import base64
from collections.abc import Callable
from datetime import datetime
import json
from pathlib import Path
import re
import threading
import time

import psutil
import requests
import webview

from config import DEFAULT_CITY
from memory.store import get_fact, get_pending_reminders, search_notes
from tools.app_launcher import open_app, open_website, search_web
from tools.system_ops import (
    get_brightness,
    get_volume,
    lock_screen,
    set_brightness,
    set_volume,
    take_screenshot,
)

UI_DIR = Path(__file__).resolve().parent
HUD_HTML_PATH = UI_DIR / "hud.html"

_WX_CODES: dict[int, str] = {
    0: "Clear Sky",
    1: "Mainly Clear",
    2: "Partly Cloudy",
    3: "Overcast",
    45: "Foggy",
    51: "Light Drizzle",
    61: "Light Rain",
    63: "Moderate Rain",
    65: "Heavy Rain",
    80: "Rain Showers",
    95: "Thunderstorm",
}


def _extract_percent(text: str) -> int | None:
    m = re.search(r"(\d{1,3})\s*percent", text)
    return max(0, min(100, int(m.group(1)))) if m else None


def _load_avatar_data_url() -> str | None:
    """Load ui/avatar.(png|jpg|jpeg|webp) as a data URI if the user adds one."""
    for ext, mime in (
        ("png", "image/png"),
        ("jpg", "image/jpeg"),
        ("jpeg", "image/jpeg"),
        ("webp", "image/webp"),
    ):
        candidate = UI_DIR / f"avatar.{ext}"
        if candidate.is_file():
            raw = base64.b64encode(candidate.read_bytes()).decode("ascii")
            return f"data:{mime};base64,{raw}"
    return None


class _BridgeAPI:
    """Methods callable from hud.html via window.pywebview.api.*"""

    def __init__(self, hud: "JarvisHUD") -> None:
        self._hud = hud

    def request_initial_data(self) -> None:
        self._hud._push_initial_snapshot()

    def manual_wake(self) -> None:
        self._hud._on_manual_wake()

    def open_app(self, name: str) -> None:
        threading.Thread(target=open_app, args=(name,), daemon=True).start()

    def open_site(self, site: str) -> None:
        threading.Thread(target=open_website, args=(site,), daemon=True).start()

    def search_google(self, query: str) -> None:
        threading.Thread(target=search_web, args=(query, "google"), daemon=True).start()

    def lock_pc(self) -> None:
        threading.Thread(target=lock_screen, daemon=True).start()

    def take_shot(self) -> None:
        def _job() -> None:
            msg = take_screenshot()
            self._hud.set_state("idle", msg)
        threading.Thread(target=_job, daemon=True).start()

    def set_vol(self, level: int) -> None:
        threading.Thread(target=set_volume, args=(int(level),), daemon=True).start()

    def set_brt(self, level: int) -> None:
        threading.Thread(target=set_brightness, args=(int(level),), daemon=True).start()

    def toggle_theme(self) -> None:
        self._hud.toggle_theme()

    def toggle_fullscreen(self) -> None:
        self._hud._toggle_fullscreen()

    def hide_window(self) -> None:
        self._hud.hide()

    def quit_app(self) -> None:
        if self._hud._on_quit:
            threading.Thread(target=self._hud._on_quit, daemon=True).start()
        else:
            self._hud.quit()


class JarvisHUD:
    def __init__(
        self,
        on_manual_wake: Callable[[], None],
        on_quit: Callable[[], None] | None = None,
        theme: str = "dark",
    ) -> None:
        self._on_manual_wake = on_manual_wake
        self._on_quit = on_quit
        self.theme_name = "light" if theme == "light" else "dark"

        self._state = "idle"
        self._subtitle = 'Say "Hey Jarvis" or click the MIC orb below to engage.'
        self._visible = True
        self._ready = False
        self._closed = False
        self._stop_bg = threading.Event()

        net = psutil.net_io_counters()
        self._last_sent = net.bytes_sent
        self._last_recv = net.bytes_recv
        self._last_vol: int | None = None
        self._last_brt: int | None = None
        self._last_weather: dict | None = None

        self._api = _BridgeAPI(self)
        bg = "#eef6fc" if self.theme_name == "light" else "#000308"

        self._window = webview.create_window(
            title="J.A.R.V.I.S // Holographic HUD",
            url=HUD_HTML_PATH.resolve().as_uri(),
            js_api=self._api,
            width=1280,
            height=760,
            min_size=(960, 620),
            frameless=True,
            easy_drag=False,
            background_color=bg,
            text_select=False,
        )
        self._window.events.loaded += self._on_loaded
        self._window.events.closed += self._on_closed

    def _eval(self, js: str) -> None:
        if not self._ready or self._closed:
            return
        try:
            self._window.evaluate_js(js)
        except Exception:
            pass

    def _on_loaded(self) -> None:
        self._ready = True
        self._push_initial_snapshot()
        threading.Thread(target=self._telemetry_loop, daemon=True).start()
        threading.Thread(target=self._db_loop, daemon=True).start()
        threading.Thread(target=self._weather_loop, daemon=True).start()

    def _on_closed(self) -> None:
        self._closed = True
        self._stop_bg.set()
        if self._on_quit:
            self._on_quit()

    def _push_initial_snapshot(self) -> None:
        self._eval(f"window.jarvisSetTheme({json.dumps(self.theme_name)})")
        self._eval(
            f"window.jarvisUpdateState({json.dumps(self._state)}, {json.dumps(self._subtitle)})"
        )
        avatar = _load_avatar_data_url()
        if avatar:
            self._eval(f"window.jarvisSetAvatar({json.dumps(avatar)})")
        if self._last_weather:
            self._eval(f"window.jarvisUpdateWeather({json.dumps(self._last_weather)})")
        self._push_db()

    def _push_db(self) -> None:
        try:
            notes = [f"{n['title']}: {n['content'][:36]}" for n in search_notes("")[:3]]
            rems = []
            for r in get_pending_reminders()[:3]:
                dt = datetime.strptime(r["remind_at"], "%Y-%m-%d %H:%M:%S")
                when = dt.strftime("%I:%M %p").lstrip("0")
                rems.append(f"[{when}] {r['message'][:28]}")
            self._eval(f"window.jarvisUpdateDb({json.dumps(notes)}, {json.dumps(rems)})")
        except Exception:
            pass

    def _telemetry_loop(self) -> None:
        tick = 0
        while not self._stop_bg.is_set() and not self._closed:
            if self._visible:
                try:
                    cpu = psutil.cpu_percent(interval=None)
                    ram = psutil.virtual_memory().percent
                    swap = psutil.swap_memory().percent
                    disk = psutil.disk_usage("C:\\").percent

                    batt = psutil.sensors_battery()
                    bat_pct = float(batt.percent) if batt else 100.0
                    plugged = bool(batt.power_plugged) if batt else True

                    boot_sec = int(time.time() - psutil.boot_time())
                    hrs, rem = divmod(max(0, boot_sec), 3600)
                    uptime = f"{hrs}h {rem // 60:02d}m"

                    net = psutil.net_io_counters()
                    up_kb = max(0.0, (net.bytes_sent - self._last_sent) / 1024.0)
                    dn_kb = max(0.0, (net.bytes_recv - self._last_recv) / 1024.0)
                    self._last_sent, self._last_recv = net.bytes_sent, net.bytes_recv

                    # Poll Windows COM volume/brightness every ~4s instead of every second
                    if tick % 4 == 0:
                        self._last_vol = _extract_percent(get_volume())
                        self._last_brt = _extract_percent(get_brightness())

                    payload = {
                        "cpu": cpu,
                        "ram": ram,
                        "swap": swap,
                        "disk": disk,
                        "bat": bat_pct,
                        "plugged": plugged,
                        "uptime": uptime,
                        "up_kb": up_kb,
                        "dn_kb": dn_kb,
                        "vol": self._last_vol,
                        "brt": self._last_brt,
                    }
                    self._eval(f"window.jarvisUpdateTelemetry({json.dumps(payload)})")
                except Exception:
                    pass
                tick += 1
            self._stop_bg.wait(1.0)

    def _db_loop(self) -> None:
        while not self._stop_bg.is_set() and not self._closed:
            if self._visible:
                self._push_db()
            self._stop_bg.wait(4.0)

    def _weather_loop(self) -> None:
        while not self._stop_bg.is_set() and not self._closed:
            city = DEFAULT_CITY or get_fact("home_city") or get_fact("city") or "Patna"
            try:
                geo = requests.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": city, "count": 1, "language": "en", "format": "json"},
                    timeout=6,
                ).json()
                results = geo.get("results")
                if results:
                    place = results[0]
                    wx = requests.get(
                        "https://api.open-meteo.com/v1/forecast",
                        params={
                            "latitude": place["latitude"],
                            "longitude": place["longitude"],
                            "current": "temperature_2m,weather_code",
                        },
                        timeout=6,
                    ).json()
                    payload = {
                        "temp": round(wx["current"]["temperature_2m"]),
                        "city": place.get("name", city),
                        "cond": _WX_CODES.get(int(wx["current"]["weather_code"]), "Clear"),
                    }
                    self._last_weather = payload
                    self._eval(f"window.jarvisUpdateWeather({json.dumps(payload)})")
            except Exception:
                pass
            self._stop_bg.wait(900.0)  # refresh every 15 min

    def _toggle_fullscreen(self) -> None:
        try:
            self._window.toggle_fullscreen()
        except Exception:
            pass

    # --- Thread-Safe Public API (Matches main.py & ui/tray.py) ---

    def set_state(self, state: str, subtitle: str = "") -> None:
        self._state = state
        if subtitle:
            self._subtitle = subtitle if len(subtitle) <= 180 else subtitle[:177] + "..."
        self._eval(
            f"window.jarvisUpdateState({json.dumps(self._state)}, {json.dumps(self._subtitle)})"
        )

    def show(self) -> None:
        self._visible = True
        try:
            self._window.show()
        except Exception:
            pass

    def hide(self) -> None:
        self._visible = False
        try:
            self._window.hide()
        except Exception:
            pass

    def toggle(self) -> None:
        if self._visible:
            self.hide()
        else:
            self.show()

    def toggle_theme(self) -> None:
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self._eval(f"window.jarvisSetTheme({json.dumps(self.theme_name)})")

    def quit(self) -> None:
        self._closed = True
        self._stop_bg.set()
        try:
            self._window.destroy()
        except Exception:
            pass

    def run(self) -> None:
        """Start the WebView2 UI loop (must be called on the main thread)."""
        webview.start(debug=False)