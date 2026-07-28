"""
Patch a freshly-generated tmrl config.json for Trackmania 2 Canyon (Maniaplanet 4).

Run this AFTER you have installed tmrl on Windows and run it once (e.g. `python -c "import tmrl"`),
which creates  C:\\Users\\<you>\\TmrlData\\config\\config.json  with TM2020 defaults.

It changes only the Canyon-relevant keys and backs up the original:
  - ENV.RTGYM_INTERFACE -> "TM20FULL"   (vision env; the LIDAR env is tuned to TM2020
                                          Stadium's black road borders and will NOT work on Canyon)
  - VIRTUAL_GAMEPAD     -> true          (analog control via vgamepad/ViGEmBus)
  - ENV.WINDOW_TITLE    -> "ManiaPlanet" (window tmrl captures/controls -- verify against your game)
  - save_replays        -> false         (drops the TM2020-only ghost-saving plugin)

Usage:
    python apply_canyon_config.py                 # patch the default TmrlData location
    python apply_canyon_config.py --window-title "ManiaPlanet"
    python apply_canyon_config.py --config C:\\path\\to\\config.json
"""
import argparse
import json
import shutil
from pathlib import Path


def patch(config_path: Path, window_title: str):
    if not config_path.exists():
        raise SystemExit(
            f"config.json not found at {config_path}\n"
            "Install tmrl on Windows and run it once first: python -c \"import tmrl\""
        )

    with open(config_path) as f:
        cfg = json.load(f)

    backup = config_path.with_suffix(".json.tm2020.bak")
    if not backup.exists():
        shutil.copy2(config_path, backup)
        print(f"Backed up original -> {backup}")

    changes = []

    def set_top(key, value):
        if cfg.get(key) != value:
            changes.append(f"{key}: {cfg.get(key)!r} -> {value!r}")
            cfg[key] = value

    def set_env(key, value):
        env = cfg.setdefault("ENV", {})
        if env.get(key) != value:
            changes.append(f"ENV.{key}: {env.get(key)!r} -> {value!r}")
            env[key] = value

    set_env("RTGYM_INTERFACE", "TM20FULL")
    set_top("VIRTUAL_GAMEPAD", True)
    set_env("WINDOW_TITLE", window_title)

    # disable ghost saving if the interface_kwargs are present
    ikw = cfg.get("ENV", {}).get("interface_kwargs")
    if isinstance(ikw, dict) and ikw.get("save_replays", False):
        changes.append("ENV.interface_kwargs.save_replays: True -> False")
        ikw["save_replays"] = False

    with open(config_path, "w") as f:
        json.dump(cfg, f, indent=2)

    if changes:
        print("Applied Canyon config changes:")
        for c in changes:
            print("  - " + c)
    else:
        print("No changes needed -- config already set for Canyon.")
    print(f"\nWrote {config_path}")
    print("Reminder: also set ENV.WINDOW_WIDTH / WINDOW_HEIGHT to match your in-game resolution.")


if __name__ == "__main__":
    default_config = Path.home() / "TmrlData" / "config" / "config.json"
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=default_config,
                    help=f"path to config.json (default: {default_config})")
    ap.add_argument("--window-title", default="ManiaPlanet",
                    help="exact game window title (default: ManiaPlanet)")
    args = ap.parse_args()
    patch(args.config, args.window_title)
