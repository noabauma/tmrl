"""
Rescale tmrl's timings for a given game-speed multiplier N.

WHY THIS IS NEEDED
The engine multiplier makes the simulation advance N times faster per wall-second. It does
NOT by itself give more RL samples: tmrl's control loop is wall-clock scheduled, so at Nx with
unchanged timings the agent acts N times less often *per game-second* (at 4x it would decide
every 0.2 s of game time ~ 6 m of track at 30 m/s — far too coarse, and it silently stretches
the effective discount horizon too).

So for every N you must divide the wall-clock periods by N:
    time_step_duration    0.05  -> 0.05/N     (keeps the agent at 20 Hz in GAME time)
    start_obs_capture     0.04  -> 0.04/N
    SLEEP_TIME_AT_RESET   1.5   -> 1.5/N      (a wall-clock sleep waiting on a game-time countdown)

Everything expressed in game-time units stays put: episode length in steps, the reward
function's failure counter, and the spatial reward itself are all unaffected.

    python canyon_port\\apply_speed_config.py 4      # scale timings for 4x
    python canyon_port\\apply_speed_config.py 1      # back to real-time defaults

Measured budget on this machine (256x128 window): capture 0.32 ms + preprocess 0.12 ms +
inference ~1.0 ms ~= 1.4 ms per step, so the loop itself can sustain well above 100 Hz.
The practical limits are the game's render FPS (needs to exceed the sample rate, else you
capture duplicate frames) and whether the engine really executes 100*N physics ticks/s.
Verify both with --check after starting a run.
"""
import argparse
import json
import shutil
from pathlib import Path

CONFIG = Path.home() / "TmrlData" / "config" / "config.json"

BASE_CONTROL_HZ = 20.0    # tmrl default: 20 decisions per GAME second
# Time cost per GAME second. Left at tmrl's default of 0.0: the RAW episode return saturates
# (any finish scores the same), but the agent maximises the DISCOUNTED return, and GAMMA=0.995
# already makes an earlier finish worth substantially more than a late one. Set this negative
# only if you want explicit, undiscounted time pressure.
TIME_PENALTY_PER_GAME_SECOND = 0.0   # tmrl default: GAMMA already rewards finishing sooner
BASE_OBS_CAPTURE = 0.04
# Canyon's post-respawn countdown (RaceState BeforeStart -> Running) measured at 3.1-4.0 s of
# GAME time. tmrl's stock 1.5 s is a TM2020 value: with it the episode starts mid-countdown,
# the car is immobile for most of its 4 s, never makes progress, and dies at the 81-step
# no-progress cutoff every time. Wait out the countdown with margin.
BASE_SLEEP_RESET = 4.5


def apply(n: float, control_hz: float = BASE_CONTROL_HZ):
    cfg = json.loads(CONFIG.read_text())
    backup = CONFIG.with_suffix(".json.speed.bak")
    if not backup.exists():
        shutil.copy2(CONFIG, backup)
        print(f"backed up -> {backup}")

    env = cfg.setdefault("ENV", {})
    rt = env.setdefault("RTGYM_CONFIG", {})

    changes = []

    def put(d, key, value, label):
        old = d.get(key)
        if old != value:
            changes.append(f"{label}: {old} -> {value}")
            d[key] = value

    step_wall = 1.0 / (control_hz * n)
    put(rt, "time_step_duration", round(step_wall, 6), "RTGYM.time_step_duration")
    put(rt, "start_obs_capture", round(step_wall * 0.8, 6), "RTGYM.start_obs_capture")
    # per-STEP penalty derived from the per-second rate and the control rate
    rc = env.setdefault("REWARD_CONFIG", {})
    put(rc, "CONSTANT_PENALTY", round(TIME_PENALTY_PER_GAME_SECOND / control_hz, 5),
        "REWARD.CONSTANT_PENALTY")
    put(env, "SLEEP_TIME_AT_RESET", round(BASE_SLEEP_RESET / n, 4), "ENV.SLEEP_TIME_AT_RESET")
    # tmrl also has fixed wall-clock waits for GAME events (finish-screen animation, respawn
    # countdown). Those scale with the time multiplier too; the interface divides them by this.
    put(env, "GAME_SPEED", n, "ENV.GAME_SPEED")

    CONFIG.write_text(json.dumps(cfg, indent=2))
    if changes:
        print(f"timings rescaled for {n}x:")
        for c in changes:
            print("  - " + c)
    else:
        print(f"already configured for {n}x")
    print(f"\ncontrol rate: {control_hz:.0f} Hz in game time  ({control_hz*n:.0f} Hz wall clock)")
    print(f"wrote {CONFIG}")
    print(f"Now set the engine speed too:  python canyon_port\\set_game_speed.py {n}")
    print("Both must match, or the agent's game-time control rate will be wrong.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("multiplier", type=float, help="game speed multiplier N (1 = real time)")
    ap.add_argument("--control-hz", type=float, default=BASE_CONTROL_HZ,
                    help="agent decisions per GAME second (default 20; raise for finer car control)")
    args = ap.parse_args()
    if not (0.5 <= args.multiplier <= 20.0):
        raise SystemExit("pick N between 0.5 and 20")
    apply(args.multiplier, args.control_hz)
