# tmrl on Trackmania 2 Canyon — how to run everything yourself

Self-contained runbook for training the RL driver on TM2 Canyon (Maniaplanet).
No AI assistant required. Engineering history and design notes live in
[PORT_NOTES.md](PORT_NOTES.md).

**Repo**: `C:\Users\Noah\src\tmrl` (branch `tm2canyon`; from WSL it's
`/mnt/c/Users/Noah/src/tmrl`). Python venv: `.venv\` inside the repo.
Runtime data (config, reward, weights, checkpoints): `C:\Users\Noah\TmrlData\`.

---

## 1. One-time setup (already done on this PC)

Listed for reinstalls / new machines:

1. Windows Python 3.10+ (this PC: 3.14 via the Python install manager).
2. `cd C:\Users\Noah\src\tmrl && python -m venv .venv && .venv\Scripts\Activate.ps1`
   then `pip install -e .` — on Windows this pulls `pywin32` and `vgamepad`;
   vgamepad triggers the **ViGEmBus driver** installer (accept the UAC prompt).
3. CUDA torch for the trainer (PyPI torch is CPU-only):
   `pip install torch --index-url https://download.pytorch.org/whl/cu128 --force-reinstall`
4. **OpenPlanet for Maniaplanet 4**: https://openplanet.dev/download/v4
   (the `/v4` build — NOT the Trackmania-2020 one). Launch the game once so
   `C:\Users\Noah\Openplanet4\` exists.
5. In game: `f3` → Settings → plugin signature mode → **Developer**
   (unsigned local plugins won't load otherwise).
6. Install the telemetry plugin: `python canyon_port\install_plugin.py`
   then in game `f3` → Developer → Load plugin → *TMRL grab data (Canyon/MP4)*.
7. First tmrl run creates `TmrlData`: `python -c "import tmrl"`,
   then apply the Canyon settings: `python canyon_port\apply_canyon_config.py`.

## 2. Per-session game setup

- Game **windowed** (tmrl force-resizes it to 256×128 at the top-left — normal).
- Load the training track (the one `reward.pkl` was recorded on).
- `f3` to **hide the OpenPlanet overlay** — otherwise its menu bar is baked into
  the frames the agent sees.
- Keep the game window **focused** whenever the worker or a test script needs to
  send input (virtual pad input only reaches the focused game). Screen capture
  and telemetry work regardless of focus.
- **Never press Esc while recording/training** — pause menus report
  `RaceState=Finished`, which reads as "race over" to the pipeline.

## 3. Train

Three PowerShell windows (or three background jobs), in this order:

```powershell
cd C:\Users\Noah\src\tmrl
.\.venv\Scripts\Activate.ps1
python -m tmrl --server    # window 1
python -m tmrl --trainer   # window 2 (GPU)
python -m tmrl --worker    # window 3 (takes over the game)
```

Then leave the game focused and hands off. The worker drives, respawns via the
virtual pad's B button, and streams samples; the trainer prints stats each round
(`return_train` should trend upward over hours). Weights/checkpoints land in
`TmrlData\weights\<RUN_NAME>.tmod` and `TmrlData\checkpoints\`.

**Stopping**: Ctrl+C in each window. If the processes were started detached,
kill them explicitly — orphaned tmrl processes keep the ports and break the
next launch:

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -match 'tmrl|multiprocessing' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

**Resuming**: same three commands; the trainer resumes from its checkpoint as
long as `RUN_NAME` is unchanged. New experiment = new `RUN_NAME` in
`TmrlData\config\config.json`.

## 4. Switching to a new track

`reward.pkl` encodes one track at a time:

1. Load the new track, close all menus.
2. `python -m tmrl --record-reward`
3. Press Delete (give up) to respawn, then drive **one clean lap** on the line
   the agent should learn. Messed up? Just respawn — the recorder discards the
   attempt and starts over. It stops by itself at the finish.
4. Back up the old file first if you want to keep it
   (`TmrlData\reward\reward.pkl`).
5. Set a fresh `RUN_NAME` before training on the new track.

## 5. Diagnostic tools (in `canyon_port\`)

| Tool | What it proves |
|---|---|
| `python canyon_port\test_telemetry.py` | Plugin streams live data (drive and watch values; finish flips to 1 at the line). Note: single-client — don't run while the worker is running. |
| `python canyon_port\test_gamepad_drive.py` | Virtual pad drives the game (throttle 2.5 s, steer, then B-respawn). Focus the game within 8 s of starting it. |
| `python -m tmrl --check-environment` | Full env: capture + telemetry + episode resets, shows what the agent sees. |

## 6. Config quick reference (`TmrlData\config\config.json`)

| Key | Canyon value | Meaning |
|---|---|---|
| `ENV.RTGYM_INTERFACE` | `TM20FULL` | Vision env. Never use the LIDAR envs on Canyon (tuned to TM2020 Stadium's black road borders). |
| `ENV.WINDOW_TITLE` | `ManiaPlanet` | Exact window title for capture/control. |
| `VIRTUAL_GAMEPAD` | `true` | Analog control + working B-button resets. |
| `RUN_NAME` | per experiment | Names weights/checkpoints; change per experiment. |
| `CUDA_TRAINING` | `true` | Trainer on the GPU. |
| `CUDA_INFERENCE` | `false` | Worker inference on CPU (leaves GPU to game+trainer). |
| `ENV.SLEEP_TIME_AT_RESET` | `1.5` | Wait after respawn. Can likely be trimmed (~1.0) to squeeze more samples/hour — test that episodes don't start mid-countdown. |
| `WANDB_*` | tmrl demo project | Set your own account for private training curves. |

## 7. Performance notes — what limits training speed

The hard limit is **sample collection at real time**: one game, one worker,
~20 samples/s. Maniaplanet has no TMInterface-style game acceleration or
save-states (that's TMNF-only tooling), so the game cannot run faster than
real time. The trainer is capped at 4 gradient steps per collected sample
(`MAX_TRAINING_STEPS_PER_ENVIRONMENT_STEP`), which the RTX 3060 saturates
easily — **GPU is not the bottleneck; collection is.**

What actually helps:
- Wall-clock hours: run overnight; the PC is dedicated while training.
- Keep game FPS solid (lowest graphics settings; the window is 256×128 anyway)
  and close overlay apps (NVIDIA overlay, Discord overlays) to avoid
  `Time-step timed out` warnings — dropped time-steps hurt learning quality.
- Trim `SLEEP_TIME_AT_RESET` (see §6) — resets are ~15–20 % of early training.
- Cautiously raise `MAX_TRAINING_STEPS_PER_ENVIRONMENT_STEP` (e.g. 4 → 6) for
  more learning per sample; watch for instability.

What does NOT work on one PC: parallel game instances. The plugin port (9000)
and window title are single-instance, and only the focused window receives
virtual-pad input. tmrl's distributed design does support **workers on other
PCs** (each with its own game + plugin, pointing `PUBLIC_IP_SERVER` at this
machine, `LOCALHOST_WORKER: false`) — that is the legitimate way to scale
collection if a second gaming PC is ever available.

## 8. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Plugin won't load: "not suitable for the current signature mode" | Re-enable Developer signature mode (`f3` → Settings). Verify `DeveloperMode=true` in `Openplanet4\Settings.ini`. |
| `OpenPlanet stopped sending data since more than 10.0s` | Plugin not loaded (f3 → reload), game closed, or **another client is hogging the single-client socket** (e.g. `test_telemetry.py` still running). |
| New server fails: `CannotListenError ... 55555` | Orphaned tmrl processes from a previous run — kill them (see §3). |
| Episodes terminate instantly / car sits on the result screen | Should be handled by `ensure_run_is_live()` (`tm_gym_interfaces.py`); if the 15 s warning appears, the game is stuck somewhere unexpected — check the game screen. |
| Captured frames show menus/overlay | Hide overlay (`f3`); game must be windowed and on-track. |
| Worker drives but car doesn't respond | Game window not focused. |
| Recording ends with ~0 checkpoints or aborts | Started on a result screen or paused — recorder now waits for a live run; drive start→finish without Esc. |
| Trainer suspiciously slow (`training_step_duration` ~0.5 s) despite `CUDA_TRAINING: true` | The checkpoint in `TmrlData\checkpoints\` was created by a CPU run and pins the model to CPU on resume (no python.exe in `nvidia-smi`). Delete `<RUN_NAME>_t.tcpt` and restart the trainer (loses trainer progress for that run). Healthy GPU step time is ~0.01–0.05 s. |

## Maniaplanet quirks discovered during the port (vs TM2020)

- `RaceState == Finished` holds on result screens AND pause menus, and persists
  after a finished run until the next run starts. A give-up does **not** pulse it.
- At the finish moment the vehicle-state handle briefly nulls → position reads
  (0,0,0) for a frame while finish=1 (handled everywhere it matters).
- OpenPlanet 1.29 deprecated `Net::Socket.CanRead()/CanWrite()`; the plugin
  polls `Accept()` until non-null instead (see `plugin/TMRL_GrabData_Canyon/Main.as`).
- Give-up (B/Delete) respawns near-instantly and resets `Distance` to 0.
