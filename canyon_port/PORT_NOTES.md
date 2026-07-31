# tmrl → Trackmania 2 Canyon (Maniaplanet 4) port

Working notes for running tmrl against TM2 Canyon instead of TM2020.
Repo lives at `C:\Users\Noah\src\tmrl` (same tree as `/mnt/c/Users/Noah/src/tmrl` in WSL).

## How the port works

tmrl touches the game through four channels. What changes for Canyon:

| Channel | TM2020 | Canyon status |
|---|---|---|
| Telemetry | OpenPlanet plugin, 11 float32 over TCP `127.0.0.1:9000` | **Rewritten**: `plugin/TMRL_GrabData_Canyon/` (same wire protocol → Python side unchanged) |
| Screen capture | `win32gui` by window title `"Trackmania"` | **Config-driven now**: `ENV.WINDOW_TITLE` in config.json (set to `"ManiaPlanet"`) |
| Input | vgamepad virtual Xbox pad (XInput) | Unchanged — Maniaplanet accepts XInput pads with the same default bindings |
| Episode reset / finish UI | "give up" binding + hardcoded pixel clicks on the TM2020 finish popup | **Needs empirical tuning** (see Step 7) |

The plugin reads vehicle physics via the **VehicleState** dependency (ships inside
OpenPlanet, proven on MP4 by the "Data Sender" plugin) and the finish flag via
`CTrackManiaScriptPlayer.RaceState == Finished` (MP4 has no TM2020-style
`UISequence` finish enum — verified against mp4.openplanet.dev).

## Environment choice

Use the **vision env** (`TM20FULL`), NOT the LIDAR env. The LIDAR pipeline
thresholds near-black pixels tuned to TM2020 Stadium road borders; Canyon's
visuals don't have them. `apply_canyon_config.py` sets this.

## Bring-up sequence

Steps marked **[you]** need the Windows GUI; the rest can run from WSL/PowerShell.

