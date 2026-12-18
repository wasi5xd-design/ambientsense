"""Module 7.5 Local Notification (R6): show each event on the Pi's own screen.

Same hardware-abstraction idea as the sensors: a Display has one method,
show(lines). OledDisplay draws on the SSD1306 with luma.oled; ConsoleDisplay
prints a little box in the terminal, so the laptop needs no hardware.
The Notifier decides WHAT to show and for HOW LONG; the display only draws.
"""
import logging
import time
from datetime import datetime

log = logging.getLogger(__name__)


class DisplayError(Exception):
    """The display could not be opened (library missing, nothing at the I2C address)."""


class ConsoleDisplay:
    """Laptop stand-in for the OLED: prints the same lines in a box."""

    def __init__(self, width_chars):
        self.width = width_chars
        self.last = None

    def show(self, lines):
        if lines == self.last:            # do not print the same screen twice
            return
        self.last = list(lines)
        bar = "+" + "-" * (self.width + 2) + "+"
        print(bar)
        for ln in lines:
            print(f"| {ln[:self.width]:<{self.width}} |")
        print(bar, flush=True)


class OledDisplay:
    """SSD1306 128x64 over I2C, drawn with luma.oled (installed on the Pi only)."""

    LINE_PX = 12                          # default font is about 8 px high + spacing

    def __init__(self, oled_cfg, i2c_bus):
        try:
            from luma.core.interface.serial import i2c
            from luma.core.render import canvas
            from luma.oled.device import ssd1306
            self._canvas = canvas
            self.device = ssd1306(i2c(port=i2c_bus, address=oled_cfg["address"]),
                                  width=oled_cfg["width"], height=oled_cfg["height"],
                                  rotate=oled_cfg["rotate"])
        except Exception as e:   # ImportError, OSError, luma DeviceNotFoundError/PermissionError
            raise DisplayError(f"OLED not available: {type(e).__name__}: {e}") from e
        self._failed = False

    def show(self, lines):
        try:
            with self._canvas(self.device) as draw:  # draws, then sends the frame on exit
                for i, ln in enumerate(lines):
                    draw.text((0, i * self.LINE_PX), ln, fill="white")
            self._failed = False
        except OSError as e:          # I2C glitch: keep running, log once
            if not self._failed:
                log.warning("OLED write failed: %s", e)
            self._failed = True


def make_display(cfg):
    """Build the configured display. If the OLED cannot be opened, warn and
    fall back to the console, so a loose display never stops event detection."""
    n = cfg["notification"]
    if n["backend"] == "oled":
        try:
            return OledDisplay(n["oled"], cfg["i2c"]["bus"])
        except DisplayError as e:
            log.warning("%s; falling back to console notifications", e)
            return ConsoleDisplay(n["max_label_chars"])
    if n["backend"] == "console":
        return ConsoleDisplay(n["max_label_chars"])
    raise ValueError(f"notification.backend must be 'oled' or 'console', not {n['backend']!r}")


class Notifier:
    """Shows an event for display_s seconds, then the idle screen again.
    A new event replaces the current one at once: the latest is what matters."""

    def __init__(self, notif_cfg, display, now=time.monotonic):
        self.display = display
        self.display_s = notif_cfg["display_s"]
        self.time_format = notif_cfg["time_format"]
        self.idle_text = notif_cfg["idle_text"]
        self.max_chars = notif_cfg["max_label_chars"]
        self.now = now                     # injectable for tests
        self.until = None                  # when the current notification expires
        self.display.show([self.idle_text])

    def notify(self, message):
        """message: dict from messages.event_message()."""
        wall = datetime.fromisoformat(message["ts"]).astimezone()   # local time for people
        self.display.show([
            "EVENT " + message["event"],
            message["label"][:self.max_chars],
            wall.strftime(self.time_format),
        ])
        self.until = self.now() + self.display_s

    def tick(self):
        """Call regularly from the main loop: returns to idle when time is up."""
        if self.until is not None and self.now() >= self.until:
            self.until = None
            self.display.show([self.idle_text])
