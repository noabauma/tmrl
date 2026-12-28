"""
Set the Maniaplanet simulation speed multiplier.

The telemetry plugin (v0.3.0+) polls a control file a few times per second and writes the
multiplier into the engine's CMwCmdBufferCore time-scale field. 1.0 = real time.

    python canyon_port\\set_game_speed.py 4        # run the simulation 4x faster
    python canyon_port\\set_game_speed.py 1        # back to real time
    python canyon_port\\set_game_speed.py 4 --verify   # also measure what was achieved

Slow motion (below 1) only works while the game is offline: start it with /offline. Online the
plugin (v0.6.0+) runs the game at 1x instead.

IMPORTANT: the multiplier alone does NOT give you 4x the RL samples. At Nx the agent must
also act N times faster in wall-clock terms, i.e. time_step_duration = 0.05/N. Use
    python canyon_port\\apply_speed_config.py 4
to rescale the tmrl timings to match, and read canyon_port/SPEEDUP.md for why.
"""
import argparse
import time
from pathlib import Path

SPEED_FILE = Path.home() / "TmrlData" / "speed_control.txt"


def set_speed(multiplier: float):
    SPEED_FILE.parent.mkdir(parents=True, exist_ok=True)
    SPEED_FILE.write_text(f"{multiplier}")
    print(f"requested {multiplier}x  ->  {SPEED_FILE}")
    print("(the plugin polls this file; give it ~0.5 s to take effect)")
    if multiplier < 1:
        print("slow motion only works offline (start the game with /offline); online it stays at 1x")


def verify(expected: float, seconds: float = 4.0):
    """Measure the achieved speed from telemetry: distance driven per wall-second is not
    usable when the car is parked, so we compare the plugin's own frame cadence against
    the game clock by watching how fast the race position/distance evolve is unreliable.
    Instead, drive the car isn't required: we simply report what the probe plugin logs.
    Here we do the robust thing: sample the OpenPlanet log's rate lines if present."""
    log = Path.home() / "Openplanet4" / "Openplanet.log"
    if not log.exists():
        print("no Openplanet log found; load the TMRL speed probe to see measured rates")
        return
    time.sleep(seconds)
    lines = [l for l in log.read_text(errors="ignore").splitlines() if "per real-second" in l]
    if not lines:
        print("no rate lines in the log (load the 'TMRL speed probe' plugin to measure).")
        return
    print("latest measured rate:")
    print("  " + lines[-1].split("]")[-1].strip())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("multiplier", type=float, help="1.0 = real time; 4 = four times faster")
    ap.add_argument("--verify", action="store_true", help="report the measured rate afterwards")
    args = ap.parse_args()
    if not (0.05 <= args.multiplier <= 100.0):
        raise SystemExit("multiplier must be between 0.05 and 100")
    set_speed(args.multiplier)
    if args.verify:
        verify(args.multiplier)
