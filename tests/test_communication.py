"""7.4 Communication: python -m pytest tests/test_communication.py -v"""
import json
import queue
import threading
import time

from ambientsense.communication.mqtt_publisher import MqttPublisher
from ambientsense.communication.outbox import Outbox
from ambientsense.communication.system_health import system_status
from ambientsense.detection.events import DetectedEvent
from ambientsense.input.clock import VirtualClock
from ambientsense.messages import event_message, health_message
from tests.fakes import FakeClient
from tests.netrelay import TcpRelay

STATION = "ambientsense-01"


def ev_msg(t=3.0):
    ev = DetectedEvent("B1", t, 2.0, ("mic", "accel"), {"accel_peak_g": 0.2})
    return event_message(ev, VirtualClock(start_wall=0.0), STATION, {"B1": "Knock on table"})


def make_pub(cfg, **fake_kwargs):
    ob = cfg["communication"]["outbox"]
    outbox = Outbox(ob["path"], ob["max_items"])
    fake = {}

    def factory(cid):
        fake["c"] = FakeClient(cid, **fake_kwargs)
        return fake["c"]

    pub = MqttPublisher(cfg["communication"], STATION, outbox, client_factory=factory)
    return pub, fake["c"], outbox


# -- outbox -----------------------------------------------------------------------
def test_outbox_survives_a_restart(cfg):
    path = cfg["communication"]["outbox"]["path"]
    ob = Outbox(path, 100)
    ob.add("t", "one")
    ob.add("t", "two")
    ob.close()                                         # "reboot"
    ob = Outbox(path, 100)
    assert [p for _, _, p in ob.pending()] == ["one", "two"]   # oldest first


def test_outbox_drops_oldest_beyond_max_items(cfg):
    ob = Outbox(cfg["communication"]["outbox"]["path"], 3)
    for i in range(5):
        ob.add("t", str(i))
    assert [p for _, _, p in ob.pending()] == ["2", "3", "4"]


# -- publisher with a fake client ------------------------------------------------------
def test_last_will_and_backoff_come_from_config(cfg):
    pub, client, _ = make_pub(cfg)
    topic, payload, qos, retain = client.will
    assert topic == f"ambientsense/{STATION}/status" and retain is True
    assert json.loads(payload)["online"] is False
    ob = cfg["communication"]["outbox"]
    assert client.delays == (ob["retry_min_s"], ob["retry_max_s"])


def test_event_queued_while_offline_then_sent_on_connect(cfg):
    pub, client, outbox = make_pub(cfg)
    pub.start()                                    # broker unreachable: not connected
    pub.publish_event(ev_msg())
    assert outbox.count() == 1 and client.sent == []

    client.connect()                               # broker back
    topics = [s[0] for s in client.sent]
    assert topics == [f"ambientsense/{STATION}/status", f"ambientsense/{STATION}/events"]
    assert json.loads(client.sent[0][1])["online"] is True and client.sent[0][3] is True
    assert outbox.count() == 1                     # still kept until the broker acknowledges

    client.ack(client.sent[1][4])
    assert outbox.count() == 0


def test_unacknowledged_event_is_resent_after_reconnect(cfg):
    pub, client, outbox = make_pub(cfg)
    pub.start()
    client.connect()
    pub.publish_event(ev_msg())
    client.drop()                                  # Wi-Fi lost before the PUBACK
    assert outbox.count() == 1
    client.connect()
    event_sends = [s for s in client.sent if s[0].endswith("/events")]
    assert len(event_sends) == 2                   # sent again: at-least-once
    assert event_sends[0][1] == event_sends[1][1]  # same payload, same id -> PC deduplicates
    client.ack(event_sends[1][4])
    assert outbox.count() == 0


def test_ack_arriving_before_publish_returns_is_handled(cfg):
    pub, client, outbox = make_pub(cfg, auto_connect=True, auto_ack=True)
    pub.start()
    for i in range(5):
        pub.publish_event(ev_msg(i))
    assert outbox.count() == 0


