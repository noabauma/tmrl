# Speeding up training on Canyon — findings and plan

The bottleneck: the game runs in real time → ~20 samples/s. Linesight gets 80x on
TrackMania Nations Forever purely because **TMInterface** can accelerate/pause/rewind that
game; no such tool exists for Maniaplanet. So there are three independent avenues, listed
by expected value. Nothing here is needed for correctness — training already works.

---

## Avenue 1 — Engine time scale: **CONFIRMED WORKING** ✅

**Result (2026-08-01):** the Maniaplanet simulation speed is fully controllable from an
OpenPlanet plugin. Measured: writing the time-scale field produced
`game=3.884 sim=3.884 human=1.000` — the physics and game clocks advance 3.88x faster than
real time while the UI clock stays real. This is the Maniaplanet equivalent of TMInterface's
`set_speed`, which as far as the research could establish did not previously exist.

**How it was found.** Reflection reports offset `0xffff` for `SimulationRelativeSpeed` — the
sentinel for "accessor-backed, not a plain struct field" — so `GetMember().Offset` is unusable
(writing there is a wild write ~65 KB past a 288-byte object; an early version of the probe did
exactly that, which is why it appeared to do nothing). The offset is instead found empirically:
for each 4-byte slot in the object whose float matches what the property getter reports, write
a probe value and ask the getter again; the slot that echoes it is the field. On this build it
is **offset `0xdc`** — but the search runs at plugin load, so nothing is hardcoded.

**Now built into the telemetry plugin (v0.3.0)** — no separate probe needed at training time.
It finds the offset on load, polls `TmrlData/speed_control.txt`, and re-applies the multiplier
every frame. Drive it from Python with `canyon_port/set_game_speed.py`.

### MEASURED RESULTS (2026-08-01) — 11x faster training

| N | overall samples/s | median step | timeouts | vs 20/s baseline |
|---|---|---|---|---|
| 1 (before) | 20 | 50 ms | 0% | 1.0x |
| 8 | 112.6 | 6.1 ms | 0% | 5.6x |
| 12 | 162.4 | 4.15 ms | 0.1% | 8.1x |
| **16** | **214-222** | **3.06 ms** (target 3.125) | 0.7% | **~11x** |
| 20 | 211 (regressed) | — | 10% | — |

**Chosen: 16x.** During episodes the median step matches the target exactly, i.e. the agent
still gets its designed 20 Hz in *game* time (327 Hz wall / 16). At 20x the loop can no longer
hold 400 Hz and throughput *falls*.

What each limit turned out to be:
* **Engine** — not a limit. Achieved exactly the requested multiplier at every rung tested,
  through 20.00x, i.e. it sustains 2000 physics ticks/s.
* **Render FPS** — ~1900 FPS when the game is focused. Was the binding limit at first, at ~43
  FPS, because **Maniaplanet throttles rendering to ~43 FPS whenever its window is not the
  foreground window**. No engine setting to disable this was found, so:
  **accelerated training requires the game window to stay focused.** (At 1x you can still use
  the PC while training, thanks to IgnoreFocusForGamePads — see Avenue 2.)
* **RL loop** — the real limit, saturating around 240-330 Hz wall clock.

Two fixes were needed beyond the raw multiplier, both worth ~50-70% throughput each:
1. `screenshot()` re-created the GDI objects every frame (2.4 ms -> 0.32 ms at 256x128).
2. Episode-end and reset waits are wall-clock sleeps for *game* events, so they must be
   divided by the multiplier or they dominate: `SLEEP_TIME_AT_RESET`, the finish-screen and
   respawn waits in `tm_gym_interfaces.py`, and the 0.1 s gamepad button-holds in
   `control_gamepad.py`. All now scale via the new `ENV.GAME_SPEED` config key
   (`apply_speed_config.py` writes it). This alone took 12x from 67 -> 113 samples/s.

### The governing equation

> **speedup = achievable wall-clock control rate ÷ 20 Hz.**

