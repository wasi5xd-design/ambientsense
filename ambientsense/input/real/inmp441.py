"""INMP441 I2S microphone through ALSA and sounddevice.

The googlevoicehat-soundcard overlay (in /boot/firmware/config.txt) turns the
Pi's I2S pins into a normal ALSA sound card, so the microphone is opened like
any USB microphone. sounddevice (PortAudio) calls our callback from its own
thread every block_frames samples. The callback only copies the block into a
queue with a timestamp; read() hands queued blocks to the InputManager.

Timestamp: when a block arrives, its LAST frame was just recorded, so its
first frame is block_frames / rate earlier. timestamp_offset_s corrects the
remaining constant delay of the sound card buffer, measured during B1 tuning.
"""
import collections

from ..base import SensorError
from ..sample import Sample
from .base import RealDriver


def find_input_device(devices, match):
    """Index of the first input device whose name contains match."""
    for i, d in enumerate(devices):
        if match.lower() in d["name"].lower() and d["max_input_channels"] > 0:
            return i
    names = [d["name"] for d in devices if d["max_input_channels"] > 0]
    raise SensorError(f"no input device matching {match!r}; inputs found: {names}")


class MicDriver(RealDriver):
    def __init__(self, cfg, clock, retry_s, sd_module=None):
        self.rate = cfg["sample_rate_hz"]
        self.frames = cfg["block_frames"]
        super().__init__("mic", self.frames / self.rate, clock, retry_s)
        self.match = cfg["device_match"]
        self.channels = cfg["channels"]
        self.channel_index = cfg["channel_index"]
        if not 0 <= self.channel_index < self.channels:
            raise ValueError("sensors.mic.channel_index must be < channels")
        self.offset_s = cfg["timestamp_offset_s"]
        self._sd = sd_module
        self.stream = None
        self.blocks = collections.deque()      # append/popleft are thread-safe
        self.overflows = 0

    def _open_hw(self):
        sd = self._sd
        if sd is None:
            import sounddevice as sd           # OSError if PortAudio is missing
        index = find_input_device(sd.query_devices(), self.match)
        self.stream = sd.InputStream(device=index, samplerate=self.rate, channels=self.channels,
                                     dtype="float32", blocksize=self.frames,
                                     callback=self._callback)
        self.stream.start()

    def _callback(self, indata, frames, time_info, status):
        """PortAudio thread: keep it short. Copy, stamp, queue."""
        t_first = self.clock.now() - frames / self.rate + self.offset_s
        if status and status.input_overflow:
            self.overflows += 1                # we were too slow: a block was lost
        self.blocks.append((t_first, indata[:, self.channel_index].copy()))

    def _read_hw(self):
        if not self.stream.active:
            raise SensorError("audio stream stopped")
        out = []
        while self.blocks:
            t, pcm = self.blocks.popleft()
            out.append(Sample("mic", t, {"pcm": pcm, "rate_hz": self.rate}))
        return out                             # may be empty between blocks

    def _close_hw(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None
        self.blocks.clear()
