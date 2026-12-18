"""AmbientSense on the Pi (or the laptop in sim mode): wires modules 7.1-7.5.

  Input (7.1) --samples--> queue --> Detection (7.2) --events--> Logging (7.3)
                                                               -> Communication (7.4)
                                                               -> Notification (7.5)
  Every health.interval_s: health status -> Communication.

The queue decouples the sensor threads from the processing: a slow MQTT
publish can never make the accelerometer miss samples.

Usage (from the repo root):
  python -m ambientsense.main                                  # config as is
  python -m ambientsense.main --scenario scenarios/demo_all.yaml
"""
import argparse
import logging
import queue
import threading
import time

from .communication.mqtt_publisher import MqttPublisher
from .communication.outbox import Outbox
from .communication.system_health import system_status
from .config import load_config
from .detection.engine import DetectionEngine
from .eventlog import EventLogger
from .input.factory import build_clock, build_drivers, health_timeouts
from .input.manager import InputManager
from .messages import event_message, health_message
from .notification import Notifier, make_display

log = logging.getLogger("ambientsense")


class App:
    def __init__(self, cfg, scenario_path=None, client_factory=None):
        self.cfg = cfg
        self.station = cfg["system"]["station_id"]
        self.clock = build_clock(cfg)
        self.drivers, self.scenario = build_drivers(cfg, self.clock, scenario_path)
        self.samples = queue.Queue(maxsize=cfg["system"]["sample_queue_size"])
        self.input = InputManager(self.drivers, self.clock, self.samples.put, health_timeouts(cfg))
        self.engine = DetectionEngine(cfg)
        self.logger = EventLogger(cfg["logging"])
        comm = cfg["communication"]
        self.outbox = Outbox(comm["outbox"]["path"], comm["outbox"]["max_items"])
        kwargs = {"client_factory": client_factory} if client_factory else {}
        self.publisher = MqttPublisher(comm, self.station, self.outbox, **kwargs)
        self.notifier = Notifier(cfg["notification"], make_display(cfg))
        self.labels = cfg["notification"]["labels"]
        self.health_interval = comm["health"]["interval_s"]
        self.cpu_temp_path = comm["health"]["cpu_temp_path"]
        self.started_t = self.clock.now()
        self.events = []                     # kept for tests and the final summary

    # -- one recognized event goes to 7.3, 7.4 and 7.5 ---------------------------
    def handle(self, ev):
        msg = event_message(ev, self.clock, self.station, self.labels)
        self.logger.log(msg)                 # 7.3 first: the local record is the safest copy
        self.publisher.publish_event(msg)    # 7.4: outbox, then MQTT if connected
        self.notifier.notify(msg)            # 7.5
        self.events.append(msg)
        log.info("EVENT %s (%s) score=%s at %s", msg["event"], msg["label"], msg["score"], msg["ts"])

    def health(self):
        return health_message(
            self.clock, self.station, self.started_t, self.input.health(),
            system_status(self.cpu_temp_path),
            {"mqtt": "connected" if self.publisher.connected else "disconnected",
             "outbox_pending": self.outbox.count()})

    # -- main loop -------------------------------------------------------------------
    def run(self, duration_s=None):
        sim = self.cfg["simulation"]
        if self.scenario is not None and duration_s is None:
            duration_s = self.scenario.duration_s
        if self.cfg["system"]["mode"] == "sim" and sim["clock"] == "virtual":
            target, args = self.input.run_virtual, (duration_s, sim["speed"])
        else:
            target, args = self.input.run_threaded, (duration_s,)
        reader = threading.Thread(target=target, args=args, name="input", daemon=True)

        self.publisher.start()
        reader.start()
        next_health = time.monotonic()
        try:
            while reader.is_alive() or not self.samples.empty():
                try:
                    sample = self.samples.get(timeout=0.1)
                except queue.Empty:
                    sample = None
                if sample is not None:
                    for ev in self.engine.process(sample):
                        self.handle(ev)
                self.notifier.tick()
                if time.monotonic() >= next_health:
                    self.publisher.publish_health(self.health())
                    next_health = time.monotonic() + self.health_interval
        except KeyboardInterrupt:
            log.info("Stopping (Ctrl+C)")
            self.input.stop()
        finally:
            self.publisher.publish_health(self.health())
            self.publisher.stop()
            self.logger.close()
            pending = self.outbox.count()
            self.outbox.close()
            log.info("Done: %d events, %d still waiting in the outbox", len(self.events), pending)
        return self.events


def main():
    ap = argparse.ArgumentParser(description="AmbientSense edge node")
    ap.add_argument("--config", default="config/config.yaml")
    ap.add_argument("--scenario", help="sim mode: scenario file (overrides config)")
    ap.add_argument("--duration", type=float, help="seconds to run (default: scenario length / forever)")
    args = ap.parse_args()
    cfg = load_config(args.config)
    logging.basicConfig(level=cfg["system"]["log_level"],
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    App(cfg, args.scenario).run(args.duration)


if __name__ == "__main__":
    main()
