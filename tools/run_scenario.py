"""Run one scenario through the simulated Input module and print what each
sensor produced. Optionally save the samples to JSON Lines for plotting.

Usage (from the repo root):
    python tools/run_scenario.py scenarios/b1_knock.yaml
    python tools/run_scenario.py scenarios/a1_approach.yaml --save data/a1.jsonl
"""
import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # import ambientsense from the repo

from ambientsense.config import load_config                        # noqa: E402
from ambientsense.detection.engine import DETECTORS, DetectionEngine  # noqa: E402
from ambientsense.input.factory import build_clock, build_drivers, health_timeouts  # noqa: E402
from ambientsense.input.manager import InputManager                # noqa: E402


def to_json(s):
    """Sample -> JSON line. Audio blocks are summarised by their RMS."""
    data = dict(s.data)
    if "pcm" in data:
        data = {"rms": float(np.sqrt(np.mean(data["pcm"] ** 2))), "rate_hz": data["rate_hz"]}
    return json.dumps({"sensor": s.sensor, "t": round(s.t, 6), **data})


def check(expected, detected):
    """Every expected event found in its time range, and nothing extra.
    Only events whose detector exists are checked."""
    ok = True
    left = list(detected)
    for exp in expected:
        name = exp["event"]
        if name not in DETECTORS:
            print(f"  {name}: detector not written yet, skipped")
            continue
        hit = next((e for e in left if e.event == name
                    and exp["after_s"] <= e.t <= exp["before_s"]), None)
        if hit:
            left.remove(hit)
            print(f"  {name} expected in {exp['after_s']}-{exp['before_s']} s: found at {hit.t:.3f} s")
        else:
            ok = False
            print(f"  {name} expected in {exp['after_s']}-{exp['before_s']} s: MISSING")
    for e in left:
        ok = False
        print(f"  {e.event} at {e.t:.3f} s: NOT EXPECTED (false positive)")
    if not expected and not detected:
        print("  nothing expected, nothing detected")
    return ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scenario")
    ap.add_argument("--config", default="config/config.yaml")
    ap.add_argument("--save", help="write all samples to this .jsonl file")
    args = ap.parse_args()

    cfg = load_config(args.config)
    cfg["system"]["mode"] = "sim"            # this tool is for simulation only
    cfg["simulation"]["clock"] = "virtual"
    clock = build_clock(cfg)
    drivers, scenario = build_drivers(cfg, clock, args.scenario)

    engine = DetectionEngine(cfg)
    detected = []
    samples = []
    last_status = {}
    next_check = [0.0]
    mgr = None

    def sink(s):
        samples.append(s)
        for e in engine.process(s):
            detected.append(e)
            print(f"  t={e.t:6.3f}s  DETECTED {e.event} score={e.score} {e.features}")
        if s.t >= next_check[0]:               # check health every 0.5 s of sim time
            next_check[0] = s.t + 0.5
            status = {k: v["status"] for k, v in mgr.health().items()}
            for name, st in status.items():
                if st != last_status.get(name, "starting"):
                    print(f"  t={s.t:6.2f}s  health: {name} -> {st}")
            last_status.update(status)

    mgr = InputManager(drivers, clock, sink, health_timeouts(cfg))
    print(f"Scenario: {scenario.name} ({scenario.duration_s:.0f} s, seed {scenario.seed})")
    print(f"  {scenario.description}")
    mgr.run_virtual(scenario.duration_s, 0)        # as fast as possible

    print("\nPer-sensor summary:")
    by = {}
    for s in samples:
        by.setdefault(s.sensor, []).append(s)
    for name, ss in by.items():
        rate = len(ss) / scenario.duration_s
        if name == "pir":
            edges = [f"{b.t:.1f}s {'ON' if b.data['motion'] else 'off'}"
                     for a, b in zip(ss, ss[1:]) if a.data["motion"] != b.data["motion"]]
            info = "edges: " + (", ".join(edges) or "none")
        elif name == "ultrasonic":
            d = [x.data["distance_m"] for x in ss]
            valid = [v for v in d if v is not None]
            info = (f"distance {min(valid):.2f}-{max(valid):.2f} m, "
                    f"{len(d) - len(valid)} invalid (None)")
        elif name == "accel":
            dyn = np.array([abs(x.data["az_g"] - 1.0) for x in ss])
            i = int(dyn.argmax())
            info = f"max |az - 1 g| = {dyn[i]:.3f} g at {ss[i].t:.3f}s"
        elif name == "light":
            lux = [x.data["lux"] for x in ss]
            info = f"lux {min(lux):.1f}-{max(lux):.1f}"
        else:   # mic
            rms = np.array([np.sqrt(np.mean(x.data["pcm"] ** 2)) for x in ss])
            loud = [f"{ss[i].t:.2f}s" for i in np.flatnonzero(rms > 5 * np.median(rms))]
            info = f"median RMS {np.median(rms):.4f}, loud blocks at: {', '.join(loud) or 'none'}"
        print(f"  {name:<10} {len(ss):6d} samples ({rate:7.1f}/s)  {info}")

    print("\nHealth at end:")
    for name, h in mgr.health().items():
        print(f"  {name:<10} {h['status']:<12} errors={h['errors']}")
    print("\nRejected candidates (true negatives and their reason):")
    for r in engine.rejections:
        print(f"  t={r.t:6.3f}s  {r.event}: {r.reason}")
    if not engine.rejections:
        print("  none")

    print("\nCheck against the scenario's expected detections:")
    ok = check(scenario.expected, detected)
    print(f"RESULT: {'PASS' if ok else 'FAIL'} (detectors written so far: {', '.join(DETECTORS)})")

    if args.save:
        Path(args.save).parent.mkdir(parents=True, exist_ok=True)
        with open(args.save, "w", encoding="utf-8") as f:
            for s in samples:
                f.write(to_json(s) + "\n")
        print(f"Saved {len(samples)} samples to {args.save}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
