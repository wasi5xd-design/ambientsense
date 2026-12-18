"""Turn scenario events into signal values at a given time.

Two kinds of effect:
  levels      slow quantities that stay at a value (distance, lux):
              'set' jumps to a value, 'ramp' moves linearly to a value.
  transients  short signals added on top of the baseline (knock, clap).
"""
import math

import numpy as np


def level_at(t, base, events, value_key, ramp_key):
    """Value of a slow quantity at time t. Do not overlap two ramps."""
    v = base
    for e in events:
        if t < e.t:
            break
        if e.type == "set":
            v = e.params[value_key]
        elif e.type == "ramp":
            frac = min(1.0, (t - e.t) / e.params["duration_s"])
            v = v + frac * (e.params[ramp_key] - v)
    return v


def active(t, e):
    """True while a duration-based event is running."""
    return e.t <= t < e.t + e.params["duration_s"]


def accel_transient(t, e):
    """Extra acceleration (g) on one axis at time t caused by event e."""
    dt = t - e.t
    p = e.params
    if dt < 0:
        return 0.0
    if e.type == "impulse":
        # Knock: the table rings at freq_hz and the ringing dies out
        # exponentially (damped sine). Ignore after 10 time constants.
        if dt > 10 * p["decay_s"]:
            return 0.0
        return p["amp_g"] * math.exp(-dt / p["decay_s"]) * math.sin(2 * math.pi * p["freq_hz"] * dt)
    if e.type == "bump":
        # Someone leans on the table: one slow half-sine, no ringing.
        if dt > p["duration_s"]:
            return 0.0
        return p["amp_g"] * math.sin(math.pi * dt / p["duration_s"])
    if e.type == "vibration":
        if dt > p["duration_s"]:
            return 0.0
        return p["amp_g"] * math.sin(2 * math.pi * p["freq_hz"] * dt)
    return 0.0


def mic_block(times, events, noise_rms, rng):
    """Audio samples at the given times (numpy array, seconds)."""
    x = rng.normal(0.0, noise_rms, times.size)
    for e in events:
        dt = times - e.t
        p = e.params
        if e.type == "impulse":
            # Knock or clap: a burst of broadband noise with a fast exponential decay.
            m = (dt >= 0) & (dt < 10 * p["decay_s"])
            if m.any():
                x[m] += p["amp"] * np.exp(-dt[m] / p["decay_s"]) * rng.standard_normal(m.sum())
        elif e.type == "noise":
            m = (dt >= 0) & (dt < p["duration_s"])
            x[m] += rng.normal(0.0, p["amp"], m.sum())
        elif e.type == "tone":
            m = (dt >= 0) & (dt < p["duration_s"])
            x[m] += p["amp"] * np.sin(2 * np.pi * p["freq_hz"] * dt[m])
    return np.clip(x, -1.0, 1.0).astype(np.float32)   # same range as sounddevice float32
