# tmrl → Trackmania 2 Canyon (Maniaplanet) port

> **Sharing this with someone?** Point them at **[GUIDE.md](GUIDE.md)** — a self-contained
> setup guide that also explains why this port exists and how it differs from upstream tmrl.
> This file is the personal operating runbook; [RESUME.md](RESUME.md) is for picking a
> training run back up.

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
- **Keep the game window focused while training.** Not for input — the telemetry plugin sets
  `CInputPort::IgnoreFocusForGamePads`, so the virtual pad drives the car even in the
  background (verified: gas 1.00 registered, 10 → 50.6 m/s, 110 m moved while unfocused).
  The reason is **frame rate**: Maniaplanet throttles rendering to ~43 FPS when it is not the
  foreground window, versus ~1900 FPS when it is. Since the telemetry plugin emits one frame
  per rendered frame, 43 FPS caps the sample rate at ~43 Hz — which limits you to about 2x
  even though the engine happily runs 20x. No setting to disable that throttle was found.
  - At **1x** you can freely use the PC while training.
  - At **accelerated speeds the game must stay focused**, so the machine is dedicated.
  - Keyboard control mode always needs focus (`SendInput` targets the foreground window) —
    stay on `VIRTUAL_GAMEPAD: true`.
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

## 3b. Accelerated training (game speed > 1x)

The simulation speed is controllable (see [SPEEDUP.md](SPEEDUP.md)). Two things must always
be changed **together** — the engine multiplier and tmrl's wall-clock timings:

```powershell
python canyon_port\apply_speed_config.py 4     # rescales time_step_duration, start_obs_capture, SLEEP_TIME_AT_RESET
python canyon_port\set_game_speed.py 4         # tells the plugin to run the engine at 4x
```

Then start server/trainer/worker as usual. To go back: run both with `1`.

Slow motion (below 1x) only works while the game is offline (start it with `/offline`). While it is
connected to Nadeo, or connecting, the plugin runs the game at 1x.

Why both: the multiplier makes game time pass N times faster; if the RL loop kept its 20 Hz
wall-clock schedule, the agent would act N times less often *per game-second*. Dividing the
step duration by N keeps the agent at 20 Hz in game time and yields N times more samples per
wall-second.

**What to watch when raising N**
- `Time-step timed out` warnings in the worker → the loop is missing its (shorter) deadline.
- In-game FPS must stay above the sample rate (20xN), else frames repeat. Lowest graphics
  settings, uncapped FPS, no vsync.
- The trainer must consume N times more samples; check its round stats keep up.
- Sanity-check the car still drives plausibly — if the engine cannot execute 100xN physics
  ticks/s it silently runs slower than requested (the speed probe plugin reports the achieved
  rate: `game=` vs real time). It logs that rate only while the speed is not 1x, for a minute after
  the speed was set, or while its window is open (`f3`, Plugins menu; closed until you open it).

Start at 2-4x, confirm clean, then push higher.

**Finding your maximum multiplier (do this once).** Three limits interact — the engine's
physics throughput, the game's render FPS (telemetry arrives once per rendered frame, so FPS
caps the sample rate), and the RL loop's own cost. Measure all three:

```powershell
# car on the track; telemetry + speed probe plugins loaded; no worker running
python canyon_port\speed_ladder.py                  # walks 1,2,4,6,8 and prints a verdict per rung
# then, at the multiplier it recommends:
python canyon_port\apply_speed_config.py N
python canyon_port\set_game_speed.py N
python canyon_port\measure_sample_rate.py           # real samples/s through the full env
```

`speed_ladder.py` reports, per rung: achieved vs requested speed, render FPS, the FPS needed
(20xN), and a verdict. `measure_sample_rate.py` then builds the actual environment and reports
achieved samples/s, step-duration percentiles, and the fraction of missed deadlines.
Rule of thumb: keep timeouts under ~2% of steps.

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
