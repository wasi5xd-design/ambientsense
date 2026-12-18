"""A stand-in for paho's Client, so communication tests need no broker.
It records what would be sent and lets the test trigger connect, ack and drop."""
from types import SimpleNamespace


class FakeReason:
    def __init__(self, failure=False, text="Success"):
        self.is_failure = failure
        self.text = text

    def __str__(self):
        return self.text


class FakeClient:
    def __init__(self, client_id, auto_connect=False, auto_ack=False):
        self.client_id = client_id
        self.auto_connect, self.auto_ack = auto_connect, auto_ack
        self.on_connect = self.on_disconnect = self.on_publish = None
        self.will = None
        self.delays = None
        self.is_up = False
        self.sent = []                 # (topic, payload, qos, retain, mid)
        self._mid = 0

    # --- the subset of the paho API that MqttPublisher uses ---
    def will_set(self, topic, payload, qos=0, retain=False):
        self.will = (topic, payload, qos, retain)

    def reconnect_delay_set(self, min_delay, max_delay):
        self.delays = (min_delay, max_delay)

    def connect_async(self, host, port, keepalive=60):
        self.target = (host, port, keepalive)

    def loop_start(self):
        if self.auto_connect:
            self.connect()

    def loop_stop(self):
        pass

    def disconnect(self):
        if self.is_up:
            self.drop("Normal disconnection")

    def publish(self, topic, payload, qos=0, retain=False):
        if not self.is_up:
            return SimpleNamespace(rc=4, mid=0, wait_for_publish=lambda timeout=None: None)
        self._mid += 1
        self.sent.append((topic, payload, qos, retain, self._mid))
        info = SimpleNamespace(rc=0, mid=self._mid, wait_for_publish=lambda timeout=None: None)
        if self.auto_ack and qos > 0:
            self.ack(self._mid)        # ack before publish() returns: the hardest timing case
        return info

    # --- test controls ---
    def connect(self):
        self.is_up = True
        self.on_connect(self, None, None, FakeReason(), None)

    def ack(self, mid):
        self.on_publish(self, None, mid, FakeReason(), None)

    def drop(self, why="Unexpected disconnect"):
        self.is_up = False
        self.on_disconnect(self, None, None, FakeReason(True, why), None)
