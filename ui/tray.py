from collections.abc import Callable
import threading

from PIL import Image, ImageDraw
import pystray


def _create_tray_icon_image() -> Image.Image:
    """Draw a clean 64x64 cyan arc-reactor style icon in memory."""
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark navy circular background
    draw.ellipse((4, 4, size - 4, size - 4), fill=(15, 23, 42, 255), outline=(56, 189, 248, 255), width=4)
    # Inner glowing cyan core
    draw.ellipse((20, 20, size - 20, size - 20), fill=(56, 189, 248, 255))
    return img


class JarvisTray:
    def __init__(
        self,
        on_toggle_hud: Callable[[], None],
        on_manual_wake: Callable[[], None],
        on_toggle_theme: Callable[[], None],
        on_clear_memory: Callable[[], None],
        on_quit: Callable[[], None],
    ) -> None:
        menu = pystray.Menu(
            pystray.MenuItem("Show / Hide HUD", lambda icon, item: on_toggle_hud(), default=True),
            pystray.MenuItem("Listen Now", lambda icon, item: on_manual_wake()),
            pystray.MenuItem("Toggle Dark / Light Theme", lambda icon, item: on_toggle_theme()),
            pystray.MenuItem("Clear Chat Memory", lambda icon, item: on_clear_memory()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Jarvis", lambda icon, item: on_quit()),
        )

        self.icon = pystray.Icon(
            name="Jarvis",
            icon=_create_tray_icon_image(),
            title="Jarvis AI Assistant",
            menu=menu,
        )
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start the Windows system tray icon on a background daemon thread."""
        self._thread = threading.Thread(target=self.icon.run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Remove the tray icon cleanly on exit."""
        try:
            self.icon.stop()
        except Exception:
            pass