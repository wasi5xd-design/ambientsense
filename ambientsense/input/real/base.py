"""Common behaviour of every real driver: open lazily, fail cleanly, retry.

* start() tries to open the device but never raises: one missing sensor must
  not stop the other four.
* read() on a closed device tries to open it again, at most every retry_s
  seconds, and otherwise raises SensorError. A sensor plugged in late (or a
  loose wire fixed during the demo) comes back by itself.
* Any OSError from the bus during a read (I2C NACK, device unplugged) closes
  the device and becomes a SensorError; the InputManager counts it and shows
  the sensor as unresponsive.
"""
import logging
import time
from abc import abstractmethod

from ..base import SensorDriver, SensorError

log = logging.getLogger(__name__)


class RealDriver(SensorDriver):
    def __init__(self, name, period_s, clock, retry_s):
        super().__init__(name, period_s, clock)
        self.retry_s = retry_s
        self.is_open = False
        self._last_try = -float("inf")       # real time of the last open attempt
        self._last_error = "not opened yet"

    # -- what each driver implements --------------------------------------------
    @abstractmethod
    def _open_hw(self):
        """Open the bus/pins/stream and check the device. Raise SensorError,
        ImportError or OSError on failure."""

    @abstractmethod
    def _read_hw(self):
        """Return a list of Sample from the open device."""

    def _close_hw(self):
        """Release the device. Must not raise."""

    # -- shared logic -------------------------------------------------------------
    def _try_open(self):
        self._last_try = time.monotonic()
        try:
            self._open_hw()
        except (SensorError, ImportError, OSError) as e:
            self._last_error = f"{self.name}: {e}"
            self._safe_close()
            log.warning("Cannot open %s", self._last_error)
            return False
        self.is_open = True
        log.info("%s opened", self.name)
        return True

    def _safe_close(self):
        try:
            self._close_hw()
        except Exception:                     # closing a half-open device: ignore
            pass
        self.is_open = False

    def start(self):
        self._try_open()

    def read(self):
        if not self.is_open:
            if time.monotonic() - self._last_try < self.retry_s or not self._try_open():
                raise SensorError(self._last_error)
        try:
            return self._read_hw()
        except SensorError:
            raise
        except OSError as e:
            self._last_error = f"{self.name}: {e}"
            self._safe_close()
            raise SensorError(self._last_error) from e

    def stop(self):
        self._safe_close()
