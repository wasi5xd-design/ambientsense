"""7.6 PC dashboard: python -m pytest tests/test_dashboard.py -v"""
import json
import threading
import time
import urllib.request

from ambientsense.detection.events import DetectedEvent
from ambientsense.input.clock import VirtualClock
from ambientsense.messages import event_message, status_message
from pc_ui.state import DashboardState
from pc_ui.dashboard import make_server

T_EVENTS = "ambientsense/ambientsense-01/events"


class FakeTime:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def event_payload():
    ev = DetectedEvent("B1", 3.0, 2.0, ("mic", "accel"), {"accel_peak_g": 0.2})
    m = event_message(ev, VirtualClock(start_wall=0.0), "ambientsense-01", {"B1": "Knock on table"})
    return json.dumps(m).encode()


def health_payload():
    return json.dumps({"type": "health", "station_id": "ambientsense-01", "sensors": {},
                       "system": {}, "comms": {}}).encode()


def test_dashboard_receives_a_simulated_event():
    s = DashboardState(history_size=10, health_stale_s=15)
    assert s.apply(T_EVENTS, event_payload()) == "event"
    snap = s.snapshot()
    assert len(snap["events"]) == 1
    assert snap["events"][0]["label"] == "Knock on table"


def test_duplicate_delivery_shown_once():
    s = DashboardState(10, 15)
    p = event_payload()
    s.apply(T_EVENTS, p)
    assert s.apply(T_EVENTS, p) == "duplicate"
    assert len(s.snapshot()["events"]) == 1


def test_online_offline_indicator():
    now = FakeTime()
    s = DashboardState(10, health_stale_s=15, now=now)
    assert s.snapshot()["online"] is False                      # nothing yet
    s.apply("x/status", json.dumps(status_message("ambientsense-01", True, 0)).encode())
    s.apply("x/health", health_payload())
    assert s.snapshot()["online"] is True
    now.t += 20                                                  # health reports stopped
    snap = s.snapshot()
    assert snap["online"] is False and "no health report" in snap["reason"]
    s.apply("x/health", health_payload())
    s.apply("x/status", json.dumps(status_message("ambientsense-01", False, 0)).encode())
    assert s.snapshot()["online"] is False                       # last will received


def test_garbage_is_counted_not_crashing():
    s = DashboardState(10, 15)
    assert s.apply(T_EVENTS, b"not json") is None
    assert s.snapshot()["bad_messages"] == 1


def test_http_api_serves_the_state(cfg):
    cfg["ui"]["http_port"] = 0                                   # any free port
    state = DashboardState(10, 15)
    state.apply(T_EVENTS, event_payload())
    server = make_server(cfg, state)
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()
    try:
        port = server.server_address[1]
        data = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=5))
        assert data["events"][0]["event"] == "B1"
        page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
        assert "AmbientSense" in page
    finally:
        server.shutdown()
        server.server_close()


def test_end_to_end_pi_to_dashboard_through_real_broker(cfg, broker):
    """App (sim) -> Mosquitto -> dashboard state. Skipped without mosquitto."""
    from ambientsense.main import App
    from pc_ui.dashboard import start_mqtt
    port, start_broker = broker
    proc = start_broker()
    cfg["communication"]["mqtt"].update(host="127.0.0.1", port=port)
    cfg["ui"].update(broker_host="127.0.0.1", broker_port=port)
    state = DashboardState(cfg["ui"]["history_size"], cfg["ui"]["health_stale_s"])
    client = start_mqtt(cfg, state)
    try:
        # Wait for the broker's SUBACK, not a fixed sleep: events published
        # before the subscription exists would be missed (they are not retained).
        assert client.subscribed.wait(10), "dashboard never subscribed"
        App(cfg, "scenarios/b1_knock.yaml").run()

        # The broker delivers in order: online, events, health, offline. Wait for
        # the LAST message (offline status) instead of stopping at the events,
        # otherwise a slow machine can still show the earlier "online" status.
        def finished(snap):
            return (len(snap["events"]) == 2 and snap["health"] is not None
                    and snap["status"] is not None and snap["status"]["online"] is False)

        deadline = time.time() + 10
        while time.time() < deadline and not finished(state.snapshot()):
            time.sleep(0.05)
        snap = state.snapshot()
        assert [e["event"] for e in snap["events"]] == ["B1", "B1"]
        assert snap["health"] is not None
        assert snap["status"]["online"] is False                 # clean shutdown said offline
    finally:
        client.loop_stop()
        client.disconnect()
        proc.terminate()
