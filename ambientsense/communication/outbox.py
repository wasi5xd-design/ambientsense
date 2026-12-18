"""Persistent outbox: messages wait here until the broker confirms them.

"Store and forward": every event is first written to a small SQLite database
on the SD card, then sent. It is deleted only when the broker acknowledges it
(MQTT QoS 1 PUBACK). If the network or the Pi goes down in between, the event
is still in the file and is sent after reconnecting or rebooting.
SQLite is part of Python's standard library and survives power loss without
corrupting earlier rows.
"""
import sqlite3
import threading
import time
from pathlib import Path


class Outbox:
    def __init__(self, path, max_items):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.max_items = max_items
        # The MQTT network thread also uses the outbox, so: one connection,
        # shared between threads, protected by a lock.
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute("CREATE TABLE IF NOT EXISTS outbox ("
                             "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                             "topic TEXT NOT NULL, payload TEXT NOT NULL, created REAL NOT NULL)")
            self._db.commit()

    def add(self, topic, payload):
        """Store a message; returns its row id. Oldest rows are dropped
        beyond max_items so a week-long outage cannot fill the SD card."""
        with self._lock:
            cur = self._db.execute("INSERT INTO outbox (topic, payload, created) VALUES (?, ?, ?)",
                                   (topic, payload, time.time()))
            self._db.execute("DELETE FROM outbox WHERE id NOT IN "
                             "(SELECT id FROM outbox ORDER BY id DESC LIMIT ?)", (self.max_items,))
            self._db.commit()
            return cur.lastrowid

    def pending(self, limit=100):
        """Oldest first, so events arrive at the PC in the order they happened."""
        with self._lock:
            return self._db.execute("SELECT id, topic, payload FROM outbox ORDER BY id LIMIT ?",
                                    (limit,)).fetchall()

    def remove(self, row_id):
        with self._lock:
            self._db.execute("DELETE FROM outbox WHERE id = ?", (row_id,))
            self._db.commit()

    def count(self):
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def close(self):
        with self._lock:
            self._db.close()