1. **Python env** — done from WSL: venv at `.venv\` (Python 3.14), `pip install -e .`.
   - **[you]** vgamepad needs the **ViGEmBus driver**. If pip didn't trigger its
     installer, install it manually: https://github.com/nefarius/ViGEmBus/releases
     (accept the UAC prompt).
2. **[you] Install OpenPlanet for Maniaplanet 4**: https://openplanet.dev/download/v4
   (note: `/v4`, the Maniaplanet build — not the TM2020 one). Launch TM2 Canyon
   once so `C:\Users\Noah\Openplanet4\` exists.
3. **[you] Developer signature mode**: in game, `f3` → Settings → signature mode
   → **Developer** (unsigned local plugins won't load otherwise).
4. **Install the plugin**: `python canyon_port\install_plugin.py`
   (copies `plugin/TMRL_GrabData_Canyon/` → `Openplanet4\Plugins\`).
   Then **[you]** in game: `f3` → Developer → (Re)load plugin → *TMRL grab data
   (Canyon/MP4)*. The OpenPlanet log should print `Waiting for incoming connection...`.
5. **Prove telemetry** (the go/no-go gate): load a Canyon track, then run
   `python canyon_port\test_telemetry.py` and drive. Check:
   - Speed/Position/RPM/Gear move and look sane (position in meters, speed in m/s);
   - Gas/Steer/Brake mirror your inputs;
   - **Finish flips to 1.0 when you cross the line** (needed for reward recording);
   - values drop to 0.0 in menus (null-guard working) and recover in-race.
   If a symbol fails to compile at plugin load, check the OpenPlanet log; the two
   fallbacks documented in `Main.as` comments: `CTrackManiaPlayer::ERaceState`
   (enum one level up) and `vis.RPM` (instead of `VehicleState::GetRPM`).
6. **Bootstrap + configure tmrl**:
   - `.venv\Scripts\python -c "import tmrl"`  → creates `C:\Users\Noah\TmrlData`
     (downloads the TM2020 resources zip; harmless).
   - `.venv\Scripts\python canyon_port\apply_canyon_config.py` → vision env,
     gamepad on, `WINDOW_TITLE="ManiaPlanet"`, replays off. **Verify the real
     window title** of the running game (Alt-Tab shows it) — capture does an
     exact match; adjust with `--window-title` if it differs.
   - Set the game windowed at a small resolution and match
     `ENV.WINDOW_WIDTH/WINDOW_HEIGHT` (TM2020 default for the vision env: 256×128,
     but anything consistent works — the frame is resized to 64×64 anyway).
   - `python -m tmrl --check-environment` for a capture sanity check.
7. **Reset & finish handling** (expect to iterate here):
   - Reset presses the "give up" binding — virtual pad **B** (gamepad mode) or
     **Delete** (keyboard mode): `tmrl/custom/tm/utils/control_gamepad.py:21`,
     `control_keyboard.py`. **[you]** confirm Canyon's default give-up binding
     matches, or rebind in-game; tune `ENV.SLEEP_TIME_AT_RESET` to the respawn
     countdown.
   - After a finish, tmrl presses pad **A** / clicks TM2020-specific pixels to
     dismiss the finish screen (`tm_gym_interfaces.py:165`, `control_mouse.py`).
     Canyon's end-of-race UI differs — watch what actually happens on the first
     finished episode and adjust (gamepad A may just work; the mouse path won't).
8. **Record the reward line**: `python -m tmrl --record-reward` and drive the
   track once, cleanly. Stops on the finish flag; writes `TmrlData\reward\reward.pkl`.
9. **Train**: three PowerShell windows (venv activated):
   `python -m tmrl --server`, then `--trainer`, then `--worker`.
   The pretrained TM2020 weights don't transfer — set a fresh `RUN_NAME` in
   config.json to train from scratch. Real-time only; expect hours.

## Open items / verification list

- [x] Python 3.14 wheels: all fine (torch 2.13.0 cp314, opencv 5.0.0.93). 2026-07-28.
- [x] Window title: exactly `ManiaPlanet` (verified via Get-Process) — matches config.
- [x] Plugin compiles + loads on MP4 (v0.1.1). NOTE: needed a fix vs the TM2020
      original — OpenPlanet 1.29 deprecated `CanRead()`/`CanWrite()`; the listening
      socket now uses poll-`Accept()`-until-non-null (Data Sender pattern) + `IsReady()`.
- [x] Live telemetry validated with a real lap: speed (m/s, ~121 max), RPM ≤10000,
      gears 1-6, inputs mirror, `Distance` monotone 0→1981 m, finish flag fires at
      the line and holds 1 on the result screen.
      Quirk: at the finish moment `ViewingPlayerState()` briefly nulls → position
      reads (0,0,0) while finish=1. Harmless: `record.py:75` appends positions only
      in the not-finished branch, and the env terminates on the flag anyway.
- [ ] `vis.CurGear` reverse-gear encoding (uint on MP4 vs int on TM2020) — cosmetic,
      observation only.
- [x] Virtual-gamepad control confirmed end-to-end (throttle/steer registered in
      telemetry; pad B = give-up -> instant respawn, Distance resets to 0).
      Probe result: a clean give-up does NOT pulse the finish flag at all.
- [x] Finish-screen dismissal: root cause of early-episode churn. Maniaplanet holds
      RaceState=Finished on the result screen until a new run starts and TM2020's
      blind A-press doesn't reliably restart it. Fixed with a telemetry-verified
      gate: `TM2020Interface.ensure_run_is_live()` (tm_gym_interfaces.py, called
      from reset_common) presses dismiss/respawn until data[8] clears (15s timeout).
      Same class of fix in `record.py`: wait-for-live arming + 20-frame finish
      debounce + give-up discard.
- [x] Full training smoke run passed on CPU (2026-07-31): worker episodes 6-9s
      (legit failure-counter terminations), nonzero return_train (19.75), trainer
      rounds completing (critic loss 71->44), weight updates reaching the worker.
      CPU round_time ~133-225s for 200 gradient steps -> switched trainer to CUDA
      (torch cu128 build, RTX 3060).
- [ ] Obs normalization constants (speed/1000, gear/10, rpm/10000 in
      `tm_preprocessors.py`) — Canyon ranges match TM2020 well; keep as-is.

## Code changes made to tmrl (all backward-compatible)

- `tmrl/config/config_constants.py`: new `WINDOW_TITLE` config key (default `"Trackmania"`).
- `tmrl/custom/tm/tm_gym_interfaces.py`, `tmrl/tools/check_environment.py`,
  `tmrl/custom/tm/utils/window.py`: window title now read from config.
- `canyon_port/`: plugin, installer, telemetry tester, config patcher, these notes.
