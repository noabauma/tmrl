"""
Measure the REAL sample rate of the tmrl environment at the current settings.

This is limit 3 from canyon_port/speed_ladder.py: how fast the full loop actually turns —
window capture, telemetry, observation assembly, gamepad output and rtgym's scheduling.
It builds the same environment the worker uses and steps it with the neutral action.

    python canyon_port\\apply_speed_config.py 4
    python canyon_port\\set_game_speed.py 4
    python canyon_port\\measure_sample_rate.py --seconds 20

What to look for:
  * achieved rate close to the target (1 / time_step_duration) -> the loop keeps up
  * few or no 'Time-step timed out' warnings -> deadlines are being met
  * samples/s tells you the real training throughput gain vs the 20/s baseline

Requirements: game on the track, telemetry plugin loaded, no worker/trainer running.
The car will be driven by the neutral action (it mostly sits still); this measures timing,
not driving. It respawns once at the start.
"""
import argparse
import time
import warnings

import gymnasium
import numpy as np
from rtgym.envs.real_time_env import DEFAULT_CONFIG_DICT

import tmrl.config.config_constants as cfg
from tmrl.custom.tm.tm_gym_interfaces import TM2020Interface


def main(seconds):
    target_dt = cfg.ENV_CONFIG["RTGYM_CONFIG"].get("time_step_duration", 0.05)
    print(f"config: time_step_duration={target_dt}s  -> target {1/target_dt:.0f} Hz")
    print(f"        window {cfg.WINDOW_WIDTH}x{cfg.WINDOW_HEIGHT}, img {cfg.IMG_WIDTH}x{cfg.IMG_HEIGHT}, "
          f"hist {cfg.IMG_HIST_LEN}, gamepad={cfg.PRAGMA_GAMEPAD}")

    env_config = DEFAULT_CONFIG_DICT.copy()
    env_config["interface"] = TM2020Interface
    env_config["wait_on_done"] = True
    env_config["interface_kwargs"] = {
        "gamepad": cfg.PRAGMA_GAMEPAD,
        "grayscale": cfg.GRAYSCALE,
        "resize_to": (cfg.IMG_WIDTH, cfg.IMG_HEIGHT),
    }
    for k, v in cfg.ENV_CONFIG["RTGYM_CONFIG"].items():
        env_config[k] = v

    env = gymnasium.make(cfg.RTGYM_VERSION, config=env_config, disable_env_checker=True)

    # A neutral action makes no progress, so the reward function's failure counter ends the
    # episode within ~1 s. Hold a light throttle instead so episodes last, and reset whenever
    # the episode does end (crash / finish / no-progress). Reset intervals are excluded from
    # the step-timing statistics but counted, since they are real training overhead.
    action = np.array([0.45, 0.0, 0.0], dtype=np.float32)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        env.reset()
        steps = 0
        resets = 0
        durations = []
        in_episode = 0.0
        t_start = time.perf_counter()
        t_prev = time.perf_counter()
        while time.perf_counter() - t_start < seconds:
            _, _, term, trunc, _ = env.step(action)
            now = time.perf_counter()
            durations.append(now - t_prev)
            in_episode += now - t_prev
            steps += 1
            if term or trunc:
                env.reset()
                resets += 1
                t_prev = time.perf_counter()   # don't bill the reset to a step
            else:
                t_prev = now
        elapsed = time.perf_counter() - t_start
        timeouts = sum(1 for w in caught if "timed out" in str(w.message))

    env.close()

    d = np.array(durations[1:]) * 1000.0  # ms, drop the first
    rate = steps / elapsed                 # includes reset overhead: real throughput
    loop_rate = steps / in_episode if in_episode > 0 else 0.0   # excludes resets
    print()
    print(f"steps              : {steps} in {elapsed:.1f}s   ({resets} resets)")
    print(f"achieved rate      : {rate:.1f} samples/s overall, "
          f"{loop_rate:.1f} in-episode   (target {1/target_dt:.0f})")
    print(f"step duration ms   : mean {d.mean():.2f}  median {np.median(d):.2f}  "
          f"p95 {np.percentile(d,95):.2f}  max {d.max():.2f}")
    print(f"time-step timeouts : {timeouts}  ({100.0*timeouts/max(steps,1):.1f}% of steps)")
    print()
    speedup = rate / 20.0
    if loop_rate >= 0.9 / target_dt and timeouts < steps * 0.02:
        print(f"VERDICT: healthy. {speedup:.1f}x the 20 samples/s baseline.")
    elif timeouts >= steps * 0.02:
        print("VERDICT: missing deadlines. Lower the multiplier, or reduce per-step cost")
        print("         (smaller IMG_HIST_LEN, keep CUDA_INFERENCE off, close overlays).")
    else:
        print("VERDICT: running below target. Check game FPS (must exceed the sample rate)")
        print("         and that the engine sustains the requested multiplier.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=20.0)
    main(ap.parse_args().seconds)
