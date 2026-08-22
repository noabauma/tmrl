# tmrl for Trackmania 2 Canyon

Train a self-driving AI in **Trackmania 2 Canyon** (Maniaplanet).

This is a port of [tmrl](https://github.com/trackmania-rl/tmrl) — an open-source reinforcement
learning framework for Trackmania — which upstream supports **Trackmania 2020 only**. This
version runs on Maniaplanet, so Canyon (and in principle Valley, Stadium and Lagoon) can be
used for RL.

The agent sees the game the way you do — a downscaled screenshot plus speed, gear and RPM —
and drives with a virtual controller. Nothing is read from the road geometry or the map file:
it learns to drive from pixels and a recorded reference lap.

**Status:** working. On a short custom Canyon track the agent goes from random flailing to
completing the track in roughly two thirds of attempts within a few hours on an RTX 3060.
It is not yet competitive with a decent human, and it does not drift. See
[What to expect](#what-to-expect).

---

## Table of contents

- [Why a port was needed](#why-a-port-was-needed)
- [What is different from upstream tmrl](#what-is-different-from-upstream-tmrl)
- [Extra capabilities this port adds](#extra-capabilities-this-port-adds)
- [Installation](#installation)
- [Recording a track](#recording-a-track)
- [Training](#training)
- [What to expect](#what-to-expect)
- [Troubleshooting](#troubleshooting)
- [Canyon quirks worth knowing](#canyon-quirks-worth-knowing)
- [Credits](#credits)

---

## Why a port was needed

tmrl talks to the game through four channels. Three of them are generic; one is not.

| channel | upstream tmrl | works on Canyon? |
|---|---|---|
| screen capture | Windows GDI, finds the window by title | yes, after a title change |
| control | virtual Xbox 360 pad (ViGEmBus) | yes, unchanged |
| episode resets | "give up" binding | mostly, see below |
| **telemetry** | **an OpenPlanet plugin written against TM2020's class model** | **no** |

That last one is the blocker. Speed, position, gear, RPM and the finish flag are not read
from pixels — they come from a small [OpenPlanet](https://openplanet.dev/) plugin inside the
game that streams them over a local socket. Upstream's plugin walks
`CTrackMania → CSmArenaClient → CSmArena → Players[0] → CSmScriptPlayer`. Those `CSm*` classes
are the **ShootMania-derived object model that TM2020 uses and Maniaplanet does not have**, so
the plugin cannot even compile against Maniaplanet, let alone run.

The good news is that OpenPlanet itself has a maintained **Maniaplanet 4** build, so the
plugin could be rewritten rather than the whole telemetry approach replaced.

## What is different from upstream tmrl

Everything below is a real incompatibility that had to be found and fixed. If you are
wondering "why not just run tmrl?", this is the answer.

**1. The telemetry plugin is rewritten for Maniaplanet.**
Vehicle physics (speed, position, inputs, gear, RPM) now come from the **VehicleState**
dependency plugin, which ships with OpenPlanet and supports Maniaplanet. Distance and race
state come from `CTrackManiaScriptPlayer`, Maniaplanet's equivalent of TM2020's
`CSmScriptPlayer`. The wire format is unchanged in spirit — a fixed-size float frame on
`127.0.0.1:9000` — so the Python side needed almost no changes.

**2. Finish detection works completely differently.**
TM2020 detects a finished run through a UI-sequence enum on `CGameTerminal`. Maniaplanet has
no such field at all. This port uses `CTrackManiaScriptPlayer.RaceState == Finished` instead.

**3. Give-up does not clear Canyon's finish screen.**
On TM2020, tmrl dismisses the end-of-race screen with blind button presses and pixel clicks.
On Canyon, pressing the give-up button on the result screen does **nothing** — the run stays
"finished" forever and the car never moves again. Only the **A button** clears it. Episode
resets therefore verify through telemetry that the run is actually live before starting, and
press A until it is.

**4. Canyon's countdown is longer than tmrl expects.**
After a respawn the car is immobilised for **~3.1 seconds** while the countdown runs. tmrl's
default wait is 1.5 s, so every episode would begin with the car frozen, make no progress, and
be killed by the no-progress timer — forever, with no error message. `SLEEP_TIME_AT_RESET` is
raised to 4.5 s here. **This single value is the difference between "it trains" and "it does
nothing", and it is the most important Canyon-specific change in the whole port.**

**5. The LIDAR environment does not work on Canyon.**
tmrl's fast LIDAR mode casts rays until it hits near-black pixels — a threshold tuned to
TM2020 Stadium's plain road with black borders. Canyon's rock and concrete have no such
borders. Use the vision environment (`TM20FULL`). This is why training is slower here than
tmrl's LIDAR demos: vision is inherently a harder learning problem.

**6. Window title and install paths.**
The game window is `ManiaPlanet`, not `Trackmania`, and OpenPlanet's folder is `Openplanet4`,
not `OpenplanetNext`.

**7. Screen capture is faster.**
Upstream recreated the Windows GDI objects on every single frame. They are now cached, which
takes capture from ~2.4 ms to ~0.3 ms per frame. This is a pure optimisation and would benefit
upstream too.

## Extra capabilities this port adds

Useful beyond the strict porting work:

**Game speed control.** The simulation can be run faster than real time — verified working up
to **20×**, with physics staying exact. As far as we could establish this did not previously
exist for Maniaplanet; TM2020 and TMNF have equivalents (TMInterface for TMNF) but nobody had
one here. It works by writing the engine's own time-scale field, located at runtime rather
than hardcoded, so it should survive game updates.

Read the caveats before getting excited: more game speed does **not** automatically mean
faster learning. See [What to expect](#what-to-expect).

**The pad works when the game is not focused.** Maniaplanet normally ignores controller input
unless its window has focus. The plugin flips the engine's own `IgnoreFocusForGamePads` switch,
so at 1× you can use your PC while training runs in the background.

**Diagnostics.** A speed-probe plugin showing the engine clocks, achieved speed multiplier and
frame rate live, plus scripts to test telemetry, controller input and capture independently.
When something breaks — and it will — these tell you *which* layer broke.

---

## Installation

You need Windows, a reasonably modern GPU, and about half an hour.

### 1. Python

Install **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/) with
"Add python.exe to PATH" ticked. (Developed on 3.14.)

```powershell
git clone <this repo> C:\tmrl-canyon
cd C:\tmrl-canyon
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
```

During install, `vgamepad` will launch the **ViGEmBus** driver installer — accept the UAC
prompt. That driver is what lets Python present a virtual Xbox controller to the game.

For GPU training (strongly recommended — CPU is ~6× slower):

```powershell
pip install torch --index-url https://download.pytorch.org/whl/cu128 --force-reinstall
```

### 2. OpenPlanet for Maniaplanet

Download the **Maniaplanet 4** build from **<https://openplanet.dev/download/v4>**.

> Careful: the main download page also offers a Trackmania 2020 build. You need the
> Maniaplanet one, at the `/v4` link.

Launch Canyon once so OpenPlanet creates `C:\Users\<you>\Openplanet4`.

### 3. Enable Developer mode

In game, press `f3` → **Settings** → set the plugin signature mode to **Developer**.

This is required because the telemetry plugin is a local, unsigned script. It has reset itself
after some game updates — if training suddenly stops working, check this first.

### 4. Install the plugin

```powershell
python canyon_port\install_plugin.py
```

Then in game: `f3` → **Developer** → **Load plugin** → *TMRL grab data (Canyon/MP4)*.

The OpenPlanet log should show:

```
TMRL: IgnoreFocusForGamePads = true
TMRL: game-speed field found at offset 0x...
Waiting for incoming connection...
```

### 5. Set up tmrl's data folder

```powershell
python -c "import tmrl"                          # creates TmrlData
python canyon_port\apply_canyon_config.py        # Canyon settings
```

### 6. Verify before you train

Do not skip this. Each script checks one layer, so a failure tells you exactly what is wrong.

```powershell
python canyon_port\test_telemetry.py       # drive manually: values should move, Finish flips at the line
python canyon_port\test_gamepad_drive.py   # the car should drive itself for ~2.5 s, then respawn
python -m tmrl --check-environment         # full env: capture + telemetry + resets
```

---

## Recording a track

The agent is rewarded for progress along **a lap you drive yourself**. One reference lap per
track, stored as `TmrlData\reward\reward.pkl`.

1. Load your track, close all menus.
2. `f3` to hide the OpenPlanet overlay — otherwise it is baked into every frame the agent sees.
3. Run `python -m tmrl --record-reward`
4. Press the give-up key to respawn, then **drive one clean lap to the finish**.

Recording stops automatically at the finish line and resamples your path to points 10 cm apart.
Drive the line you want the AI to learn — smooth and centred beats fast. If you make a mess of
it, just respawn; the recorder discards the attempt and starts over.

**Pick a short track to begin with.** A 20–30 second lap gives far more attempts per hour than
a full-length one, and the agent needs thousands of attempts.

## Training

Three processes, in three PowerShell windows, from the repo with the venv active:

```powershell
python -m tmrl --server     # coordinates the other two
python -m tmrl --trainer    # learns on the GPU
python -m tmrl --worker     # drives the game
```

Then: game **windowed**, on the recorded track, overlay hidden with `f3`, and **hands off**.

The worker takes over your car. Early on it will look completely hopeless — that is normal.

**Stopping:** Ctrl+C in each window. If you started them detached, kill them explicitly —
orphaned processes hold the network ports and block the next run:

```powershell
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Where-Object { $_.CommandLine -match 'tmrl|multiprocessing' } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

**Resuming:** the same three commands. The trainer reloads its checkpoint automatically as
long as `RUN_NAME` in `TmrlData\config\config.json` is unchanged. Change `RUN_NAME` to start a
fresh experiment rather than deleting anything.

### Reading the output

The trainer prints a block of statistics each round. Two lines matter:

- **`return_train`** — the episode's score. Progress along your recorded lap is worth ~22 for a
  full lap of a 220 m track; finishing adds a flat **+100**. So **anything above ~100 means the
  agent completed the track.**
- **`episode_length_train`** — steps in the episode, 20 per second of game time.

Useful signatures:

| what you see | what it means |
|---|---|
| return ~122, long episodes | finishing — this is the goal |
| return 1–20, varying lengths | driving, not finishing yet — normal early on |
| return **exactly 0.0**, length **exactly 81**, every time | **the car is not moving at all** — something is wrong, see troubleshooting |

### Optional: accelerated training

```powershell
python canyon_port\apply_speed_config.py 4     # rescales tmrl's timings
python canyon_port\set_game_speed.py 4         # sets the engine multiplier
```

Both commands must match. Run both with `1` to go back.

Two things to understand before using this:

- **The game must stay focused.** Maniaplanet throttles rendering to ~43 FPS in the
  background (vs ~1900 focused), and the telemetry plugin emits one frame per rendered frame,
  which caps the sample rate. Fine at 1×; fatal above ~2×.
- **It speeds up data collection, not learning.** See below.

---

## What to expect

Honest expectations, from an actual run on an RTX 3060 with a ~220 m Canyon track:

- **First hour:** random flailing, occasional accidental finishes.
- **A few hours:** finishing 30–70% of attempts, oscillating rather than climbing smoothly.
- **Not achieved:** a clean racing line, competitive lap times, or drifting.

**Learning is GPU-bound, and this is the main limitation.** The trainer manages roughly 10–11
gradient updates per second, while the worker collects ~20 samples per second at 1×. tmrl's
hyperparameters assume every sample is replayed about **4 times**; here each is replayed about
**0.5 times**. The buffer fills far faster than the algorithm was tuned for, which produces
oscillation — real progress punctuated by partial collapses — rather than a steady climb.

This is why raw game speed is not the win it appears to be: collecting data 16× faster while
the trainer stays at ~10 updates/s just widens that gap. Accelerated collection helps if you
also make training faster, not on its own.

Things that would plausibly help, roughly in order:

1. **A faster trainer** — halving `BATCH_SIZE` to 128 roughly doubles updates/s.
2. **Better observations** — feeding the *upcoming* track centreline as numbers, instead of
   making the agent infer everything from a 64×64 grayscale image. tmrl's own competition
   winner did this. Worth being precise about the numbers: on tmrl's benchmark track a good
   human is ~32 s; tmrl's LIDAR baseline runs 47.2 s; and the best community entry, 38.7 s,
   came from the *freestyle* category using a custom environment fed privileged game data.
   tmrl's own vision baseline — the configuration this port uses — has **no published lap
   time**, and no one has submitted a vision entry at all. Vision is the open problem here.
3. **A better GPU.** tmrl's authors quote roughly two days on an RTX 3080 for the vision
   environment.

---

## Troubleshooting

**The car does not move at all** (`return 0.0`, `episode_length 81`, every episode)

Work down this list:

1. Is the run *live*? Check telemetry — if `Finish` is 1, the car is parked on the result
   screen. Press **A** (not give-up) to clear it.
2. Is `SLEEP_TIME_AT_RESET` at least 4.5? Lower values start the episode during the countdown.
3. Is the car off the map? `PosY` near 0 with gear 0 means it fell off — respawn.
4. Rarely, `RaceState` sticks in `BeforeStart` and **no input clears it**. Restart the game.

**Plugin will not load** — "not suitable for the current signature mode": Developer mode is
off. `f3` → Settings.

**`OpenPlanet stopped sending data`** — the plugin is not loaded, or something else is already
connected to port 9000 (the telemetry socket takes one client at a time; close
`test_telemetry.py` before training).

**Worker drives but the car ignores it** — the game window lost focus, or the run is finished.

**`CannotListenError ... 55555`** — orphaned processes from a previous run; kill them.

**Captured frames show the OpenPlanet overlay** — press `f3` to hide it. Otherwise it is part
of every image the agent learns from.

## Canyon quirks worth knowing

Things that cost real debugging time, recorded so you do not repeat them:

- **The countdown after a respawn is ~3.1 seconds.** Episodes must not start before it ends.
- **Give-up does not clear the finish screen — only the A button does.**
- **Maniaplanet renders at ~43 FPS when unfocused**, ~1900 focused. No setting disables this.
- **The UI runs on real time even when the simulation is accelerated.** Menu timings must
  never be scaled by the game-speed multiplier; countdown timings must.
- **`RaceState` can wedge in `BeforeStart`** such that no controller input recovers it. Only a
  game restart fixes it.
- **Solo campaign is "always official" in Maniaplanet 4** — train on local custom tracks, not
  campaign maps, so nothing touches online leaderboards. Developer signature mode already
  disables leaderboards, and the game accepts an `/offline` launch switch if you want certainty.

## Credits

- **[tmrl](https://github.com/trackmania-rl/tmrl)** by Yann Bouteiller and Edouard Geze — the
  framework this is built on. All the RL machinery (SAC, the distributed
  server/trainer/worker design, the real-time gym interface) is theirs.
- **[OpenPlanet](https://openplanet.dev/)** by codecat, and the bundled **VehicleState**
  plugin, without which there would be no telemetry.
- **Nadeo** for Trackmania 2.

This port is only the Maniaplanet-specific layer: the rewritten plugin, the reset handling,
the engine time-scale control, and the tooling to debug it.

Bug reports and improvements welcome — especially from anyone who gets the agent to drift.
