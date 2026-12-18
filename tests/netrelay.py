"""A tiny TCP relay used to simulate a network outage between the Pi and the broker.

  publisher --> relay (port R) --> Mosquitto (port B) <-- test subscriber

While the relay is not listening, the publisher gets "connection refused",
exactly like a Wi-Fi drop: the broker itself keeps running, so the test
subscriber can be connected and subscribed BEFORE the network "comes back".
"""
import socket
import threading


class TcpRelay:
    def __init__(self, target_port, host="127.0.0.1"):
        self.host, self.target_port = host, target_port
        with socket.socket() as s:              # reserve a free port number
            s.bind((host, 0))
            self.port = s.getsockname()[1]
        self._listener = None
        self._socks = []
        self._lock = threading.Lock()

    def up(self):
        """Network restored: start accepting and forwarding connections."""
        self._listener = socket.create_server((self.host, self.port))
        threading.Thread(target=self._accept, daemon=True).start()

    def down(self):
        """Network lost: stop listening and cut every open connection."""
        if self._listener is not None:
            self._listener.close()
            self._listener = None
        with self._lock:
            for s in self._socks:
                try:
                    s.close()
                except OSError:
                    pass
            self._socks.clear()

    def _accept(self):
        listener = self._listener
        while True:
            try:
                client, _ = listener.accept()
            except OSError:                     # listener closed by down()
                return
            server = socket.create_connection((self.host, self.target_port))
            with self._lock:
                self._socks += [client, server]
            for a, b in ((client, server), (server, client)):
                threading.Thread(target=self._pump, args=(a, b), daemon=True).start()

    @staticmethod
    def _pump(src, dst):
        try:
            while True:
                data = src.recv(65536)
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        finally:
            for s in (src, dst):
                try:
                    s.close()
                except OSError:
                    pass
