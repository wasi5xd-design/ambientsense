"""What the dashboard knows, updated only from MQTT messages.

Display only (brief 7.6): no signal processing here. The PC stores the last
health report, the online/offline flag and the list of events, and hands them
to the browser as they are. The only logic is bookkeeping: drop duplicate
events (MQTT QoS 1 may deliver twice) and notice when health reports stop.
"""
import json
import threading
import time
from collections import deque


class DashboardState:
    def __init__(self, history_size, health_stale_s, now=time.monotonic):
        self.events = deque(maxlen=history_size)
        self.seen_ids = deque(maxlen=history_size * 5)   # bounded memory of ids
        self.health = None
        self.health_rx = None              # PC time when the last health arrived
        self.status = None                 # last retained online/offline message
        self.bad_messages = 0
        self.stale_s = health_stale_s
        self.now = now
        self._lock = threading.Lock()      # MQTT thread writes, HTTP threads read

    def apply(self, topic, payload):
        """Called by the MQTT client for every message. Returns the message type."""
        try:
            msg = json.loads(payload)
            kind = msg["type"]
        except (ValueError, KeyError, TypeError):
            with self._lock:
                self.bad_messages += 1
            return None
        with self._lock:
            if kind == "event":
                if msg.get("id") in self.seen_ids:
                    return "duplicate"
                self.seen_ids.append(msg.get("id"))
                self.events.appendleft(msg)          # newest first
            elif kind == "health":
                self.health, self.health_rx = msg, self.now()
            elif kind == "status":
                self.status = msg
            else:
                self.bad_messages += 1
                return None
        return kind

    def snapshot(self):
        """Everything the browser shows, as one JSON-ready dict."""
        with self._lock:
            age = None if self.health_rx is None else self.now() - self.health_rx
            said_online = bool(self.status and self.status.get("online"))
            if self.status is None and age is None:
                online, reason = False, "no data from the Pi yet"
            elif not said_online:
                online, reason = False, "Pi reported offline (or last will)"
            elif age is None or age > self.stale_s:
                online, reason = False, f"no health report for more than {self.stale_s:.0f} s"
            else:
                online, reason = True, "online"
            return {"online": online, "reason": reason,
                    "health_age_s": None if age is None else round(age, 1),
                    "health": self.health, "status": self.status,
                    "events": list(self.events), "bad_messages": self.bad_messages}
