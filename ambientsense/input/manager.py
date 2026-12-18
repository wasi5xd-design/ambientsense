"""InputManager: calls every driver at its own rate and forwards Samples.

Two run modes, same drivers:
  run_virtual(): single thread, jumps a VirtualClock from one due read to the
                 next. Deterministic and fast: used for tests on the laptop.
  run_threaded(): one thread per driver on a RealClock. A slow sensor (the
                 HC-SR04 waits up to 30 ms for its echo) cannot delay the
                 500 Hz accelerometer. This is how it runs on the Pi.
"""
import heapq
import logging
import threading
import time

from .base import SensorError

log = logging.getLogger(__name__)


class SensorHealth:
    """Per-sensor counters, later sent to the PC as health status (R5)."""

    def __init__(self, timeout_s):
        self.timeout_s = timeout_s
        self.last_ok_t = None
        self.samples = 0
        self.errors = 0
        self.last_error = None

    def status(self, now):
        if self.last_ok_t is None and self.errors == 0:
            return "starting"          # not read yet
        if self.last_ok_t is None or now - self.last_ok_t > self.timeout_s:
            return "unresponsive"
        return "ok"


class InputManager:
    def __init__(self, drivers, clock, sink, health_timeouts):
        """drivers: list of SensorDriver. sink: function called with each
        Sample (a queue's put, or list.append in tests).
        health_timeouts: {sensor name: seconds} from config.yaml."""
        self.drivers = drivers
        self.clock = clock
        self.sink = sink
        self.health_info = {d.name: SensorHealth(health_timeouts[d.name])
                            for d in drivers}
        self._lock = threading.Lock()     # health counters are shared by threads
        self._stop = threading.Event()

    def _poll(self, driver):
        """Read one driver once. Never lets a SensorError escape."""
        h = self.health_info[driver.name]
        try:
            samples = driver.read()
        except SensorError as e:
            with self._lock:
                h.errors += 1
                h.last_error = str(e)
            return
        with self._lock:
            if samples:            # "ok" means data actually arrived, not just no error
                h.last_ok_t = self.clock.now()   # (a warming-up PIR or a stalled mic returns [])
            h.samples += len(samples)
        for s in samples:
            self.sink(s)

    def health(self):
        """{sensor: {"status", "samples", "errors", "last_error"}}"""
        now = self.clock.now()
        with self._lock:
            return {name: {"status": h.status(now), "samples": h.samples,
                           "errors": h.errors, "last_error": h.last_error}
                    for name, h in self.health_info.items()}

    def stop(self):
        self._stop.set()

    def run_virtual(self, duration_s, speed=0.0):
        """Run until clock time duration_s. speed 0 = no waiting at all;
        speed 1 = real time (useful to watch the OLED/dashboard)."""
        for d in self.drivers:
            d.start()
        # Priority queue of (next due time, read number, index): always serve
        # the earliest read. Due time = n * period, computed from an integer
        # count so rounding errors never pile up over a long scenario.
        due = [(d.period_s, 1, i) for i, d in enumerate(self.drivers)]
        heapq.heapify(due)
        wall_start = time.monotonic()
        try:
            while due and not self._stop.is_set():
                t, n, i = heapq.heappop(due)
                if t > duration_s:
                    break
                if speed > 0:
                    lag = t / speed - (time.monotonic() - wall_start)
                    if lag > 0:
                        time.sleep(lag)
                self.clock.sleep_until(t)
                self._poll(self.drivers[i])
                heapq.heappush(due, ((n + 1) * self.drivers[i].period_s, n + 1, i))
        finally:
            for d in self.drivers:
                d.stop()

    def run_threaded(self, duration_s=None):
        """One thread per driver. duration_s None = until stop() is called."""
        for d in self.drivers:
            d.start()
        t_end = None if duration_s is None else self.clock.now() + duration_s

        def loop(driver):
            next_t = self.clock.now()
            while not self._stop.is_set():
                if t_end is not None and next_t > t_end:
                    break
                self.clock.sleep_until(next_t)
                self._poll(driver)
                # Schedule from the planned time, not from "now", so small
                # delays do not accumulate into a lower sample rate.
                next_t += driver.period_s
                if self.clock.now() - next_t > 1.0:   # fell >1 s behind
                    log.warning("%s cannot keep up with %.0f Hz",
                                driver.name, 1 / driver.period_s)
                    next_t = self.clock.now()

        threads = [threading.Thread(target=loop, args=(d,), name=d.name,
                                    daemon=True) for d in self.drivers]
        for th in threads:
            th.start()
        try:
            for th in threads:
                th.join()
        finally:
            for d in self.drivers:
                d.stop()
