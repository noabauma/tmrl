"""
Standalone telemetry tester for the tmrl Trackmania 2 Canyon (Maniaplanet 4) port.

This talks to the OpenPlanet plugin exactly the way tmrl's TM2020OpenPlanetClient does
(tmrl/custom/tm/utils/tools.py): it connects as a TCP client to 127.0.0.1:9000 and reads
fixed 48-byte frames = 12 little-endian float32 values, in this order:

    [0] Speed          [1] Distance       [2] PosX      [3] PosY     [4] PosZ
    [5] InputSteer     [6] InputGas       [7] InputBrake(1/0)
    [8] Finish(1/0)    [9] Gear           [10] RPM      [11] SideSpeed

Use it to prove the Canyon plugin works BEFORE wiring up the full RL env:
  1. Launch Maniaplanet / TM2 Canyon, load a track, start driving.
  2. In the OpenPlanet (f3) menu, (re)load the "TMRL grab data" plugin.
  3. Run this script (no tmrl install needed -- pure stdlib):
         python test_telemetry.py
  4. Drive around. You should see Speed/Position change, InputGas/Steer react to your
     input, Gear/RPM move, and Finish flip to 1.0 when you cross the finish line.

If the numbers are live and sane, the hard part of the port is done.
"""
import socket
import struct
import time

HOST = "127.0.0.1"
PORT = 9000
NB_FLOATS = 12
FRAME_SIZE = NB_FLOATS * 4  # 48 bytes, matches struct '<' + 'f' * 12
LABELS = ["Speed", "Distance", "PosX", "PosY", "PosZ",
          "Steer", "Gas", "Brake", "Finish", "Gear", "RPM", "SideSpeed"]


def read_latest_frame(sock, buf):
    """Accumulate bytes and return (latest_complete_frame_tuple, leftover_buf)."""
    while True:
        chunk = sock.recv(4096)
        if not chunk:
            raise ConnectionError("plugin closed the connection")
        buf += chunk
        # keep only the most recent complete frame (same 'latest wins' logic as tmrl)
        if len(buf) >= FRAME_SIZE:
            nb_complete = len(buf) // FRAME_SIZE
            last = buf[(nb_complete - 1) * FRAME_SIZE: nb_complete * FRAME_SIZE]
            buf = buf[nb_complete * FRAME_SIZE:]
            return struct.unpack("<" + "f" * NB_FLOATS, last), buf


def main():
    print(f"Connecting to the OpenPlanet plugin at {HOST}:{PORT} ...")
    print("(make sure the game is running and the TMRL plugin is loaded via the f3 menu)\n")
    while True:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(10.0)
                sock.connect((HOST, PORT))
                print("Connected. Reading frames (Ctrl+C to stop):\n")
                buf = b""
                while True:
                    values, buf = read_latest_frame(sock, buf)
                    line = "  ".join(f"{lab}={val:8.2f}" for lab, val in zip(LABELS, values))
                    print(line)
                    time.sleep(0.05)  # ~20 Hz, tmrl's control rate
        except (ConnectionError, socket.timeout, OSError) as e:
            print(f"\n[connection lost: {e}] retrying in 2s ...\n")
            time.sleep(2.0)
        except KeyboardInterrupt:
            print("\nStopped.")
            return


if __name__ == "__main__":
    main()
