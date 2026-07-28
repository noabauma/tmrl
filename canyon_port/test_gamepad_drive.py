"""
Closed-loop input test: drive the Canyon car via the virtual gamepad.

Run while the game is on a track, car standing, GAME WINDOW FOCUSED.
Timeline (announced as it runs):
  t+0s   virtual Xbox 360 pad plugs in, 8s grace period to focus the game
  t+8s   full throttle (right trigger) for 2.5s, with a slight right steer at the end
  t+10.5s release everything
  t+12s  press B (expected Maniaplanet "give up" binding -> respawn at start)
  t+14s  pad unplugs, script exits

Verify via the telemetry stream: Gas should jump to 1.0 and RPM/Speed rise at t+8,
Steer should go positive ~t+10, and after t+12 the position should jump back to
the start line if B is indeed the give-up binding.
"""
import time
import vgamepad as vg


def main():
    pad = vg.VX360Gamepad()
    print("pad plugged in; focus the game window now (8s grace)...")
    time.sleep(8)

    print("full throttle...")
    pad.right_trigger_float(value_float=1.0)
    pad.update()
    time.sleep(1.5)

    print("throttle + slight right steer...")
    pad.left_joystick_float(x_value_float=0.4, y_value_float=0.0)
    pad.update()
    time.sleep(1.0)

    print("release everything...")
    pad.right_trigger_float(value_float=0.0)
    pad.left_joystick_float(x_value_float=0.0, y_value_float=0.0)
    pad.update()
    time.sleep(1.5)

    print("pressing B (give up / respawn)...")
    pad.press_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_B)
    pad.update()
    time.sleep(0.3)
    pad.release_button(button=vg.XUSB_BUTTON.XUSB_GAMEPAD_B)
    pad.update()
    time.sleep(2)

    print("done; pad unplugging.")


if __name__ == "__main__":
    main()
