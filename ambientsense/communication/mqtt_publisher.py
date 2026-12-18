"""MQTT publisher (R5): events reliably, health regularly, online/offline status.

* Events: stored in the Outbox first, then published with QoS 1. A row leaves
  the outbox only when the broker's acknowledgement arrives (on_publish).
  Not connected? The event simply waits; on reconnect flush() sends the backlog.
* Health: QoS 0 and NOT queued. A 10-minute-old health report is useless, the
  next one is only health.interval_s away.
* Status: on connect we publish {"online": true} retained. We also give the
  broker a "last will" {"online": false} retained: if the Pi vanishes (power
  cut, Wi-Fi gone), the broker publishes it for us after keepalive runs out.
* Reconnect: paho-mqtt's background thread retries by itself, waiting
  retry_min_s at first and doubling up to retry_max_s (exponential backoff).
"""
import json
import logging
import threading
import time

from ..messages import status_message

log = logging.getLogger(__name__)


def make_paho_client(client_id):
    """Real paho-mqtt 2.x client. Tests pass a fake factory instead."""
    import paho.mqtt.client as mqtt      # imported here so tests run without it
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)


class MqttPublisher:
    def __init__(self, comm_cfg, station_id, outbox, client_factory=make_paho_client):
        m = comm_cfg["mqtt"]
        self.host, self.port, self.keepalive = m["host"], m["port"], m["keepalive_s"]
        self.qos = m["qos"]
        self.topics = {k: v.format(station_id=station_id) for k, v in m["topics"].items()}
        self.station_id = station_id
        self.outbox = outbox
        self.connected = False
        self._stopping = False
        self._inflight = {}                # MQTT message id -> outbox row id
        self._acked_early = set()          # acks that arrived before we stored the mid
        # Two locks, and we never call into paho while holding _ack_lock:
        # paho calls on_publish while holding its own internal lock, so holding
        # ours during client.publish() and waiting for it in on_publish would deadlock.
        self._ack_lock = threading.Lock()      # protects _inflight and _acked_early
        self._flush_lock = threading.Lock()    # one flush at a time (main or network thread)

        self.client = client_factory(m["client_id"])
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_publish = self._on_publish
        self.client.will_set(self.topics["status"], self._status(False), qos=1, retain=True)
        ob = comm_cfg["outbox"]
        self.client.reconnect_delay_set(min_delay=ob["retry_min_s"], max_delay=ob["retry_max_s"])

    def _status(self, online):
        return json.dumps(status_message(self.station_id, online, time.time()))

    # -- lifecycle --------------------------------------------------------------
    def start(self):
        """Non-blocking: the connection (and every retry) happens in paho's thread."""
        self.client.connect_async(self.host, self.port, keepalive=self.keepalive)
        self.client.loop_start()

    def stop(self, timeout_s=2.0):
        """Clean shutdown: say offline ourselves, so the dashboard updates at once."""
        self._stopping = True
        if self.connected:
            info = self.client.publish(self.topics["status"], self._status(False), qos=1, retain=True)
            try:
                info.wait_for_publish(timeout=timeout_s)
            except (RuntimeError, ValueError):
                pass
        self.client.disconnect()
        self.client.loop_stop()

    # -- paho callbacks (run in paho's network thread) ----------------------------
    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.warning("MQTT connect refused: %s", reason_code)
            return
        log.info("MQTT connected to %s:%s", self.host, self.port)
        self.connected = True
        client.publish(self.topics["status"], self._status(True), qos=1, retain=True)
        self.flush()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.connected = False
        with self._ack_lock:
            # Not acknowledged = not delivered for sure: they stay in the outbox
            # and are resent after reconnect (at-least-once; the PC drops duplicates by id).
            self._inflight.clear()
            self._acked_early.clear()
        if self._stopping:
            log.info("MQTT disconnected (shutdown)")
        else:
            log.warning("MQTT disconnected (%s); events will wait in the outbox", reason_code)

    def _on_publish(self, client, userdata, mid, reason_code, properties):
        with self._ack_lock:
            row = self._inflight.pop(mid, None)
            if row is None:
                self._acked_early.add(mid)   # flush() has not stored this mid yet
        if row is not None:
            self.outbox.remove(row)

    # -- sending ------------------------------------------------------------------
    def publish_event(self, message):
        """message: dict from messages.event_message(). Store first, then try to send."""
        self.outbox.add(self.topics["events"], json.dumps(message))
        self.flush()

    def flush(self):
        """Send every stored message not already on its way."""
        with self._flush_lock:
            if not self.connected:
                return
            with self._ack_lock:
                busy = set(self._inflight.values())
            for row_id, topic, payload in self.outbox.pending():
                if row_id in busy:
                    continue
                info = self.client.publish(topic, payload, qos=self.qos)   # no _ack_lock held
                if info.rc != 0:           # e.g. connection just dropped
                    break
                if self.qos == 0:          # QoS 0 has no acknowledgement
                    self.outbox.remove(row_id)
                    continue
                with self._ack_lock:
                    acked = info.mid in self._acked_early
                    if acked:
                        self._acked_early.discard(info.mid)
                    else:
                        self._inflight[info.mid] = row_id
                if acked:
                    self.outbox.remove(row_id)

    def publish_health(self, message):
        """Best effort; returns True if handed to the network."""
        if not self.connected:
            return False
        info = self.client.publish(self.topics["health"], json.dumps(message), qos=0)
        return info.rc == 0