def test_health_is_not_queued_when_offline(cfg):
    pub, client, outbox = make_pub(cfg)
    assert pub.publish_health({"type": "health"}) is False
    assert outbox.count() == 0


# -- health message format ------------------------------------------------------
def test_health_message_format(cfg):
    clock = VirtualClock(start_wall=0.0)
    clock.sleep_until(12.5)
    sensors = {"pir": {"status": "ok", "samples": 125, "errors": 0, "last_error": None},
               "mic": {"status": "unresponsive", "samples": 3, "errors": 9, "last_error": "x"}}
    msg = health_message(clock, STATION, 0.0, sensors,
                         system_status(cfg["communication"]["health"]["cpu_temp_path"]),
                         {"mqtt": "connected", "outbox_pending": 0})
    back = json.loads(json.dumps(msg))             # must be valid JSON
    assert back["type"] == "health" and back["station_id"] == STATION
    assert back["uptime_s"] == 12.5
    assert back["sensors"]["mic"]["status"] == "unresponsive"
    assert set(back["system"]) == {"cpu_percent", "memory_percent", "cpu_temp_c"}
    assert set(back["comms"]) == {"mqtt", "outbox_pending"}
    assert back["ts"].endswith("+00:00")


# -- real broker (skipped if mosquitto is not installed) ---------------------------------
def subscribe_and_wait(port, topic):
    """Connect a test subscriber and return only after the broker has confirmed
    the subscription (SUBACK). From then on the broker forwards every message."""
    import paho.mqtt.client as mqtt
    got, ready = queue.Queue(), threading.Event()
    sub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="test-sub")
    sub.on_connect = lambda c, u, f, rc, p: c.subscribe(topic, qos=1)
    sub.on_subscribe = lambda c, u, mid, codes, p: ready.set()
    sub.on_message = lambda c, u, m: got.put(json.loads(m.payload))
    sub.connect("127.0.0.1", port)
    sub.loop_start()
    assert ready.wait(10), "test subscriber never got SUBACK"
    return sub, got


def next_event(got, timeout_s):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            msg = got.get(timeout=0.2)
        except queue.Empty:
            continue
        if msg["type"] == "event":
            return msg
    return None


def test_real_broker_outage_and_resend(cfg, broker):
    """Network down -> event waits in the outbox -> network back -> event delivered.

    The broker runs the whole time; a TCP relay between publisher and broker
    plays the network. The subscriber is confirmed (SUBACK) BEFORE the network
    comes back, so the resent event cannot pass by unseen."""
    port, start_broker = broker
    proc = start_broker()
    sub, got = subscribe_and_wait(port, f"ambientsense/{STATION}/events")
    relay = TcpRelay(port)                         # created "down": nothing listening

    cfg["communication"]["mqtt"].update(host="127.0.0.1", port=relay.port)
    cfg["communication"]["outbox"]["retry_max_s"] = 1
    ob = cfg["communication"]["outbox"]
    outbox = Outbox(ob["path"], ob["max_items"])
    pub = MqttPublisher(cfg["communication"], STATION, outbox)
    try:
        pub.start()                                # network down: connection refused
        sent = ev_msg()
        pub.publish_event(sent)
        time.sleep(1.5)                            # several failed reconnect attempts
        assert not pub.connected
        assert outbox.count() == 1                 # queued during the outage
        assert next_event(got, 0.5) is None        # and really not delivered

        relay.up()                                 # network back
        received = next_event(got, 10)
        assert received is not None, "queued event was not resent after reconnect"
        assert received["id"] == sent["id"]        # the very same event, not a new one
        for _ in range(50):                        # PUBACK -> row deleted
            if outbox.count() == 0:
                break
            time.sleep(0.1)
        assert outbox.count() == 0
    finally:
        pub.stop()
        relay.down()
        sub.loop_stop()
        sub.disconnect()
        proc.terminate()
