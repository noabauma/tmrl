"""
Find the maximum usable game-speed multiplier for RL training.

Three limits decide training speed; this measures the first two at each rung:

  1. ENGINE   - does the simulation really run N times faster? Read from the achieved clock
                rate the speed probe logs (GameTime advance per real second).
  2. RENDER   - the telemetry plugin sends one frame per RENDERED frame, so game FPS is a hard
                ceiling on the sample rate. Measured by counting telemetry frames/s.
  3. RL LOOP  - measured separately by canyon_port/measure_sample_rate.py.

A rung is usable when achieved ~= requested AND render FPS > 20*N with margin.

The car is deliberately NOT driven: on a short track a full-throttle burst finishes the lap
and every later measurement then reads a car parked on the result screen. Physics ticks (and
therefore the clock) advance regardless, and the rendered scene is the same, so a parked
measurement is what we want. Note it does slightly understate physics load.

IMPORTANT: the game must be the FOREGROUND window. Maniaplanet throttles rendering to ~43 FPS
when it is not focused, which alone caps the multiplier at about 2x.

REQUIREMENTS
  * game running, car on the track, GAME WINDOW FOCUSED
  * telemetry plugin v0.3.2+ loaded (applies the speed)
  * speed probe v0.4.0+ loaded (logs the achieved rate this script parses)
  * no tmrl worker running - the telemetry socket takes one client

USAGE
  python canyon_port\\speed_ladder.py
  python canyon_port\\speed_ladder.py --levels 1,4,8,16 --seconds 4
"""
import argparse
import re
import socket
import struct
import time
from pathlib import Path

import vgamepad as vg

SPEED_FILE = Path.home() / "TmrlData" / "speed_control.txt"
OP_LOG = Path.home() / "Openplanet4" / "Openplanet.log"
FRAME = 48   # 12 float32 (plugin v0.5.0+ appends SideSpeed)
RATE_RE = re.compile(r"achieved game=([\d.]+)")


def set_speed(x):
    # Safety net for telemetry plugin < 0.3.2: that version skipped applying a target of
    # exactly 1.0, so "back to real time" silently left the engine at the previous multiplier.
    # A hair above 1.0 is always applied and is indistinguishable in practice.
    if x == 1.0:
        x = 1.0001
    SPEED_FILE.write_text(str(x))


def log_size():
    return OP_LOG.stat().st_size if OP_LOG.exists() else 0


def rates_since(offset):
    if not OP_LOG.exists():
        return []
    with open(OP_LOG, "rb") as f:
        f.seek(offset)
        return [float(m) for m in RATE_RE.findall(f.read().decode(errors="ignore"))]


class Telemetry:
    def __init__(self):
        self.s = socket.socket()
        self.s.settimeout(10)
        self.s.connect(("127.0.0.1", 9000))
        self.buf = b""
        self.frames = 0

    def poll(self):
        chunk = self.s.recv(65536)
        if not chunk:
            raise ConnectionError("plugin closed the connection")
        self.buf += chunk
        n = len(self.buf) // FRAME
        if n:
            last = self.buf[(n - 1) * FRAME: n * FRAME]
            self.buf = self.buf[n * FRAME:]
            self.frames += n
            return struct.unpack("<" + "f" * 12, last)
        return None

    def close(self):
        self.s.close()


def ensure_live(tel, pad, tries=4):
    """Make sure we are in a live run, not sitting on the finish/result screen."""
    for _ in range(tries):
        d = None
        while d is None:
            d = tel.poll()
        if d[8] < 0.5:
            return True
        pad.press_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_B)
        pad.update()
        time.sleep(0.25)
        pad.release_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_B)
        pad.update()
        time.sleep(1.5)
    return False


def run_rung(tel, pad, n, seconds):
    set_speed(n)
    time.sleep(2.0)                       # plugin picks it up; clock settles
    live = ensure_live(tel, pad)

    mark = log_size()
    tel.frames = 0
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < seconds:
        tel.poll()
    elapsed = time.perf_counter() - t0

    fps = tel.frames / elapsed if elapsed > 0.5 else float("nan")
    vals = rates_since(mark)
    vals = vals[1:] if len(vals) > 2 else vals   # first sample straddles the change
    achieved = sum(vals) / len(vals) if vals else None
    return achieved, fps, live


def main(levels, seconds):
    tel = Telemetry()
    pad = vg.VX360Gamepad()
    time.sleep(0.5)

    print("(car parked; game must be the foreground window)")
    print(f"{'req':>6} {'achieved':>9} {'renderFPS':>10} {'need':>6} {'FPS headroom':>13}  verdict")
    print("-" * 68)
    best = 1.0
    try:
        for n in levels:
            ach, fps, live = run_rung(tel, pad, n, seconds)
            needed = 20 * n
            ach_s = f"{ach:.2f}x" if ach is not None else "    n/a"
            head = (fps / needed) if (fps == fps and needed) else float("nan")
            ok_engine = (ach is None) or (ach >= n * 0.85)
            ok_render = (fps == fps) and fps >= needed * 1.5
            if ok_engine and ok_render:
                verdict, best = "OK", n
            elif not ok_engine:
                verdict = f"engine only reached {ach:.1f}x"
            else:
                verdict = "render FPS too low"
            if not live:
                verdict += " [stuck on finish screen]"
            print(f"{n:>6.1f} {ach_s:>9} {fps:>10.0f} {needed:>6} {head:>12.1f}x  {verdict}")
    finally:
        set_speed(1.0)
        pad.reset()
        pad.update()
        time.sleep(0.5)
        tel.close()

    print("-" * 68)
    print(f"highest usable multiplier: {best}x")
    print()
    print(f"Next:  python canyon_port\\apply_speed_config.py {best}")
    print(f"       python canyon_port\\set_game_speed.py {best}")
    print( "       python canyon_port\\measure_sample_rate.py")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--levels", default="1,2,4,8,12,16")
    ap.add_argument("--seconds", type=float, default=4.0)
    a = ap.parse_args()
    main([float(x) for x in a.levels.split(",")], a.seconds)
