"""PC dashboard (module 7.6): MQTT subscriber + a tiny local web page.

  Pi --MQTT--> Mosquitto (PC) --> this program --HTTP--> browser

Only Python's standard library plus paho-mqtt: http.server serves the page and
/api/state; the page asks for the state every ui.refresh_ms and draws it.

Usage (from the repo root):  python -m pc_ui.dashboard
Then open http://127.0.0.1:8080
"""
import argparse
import json
import logging
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ambientsense.config import load_config
from pc_ui.state import DashboardState

STATIC = Path(__file__).resolve().parent / "static"
log = logging.getLogger("dashboard")


def topics(cfg):
    station = cfg["system"]["station_id"]
    return {k: v.format(station_id=station) for k, v in cfg["communication"]["mqtt"]["topics"].items()}


def start_mqtt(cfg, state, client_factory=None):
    import paho.mqtt.client as mqtt
    ui = cfg["ui"]
    client = (client_factory or (lambda cid: mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                                         client_id=cid)))(ui["client_id"])
    subs = list(topics(cfg).values())

    def on_connect(c, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("Broker refused connection: %s", reason_code)
            return
        log.info("Connected to broker, subscribing to %s", subs)
        c.subscribe([(t, 1) for t in subs])   # (re)subscribe after every reconnect

    def on_subscribe(c, userdata, mid, reason_codes, properties):
        if any(rc.is_failure for rc in reason_codes):
            log.warning("Subscription refused: %s", reason_codes)
            return
        log.info("Subscribed: receiving messages from the Pi")
        client.subscribed.set()

    def on_message(c, userdata, msg):
        state.apply(msg.topic, msg.payload)

    # Set once the broker has confirmed the subscription (SUBACK). Messages
    # published before that moment are not delivered to us (events are not retained).
    client.subscribed = threading.Event()
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.connect_async(ui["broker_host"], ui["broker_port"], keepalive=30)
    client.loop_start()
    return client


class Handler(SimpleHTTPRequestHandler):
    """Serves static/ and one JSON endpoint. No processing: just the state."""

    def __init__(self, *args, state=None, refresh_ms=1000, **kwargs):
        self.state, self.refresh_ms = state, refresh_ms
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def do_GET(self):
        if self.path == "/api/state":
            body = json.dumps({**self.state.snapshot(), "refresh_ms": self.refresh_ms}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            super().do_GET()

    def log_message(self, fmt, *args):   # keep the console quiet (1 request per second)
        pass


def make_server(cfg, state):
    ui = cfg["ui"]
    handler = partial(Handler, state=state, refresh_ms=ui["refresh_ms"])
    return ThreadingHTTPServer((ui["http_host"], ui["http_port"]), handler)


def main():
    ap = argparse.ArgumentParser(description="AmbientSense PC dashboard")
    ap.add_argument("--config", default="config/config.yaml")
    args = ap.parse_args()
    cfg = load_config(args.config)
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ui = cfg["ui"]
    state = DashboardState(ui["history_size"], ui["health_stale_s"])
    client = start_mqtt(cfg, state)
    server = make_server(cfg, state)
    print(f"Dashboard: http://{ui['http_host']}:{ui['http_port']}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        client.loop_stop()
        client.disconnect()


if __name__ == "__main__":
    main()