The multiplier alone adds no samples — it lets you raise the wall-clock control rate without
coarsening the agent's game-time decision interval. So at Nx you MUST also set
`time_step_duration = 0.05/N` (and `start_obs_capture`, and `SLEEP_TIME_AT_RESET`), which is
what `canyon_port/apply_speed_config.py N` does.

### Measured per-step budget on this machine (256x128 window)

| stage | cost |
|---|---|
| capture (`screenshot()`, GDI objects now cached — was ~2.4 ms) | **0.317 ms** |
| resize + grayscale | **0.120 ms** |
| policy inference (CPU; GPU is *slower* here — call overhead dominates a tiny CNN) | **0.97 ms** |
| **total** | **~1.4 ms → ~700 Hz in principle** |

So the Python loop is not the binding constraint at N=4 (needs 80 Hz) or even N=8 (160 Hz).
The real limits to verify empirically are (a) the game's **render FPS** must exceed the sample
rate or you capture duplicate frames — and the telemetry plugin yields once per rendered frame,
so it caps telemetry too; (b) the engine must actually execute 100xN physics ticks/s (the probe
reported 3.884 achieved for a 3.88 request, so it kept up there); (c) tmrl must ingest N times
more samples — watch `Time-step timed out` warnings and the trainer's update ratio.

Keep `CUDA_INFERENCE: false` (measured faster than CUDA for this network).

### Old notes (superseded by the result above)


**The lead.** Maniaplanet's own API, dumped by OpenPlanet to
`C:\Users\Noah\Openplanet4\Openplanet4.json` (build 2019-11-19), contains:

```
MwFoundations::CMwCmdBufferCore   (id 1020000, size 288)
    IsEnabled, ComputerTime, HumanTime, GameTime, SimulationTime,
    SimulationRelativeSpeed (float),  PeriodEstimated, DeltaSmoothed,
    PeriodSmoothing, DeltaSmoothing, IsLagForbidden
```

`SimulationRelativeSpeed` looks exactly like an engine time-scale — i.e. potentially the
same lever TMInterface's `set_speed` pulls on TMNF. It is flagged const (`"c":1`) in the
reflection API, but that only blocks the *scripting* setter.

**Why this is actionable:** OpenPlanet's Maniaplanet build ships a full in-process
reverse-engineering toolkit (152 functions in `Dev::`), confirmed present in
`OpenplanetCore.json`:

| API | Use |
|---|---|
| `Dev::SetOffset(nod, offset, float)` | write any field, const flag or not |
| `Reflection::GetType("X").GetMember("Y").Offset` | get the byte offset at runtime — no hardcoded offsets |
| `Dev::FindPattern`, `Dev::Patch`, `Dev::Read/Write` | signature scanning + byte patching |
| `Dev::Hook(ptr, padding, func, ...)`, `Dev::InterceptProc` | hook game code with AngelScript callbacks |
| `Dev::BaseAddress / BaseAddressEnd` | module bounds |

Requires **Developer signature mode** (already enabled).

