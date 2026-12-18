"""Shared pytest fixtures."""
import shutil
import socket
import subprocess
import time

import pytest

from ambientsense.config import load_config


@pytest.fixture
def cfg(tmp_path):
    """The real config.yaml, in sim mode, with every output file in a temp folder."""
    c = load_config("config/config.yaml")
    c["system"]["mode"] = "sim"
    c["simulation"]["clock"] = "virtual"
    c["simulation"]["speed"] = 0
    c["logging"]["path"] = str(tmp_path / "events.jsonl")
    c["communication"]["outbox"]["path"] = str(tmp_path / "outbox.sqlite")
    c["notification"]["backend"] = "console"
    return c


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def broker():
    """Start a private Mosquitto on a free port, if Mosquitto is installed and on PATH.
    Yields a function that (re)starts it, so tests can simulate an outage."""
    exe = shutil.which("mosquitto")
    if exe is None:
        pytest.skip("mosquitto not on PATH: broker integration test skipped")
    port = _free_port()
    procs = []

    def start():
        p = subprocess.Popen([exe, "-p", str(port)], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        procs.append(p)
        for _ in range(50):                     # wait until it accepts connections
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.1).close()
                return p
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("mosquitto did not start")

    yield port, start
    for p in procs:
        p.terminate()
        p.wait(timeout=5)
