"""
Measure the ACTUAL game speedup, end to end.

Drives the car with constant throttle for a fixed number of WALL-clock seconds, first at 1x
then at Nx, and compares how far it got. If the engine really runs N times faster, the car
covers ~N times the distance in the same wall time.

    python canyon_port\\verify_speed.py 4

Requirements: game running, car on the training track, telemetry plugin v0.3.0+ loaded,
and the TMRL speed probe NOT loaded (it fights over the same field).
Leaves the game back at 1x when finished.
"""
import argparse
import time
from pathlib import Path

import vgamepad as vg
from tmrl.custom.tm.utils.tools import TM2020OpenPlanetClient

SPEED_FILE = Path.home() / "TmrlData" / "speed_control.txt"


def set_speed(x: float):
    SPEED_FILE.write_text(str(x))
    time.sleep(1.5)  # plugin polls a few times per second


def respawn(pad, client):
    pad.press_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_B)
    pad.update()
    time.sleep(0.3)
    pad.release_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_B)
    pad.update()
    time.sleep(2.0)
    return client.retrieve_data()


def run_trial(pad, client, seconds: float):
    """Full throttle for `seconds` of WALL time; return distance travelled (game metres)."""
    d0 = client.retrieve_data()
    start_dist = d0[1]
    pad.right_trigger_float(value_float=1.0)
    pad.update()
    t0 = time.time()
    while time.time() - t0 < seconds:
        client.retrieve_data()
        time.sleep(0.02)
    pad.right_trigger_float(value_float=0.0)
    pad.update()
    d1 = client.retrieve_data()
    return d1[1] - start_dist


def main(n: float, seconds: float):
    client = TM2020OpenPlanetClient()
    time.sleep(0.3)
    pad = vg.VX360Gamepad()
    time.sleep(0.5)

    try:
        print(f"--- trial 1: real time (1x), {seconds}s of wall clock ---")
        set_speed(1.0)
        respawn(pad, client)
        base = run_trial(pad, client, seconds)
        print(f"    distance covered: {base:.1f} m")

        print(f"--- trial 2: {n}x, same {seconds}s of wall clock ---")
        respawn(pad, client)
        set_speed(n)
        fast = run_trial(pad, client, seconds)
        print(f"    distance covered: {fast:.1f} m")

        print()
        if base > 1.0:
            ratio = fast / base
            print(f"measured speedup: {ratio:.2f}x   (requested {n}x)")
            if ratio >= n * 0.8:
                print("RESULT: PASS - the engine really is running faster.")
            elif ratio > 1.2:
                print("RESULT: PARTIAL - faster, but short of the request. The engine may not")
                print("        sustain 100*N physics ticks/s, or FPS is limiting it.")
            else:
                print("RESULT: FAIL - no real speedup. Is the speed probe still loaded and")
                print("        fighting over the field? Check the OpenPlanet log.")
        else:
            print("baseline distance was ~0 - the car did not move; check the car is on track.")
    finally:
        set_speed(1.0)
        pad.reset()
        pad.update()
        time.sleep(0.2)
        print("(reset to 1x, pad released)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("multiplier", type=float, nargs="?", default=4.0)
    ap.add_argument("--seconds", type=float, default=4.0, help="wall-clock seconds per trial")
    args = ap.parse_args()
    main(args.multiplier, args.seconds)