**Independent corroboration that this is the right lever.** Published TMNF
reverse-engineering names the per-tick execution path as `CTrackManiaRace::InputRace`
dispatched via **`CMwCmdBuffer::Run`** each 10 ms tick
([trackmania.wiki Position-Dependent Determinism](https://www.trackmania.wiki/wiki/Position-Dependent_Determinism)).
That is the same engine class family as `CMwCmdBufferCore`, the class our dump shows holding
`SimulationRelativeSpeed` plus all four clocks. TMInterface is a closed-source injected DLL
and never published its patch point, but its documented behaviour pins the mechanism down:
speed applies to live physics, and at very high multipliers "the game will intentionally
stop reading input state at each tick"
([TMI variables](https://donadigo.com/tminterface/variables)) — i.e. the engine natively
runs multiple fixed 10 ms ticks per outer iteration when its clock says more time elapsed,
with a built-in catch-up shortcut. So TMI almost certainly **scales the engine time source**
feeding exactly this kind of tick loop. Our field is the Maniaplanet-side equivalent.

**How Linesight's "pause" really works (and why it matters here).** There is no pause API in
TMInterface either. Its plugin blocks *inside* the per-tick `OnRunStep` callback until Python
replies — the engine is frozen mid-tick for the duration of inference. Blocking the callback
*is* the pause. That means true lockstep on Maniaplanet needs a per-tick hook, and OpenPlanet
already ships the primitive (`Dev::Hook` at an address from `Dev::FindPattern`, or
`Dev::InterceptProc(class, proc, cb)` by name).
`CMwCmdBuffer::Run` is **not** a reflected procedure in our dump, so `InterceptProc` cannot
grab it by name. But two reflected, zero-arg procedures are name-addressable candidates worth
probing for call rate and effect: `Game::CGameApp.HeavyUpdate` and
`System::CSystemEngine.SynchUpdate`. If either is per-tick and blocking it freezes physics,
that is Linesight-grade lockstep without any binary reversing.

**The object is directly reachable — no scanning needed.** Openplanet 1.29.0 added the global
`CMwCmdBufferCore@ GetCmdBufferCore()` and the MP4 build is 1.29.5, so it is available today
(verified present in the local `OpenplanetCore.json`). And donadigo's own reverse-engineering
writeup ([donadigo.com/tmx1](https://donadigo.com/tmx1)) states that **`CMwCmdBufferCore::Run`
is called repeatedly from `CGbxApp::GameLoop`**, with `CTrackManiaRace::InputRace` and
`CHmsZoneDynamic::PhysicsStep2` running in buffers at 100/s — the simulation tick rate. So
this class is *the tick driver*, and we hold a handle to it.

**Probe plugin:** `plugin/TMRL_SpeedProbe/` (installed alongside the telemetry plugin).
It (a) prints every `CMwCmdBufferCore` member with its runtime byte offset, (b) gets the live
object via `GetCmdBufferCore()`, (c) reports all four clocks once per second as rates relative
to `ComputerTime` — which reveals which clock is the driver and which are derived, *before*
writing anything — (d) on request writes a multiplier into `SimulationRelativeSpeed` every
frame via `Dev::SetOffset` (bypasses the const flag; re-applied in case the engine recomputes
it), and (e) offers a secondary experiment on `PeriodEstimated`/`DeltaSmoothed`, which are
writable from plain AngelScript with no `Dev::` at all.

**How to test** (game running, on a track):
1. `f3` → Developer → (Re)load plugin → *TMRL speed probe*.
2. Read the OpenPlanet log: does it find the clock, and what are the rates at 1x?
3. Open its window (`f3` menu → TMRL speed probe), set multiplier 2.0, press **Apply**.
4. Watch: does the car/world visibly run fast? Does `game/real` rate rise above 1.0?

**Possible outcomes:** (a) it works → we then need the control loop to keep up (see the
ceiling note below); (b) the field is an *output* (measured speed, for the lag logic
implied by `IsLagForbidden`/`PeriodSmoothing`) and writing does nothing → fall back to
`Dev::FindPattern`/`Dev::Hook` on the timing code, which is real reverse-engineering work;
(c) the instance isn't reachable from the app object → extend the scan or hook instead.
Risk: a bad write can crash the game. Nothing persists; restart and unload.

**Hard ceiling regardless:** at Nx game speed with a wall-clock-fixed 20 Hz control loop,
the agent acts N times less often *per game-second*. To actually benefit, capture +
inference must also run Nx faster (or the game must be pausable, which is what makes
TMInterface's lockstep so much better than a plain speedhack). Expect a realistic
multiplier of ~2-4x, not 80x — unless `Dev::Hook` can implement true pause-per-step.

## Avenue 1b — Time-source speedhack (most likely to actually work)

If writing `SimulationRelativeSpeed` does nothing, scale what the OS clock returns instead —
what Cheat Engine's speedhack does. Evidence this is viable, from the **installed binary**
(`C:\Program Files (x86)\ManiaPlanet\ManiaPlanet.exe`, x64, 2019-11-19):

- It statically imports `QueryPerformanceCounter`, `QueryPerformanceFrequency`, `GetTickCount`,
  `GetTickCount64`, `timeGetTime`, `timeBeginPeriod` — all hookable.
- Its strings show the TMNF architecture verbatim: `CGbxApp::Init1/2`, `CMwCmdBuffer`,
  `CMwCmdBufferCore`, **`CMwCmdBufferCore Paused`**, and buffers in execution order
  `System_Time`, `Inputs_Before`, `GamePhysics`, `Update_MainLoop`, `GamePhysics_Late`,
  `Inputs (Physics)`, `StartPhysicsFrame (Physics)`, `ScenePhysics (Physics)`,
  `HmsComputeNextState (Physics)`, `CoreCmd_Simulation`, plus `PhysicsStep_TM`,
  `NSceneDyna::PhysicsStep`. A dedicated `System_Time` step at the head is consistent with
  "sample the OS clock once, then run N fixed 10 ms ticks".
- **Physics is a fixed, deterministic 100 Hz tick**, so more ticks per wall-second is
  physically identical to real-time play — no dt corruption. Proof it must be deterministic:
  the binary ships a replay *re-simulation validator* (`/validation` switch, strings
  `Starting validation of`, `BadSimu replay:`, `Wrong Simu : %3d%%`, `ValidateLog.txt`).
- Prior art in exactly our situation: [thebear132/TrackMania-NF-AI](https://github.com/thebear132/TrackMania-NF-AI)
  trains RL with "CheatEngine speedhack til 10x game speed" — and tells you to change the
  control period from 500 ms to 50 ms at the same time, which is the whole trick (below).

**Tooling with a Python-drivable interface** (note: your Openplanet is x64-only, so the game
must be the x64 exe — this rules out 32-bit-only speedhack tools):
[Nordgaren/SpeedhackWithExports](https://github.com/Nordgaren/SpeedhackWithExports) (inline
hooks, exports `SetSpeed`, inject with `pymem`) or Cheat Engine +
`speedhack_setSpeed()` over a CE-Lua named pipe. CE hooks
`ntdll.RtlQueryPerformanceCounter`/`timeGetTime`/`GetTickCount(64)`. For "pause", use
**0.01–0.05, not exactly 0.0** (0.0 hangs engines that busy-wait or divide by dt).

**THE KEY INSIGHT — and the honest ceiling.** A speedhack adds no samples by itself; it lets
you raise the *wall-clock* control rate without coarsening the agent's *game-time* decision
interval. So at multiplier N you must set `time_step_duration = 0.05 / N` (N=2 → 40 Hz,
N=4 → 80 Hz, N=8 → 160 Hz) — otherwise the agent just decides less often per game-second
(at 4x with an unchanged 20 Hz you'd act every 0.2 s of game time ≈ 6 m of track at 30 m/s,
far too coarse, and it silently rescales the discount horizon too). Therefore:

> **speedup N = achievable wall-clock control rate / 20.  N is bounded by our capture +
> inference loop, not by the speedhack.**

Realistic budget as written: ~4–10 ms per step → **N ≈ 2–4 with no code changes**, ~6–8 with
an optimised capture path. The biggest single win: `window.py:38-62` recreates the hwnd/DC/
bitmap on *every* frame (`FindWindow` + `GetWindowDC` + `CreateCompatibleDC` + ...) — caching
those across calls should get capture under 1 ms. Also set `CUDA_INFERENCE: true` at high
rates, uncap in-game FPS (you need render FPS ≳ 2x the sample rate or you capture duplicate
frames), and **divide `SLEEP_TIME_AT_RESET` by N** (it's a wall-clock sleep waiting on a
game-time countdown). Our reward is purely spatial, so it needs no rescaling.

Anti-cheat is a non-issue for our use: the binary's anti-cheat is entirely server-side
(`AntiCheatServerUrl`, `UploadAntiCheatReplay`, XMLRPC `Anticheat.SendResult`) — no scanner,
no kernel driver. Historically TM2 enforcement was manual replay review. We train on a local
custom track via Local Play, which is outside the submission path; Openplanet's Developer mode
already disables leaderboards; and the binary accepts a **`/offline`** switch to make it
airtight. (Note the campaign runs "always official" since MP4, so don't train on campaign
tracks while signed in.)

**Validation order:** (1) attach CE at 2x and check the in-game race timer against a
stopwatch — if it doesn't double, the loop may use `GetSystemTimeAsFileTime`, which CE does
*not* hook; (2) measure achieved speed with our own telemetry (`Distance` vs wall time);
(3) prove physics integrity by saving a replay driven at Nx and running
`ManiaPlanet.exe /validation` over it — a clean `ValidateLog.txt` is strong proof the
accelerated run is physically identical; (4) profile capture (`window.py` already ships
`profile_screenshot()`) before raising the rate.

## Avenue 2 — Parallel game instances, and a big usability win

**Found: an official off-switch for the focus requirement.** `Input::CInputPort` has a
**writable** `bool IgnoreFocusForGamePads` (verified in this build's dump; reachable as
`GetApp().InputPort`). Maniaplanet reads pads via DirectInput8 and gates on focus by default —
this member turns that gating off. Consequences, in order of value:

1. **Training would no longer need the game focused** — you could use the PC while the agent
   trains. This alone is worth the test, independent of parallelism.
2. It is the **prerequisite** for parallel instances (only one window can be focused).

Already wired into the telemetry plugin (**v0.2.0**): it sets the flag on load, reads it back,
and falls back to `Dev::SetOffset` if the plain write doesn't stick. **Test:** reload the
plugin, check the log line, then unfocus the game and run
`python canyon_port\test_gamepad_drive.py` — if the car drives while you're in another window,
it works.

Second gate: does `BitBlt` capture background windows? Run
`canyon_port\test_capture_unfocused.py` (game open, on a track, unfocused).

If both pass, parallel instances become real work but not research. Maniaplanet has **no
single-instance mutex** reported, and the client supports full per-instance isolation via
documented flags — `/userdir=`, `/profile=`, `/config=`, `/silent`, `/offline`
([official flags doc](https://github.com/maniaplanet/documentation/blob/master/02.client/05.command-line-flags/docs.md)).
Local Play works fully offline. Remaining unknown: binding each instance to only *its* virtual
pad (the engine can do per-device routing — split-screen proves it — but per-instance solo
binding is untested). Engine is ~single-threaded, so budget ≈ one CPU core per instance.

tmrl-side changes (all known, mostly small; audit done):
- `config_constants.py:19` — honour a `TMRL_DATA` env var so each worker gets its own
  `config.json` (hence own `LOCAL_PORT_WORKER`, weights path). Highest leverage, trivial.
- Plugin — scan ports 9000..9007 for the first free one and log it.
- `tm_gym_interfaces.py` — interface kwargs `telemetry_port`, `window_index`/`game_pid`,
  `window_x/y`, settable per worker via the existing `-d '{"interface_kwargs": {...}}'`.
- `window.py` — resolve the hwnd **once** via `EnumWindows` (by index or pid); today three
  independent `FindWindow` calls can return different windows.
- `networking.py` — per-worker `LOCAL_PORT_WORKER` (upstream explicitly warns) and per-worker
  weights filename, else two workers tear `<RUN_NAME>.tmod`.
- Keyboard mode can never work in parallel (`SendInput` is global) — gamepad only.

## Avenue 3 — Learn more per sample (works today, no unknowns)

Ranked by expected value:

1. **Feed the upcoming centerline into the observation.** Strongest evidence available:
   tmrl's freestyle-category winner (38.7 s with a custom privileged-data env; the 47.2 s
   figure is the LIDAR baseline, and the vision baseline has no published time,
   trackmania-rl/tmrl discussions/37) used "Sophy-style" features — the next ~15 track
   points in car-frame coordinates plus speed/gear/rpm. Linesight uses the next **40**
   centerline points (`n_zone_centers_in_inputs = 40`) and only ONE camera frame. We
   already compute `cur_idx` on a 0.1 m centerline in `compute_reward.py`, so the data is
   in hand — this is an interface change, not new infrastructure.
2. **Raise the update-to-data throttle.** `MAX_TRAINING_STEPS_PER_ENVIRONMENT_STEP: 4.0`
   caps the trainer at 80 updates/s; if the 3060 idles, raise it (try 8) and watch critic
   loss for divergence. Lower `UPDATE_MODEL_INTERVAL` (200 → ~100) so the worker isn't
   acting on stale weights. Keep tmrl's deliberately low LRs (1e-5/5e-5).
3. **n-step returns (n=3)** — Linesight uses it; small change to tmrl's memory/agent.
4. **REDQ** — tmrl *does* ship `REDQSACAgent` (`custom_algorithms.py:299`) with the paper's
   N/M/UTD knobs, and REDQ is designed to make high UTD stable. **Blocker:** it's wired
   only to an MLP, and `config_objects.py:38` asserts `ALG_NAME == "SAC"` for vision envs.
   Using it with TM20FULL means writing a CNN ensemble critic (shared conv trunk, N=5).
5. Cheap experiments: `IMG_HIST_LEN: 4 → 2`; make sure `SLEEP_TIME_AT_RESET: 1.5` isn't
   eating the sample budget on short episodes.

Calibration from the tmrl authors (`readme/get_started.md:197`): on an RTX 3080, ~5 hours
for the car to take a turn properly in the LIDAR env, "more like 2 days" in the raw-images
env. So our vision setup is inherently a multi-day proposition — which is exactly why
avenues 1-3 matter.

---

## Effort tiers for engine-level control (from the TMInterface research)

| Tier | What | Effort | Notes |
|---|---|---|---|
| 1 | Write `SimulationRelativeSpeed` (probe plugin), or a generic time-source speedhack on `QueryPerformanceCounter`/`timeGetTime` | ~an hour to test | Deterministic if the engine keeps its fixed tick; watch for the input-polling skip TMNF shows at extreme multipliers |
| 2 | Per-tick hook + block during inference = true lockstep | days to ~2 weeks | Needs the Maniaplanet analogue of `CMwCmdBuffer::Run`; try the reflected `HeavyUpdate`/`SynchUpdate` procs first, else `Dev::FindPattern` + `Dev::Hook`. This is where most of Linesight's throughput comes from |
| 3 | Save states / rewind | weeks-months | TMI hand-mapped scattered physics buffers and still restores via native game functions. **Not a prerequisite** — Linesight's rewind is an optimisation; fast resets suffice |

Maniaplanet is a better target than TM2020 for this: offline-capable, effectively frozen
(so offsets stay valid), single-player, and OpenPlanet already runs inside it with full
class reflection. For reference, the only TM2020 "TAS tool"
([Polybagel/TM2020-TAS](https://github.com/Polybagel/TM2020-TAS)) does offline replay
splicing only — no speed, no pause, no save states — and TM2/Maniaplanet doesn't appear in
the TAS scene at all. Nobody has done this here; there is no shortcut to copy.

**Escape hatch worth naming:** if Canyon specifically is not the point, TMNF + TMInterface +
Linesight is a fully open-source, working, 80x-capable stack today. Porting the *goal* to
TMNF costs far less than reverse-engineering Maniaplanet. Choosing Canyon means accepting
either real-time collection or Tier-2 work.

**Scope note:** all of this is for offline solo play on this machine, which is what the
telemetry/plugin setup already assumes. The plugin (v0.6.0+) refuses slow motion unless the game
is offline. Don't run a modified-speed client against online servers or leaderboards — note
TMNF's own community shipped an anti-cheat specifically to detect game-speed manipulation in
ranked contexts.
