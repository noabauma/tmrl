"""
Install the TMRL Canyon telemetry plugin into OpenPlanet for Maniaplanet.

Copies canyon_port/plugin/TMRL_GrabData_Canyon/ (info.toml + Main.as) into
  C:\\Users\\<you>\\Openplanet4\\Plugins\\TMRL_GrabData_Canyon\\

Prerequisites:
  * OpenPlanet for Maniaplanet 4 installed (https://openplanet.dev/download/v4)
    and started at least once with the game (so the Openplanet4 folder exists).
  * In-game: f3 -> Settings -> set plugin signature mode to "Developer",
    otherwise this unsigned source plugin will not load.

After copying: in the game press f3 -> Developer -> (Re)load plugin ->
"TMRL grab data (Canyon/MP4)". The OpenPlanet log should show
"Waiting for incoming connection...".
"""
import shutil
import sys
from pathlib import Path

PLUGIN_NAME = "TMRL_GrabData_Canyon"
SRC = Path(__file__).resolve().parent / "plugin" / PLUGIN_NAME


def main():
    openplanet = Path.home() / "Openplanet4"
    if not openplanet.exists():
        sys.exit(
            f"Openplanet4 folder not found at {openplanet}\n"
            "Install OpenPlanet for Maniaplanet (openplanet.dev/download/v4) and "
            "launch the game once with it, then re-run this script."
        )
    dst = openplanet / "Plugins" / PLUGIN_NAME
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(SRC, dst)
    print(f"Installed plugin -> {dst}")
    print("Now in the game: f3 -> Settings -> signature mode 'Developer',")
    print("then f3 -> Developer -> (Re)load plugin -> 'TMRL grab data (Canyon/MP4)'.")


if __name__ == "__main__":
    main()
