"""
Decisive test for parallel game instances: does screen capture work on an UNFOCUSED window?

tmrl captures with GetWindowDC + BitBlt (tmrl/custom/tm/utils/window.py). Some drivers/games
return black or stale frames when the window is not the foreground window. If capture only
works while focused, parallel instances are impossible on one PC (only one window can be
focused at a time) — see canyon_port/SPEEDUP.md, Avenue 2.

HOW TO RUN
  1. Start the game and load a track. Let the car roll or sit somewhere with animation
     (clouds/ghost moving is enough).
  2. Click on ANOTHER window (this terminal) so the game is NOT focused.
  3. python canyon_port\test_capture_unfocused.py

PASS  : frames are non-black AND differ between grabs -> background capture works.
UNSURE: non-black but identical -> nothing in the scene moved; retry while driving.
FAIL  : black/empty frames -> BitBlt cannot capture this window in the background;
        a different capture backend would be needed (PrintWindow with
        PW_RENDERFULLCONTENT, Windows.Graphics.Capture, or dxcam).
"""
import time

import numpy as np
import cv2

from tmrl.custom.tm.utils.window import WindowInterface
import tmrl.config.config_constants as cfg


def main():
    win = WindowInterface(cfg.WINDOW_TITLE)
    frames = []
    for i in range(3):
        frames.append(win.screenshot()[:, :, :3])
        time.sleep(0.7)

    a, b, c = frames
    nonblack = int((a.max(axis=2) > 10).sum())
    total = a.shape[0] * a.shape[1]
    d1 = float(np.abs(a.astype(int) - b.astype(int)).mean())
    d2 = float(np.abs(b.astype(int) - c.astype(int)).mean())

    print(f"captured shape      : {a.shape}")
    print(f"non-black pixels    : {nonblack}/{total} ({100.0 * nonblack / total:.1f}%)")
    print(f"mean brightness     : {a.mean():.1f}")
    print(f"frame-to-frame diff : {d1:.2f}, {d2:.2f}")

    cv2.imwrite("canyon_port/capture_unfocused.png", c)
    print("saved               : canyon_port/capture_unfocused.png (inspect it!)")

    if nonblack < total * 0.05:
        print("\nRESULT: FAIL - frames are essentially black while unfocused.")
    elif max(d1, d2) < 0.05:
        print("\nRESULT: UNSURE - frames are live-looking but identical; nothing moved.")
        print("        Re-run while the car is driving to confirm frames update.")
    else:
        print("\nRESULT: PASS - background capture returns live, changing frames.")


if __name__ == "__main__":
    main()
