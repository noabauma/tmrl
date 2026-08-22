# Resuming the Canyon training

Everything needed to continue is on disk. Nothing has to be re-recorded or re-derived.

## What is saved

| file | what it is |
|---|---|
| `C:\Users\Noah\TmrlData\checkpoints\SAC_canyon_line_t.tcpt` | **the run to resume** (255 MB: network weights, optimiser state, replay buffer) |
| `C:\Users\Noah\TmrlData\weights\SAC_canyon_line*.tmod` | the policy the worker runs |
| `C:\Users\Noah\TmrlData\reward\reward.pkl` | your recorded racing line, 2213 points at 0.1 m spacing — **do not re-record, it is correct** |
| `C:\Users\Noah\TmrlData\config\config.json` | the settings below |
| `canyon_port\plugin\` | both OpenPlanet plugins |

Where it got to: **~68% of episodes finishing the track** at its best block, over ~250 rounds
(~50k gradient updates). Progress was real but oscillating — see "why it was slow" below.

## To resume exactly where you left off

1. Start Maniaplanet, load **the same track** the reward line was recorded on, windowed.
2. `f3` → check **Developer** signature mode is on (it has reset itself after some restarts).
3. `f3` → Developer → load **TMRL grab data (Canyon/MP4)** and, if you want the clock/FPS
   readout, **TMRL speed probe**.
4. Verify the car actually drives before training — this has bitten us repeatedly:
   ```powershell
   python canyon_port\test_gamepad_drive.py
   ```
5. Three PowerShell windows in the repo, venv activated:
   ```powershell
   python -m tmrl --server
   python -m tmrl --trainer     # resumes SAC_canyon_line automatically
   python -m tmrl --worker
   ```
   Keep the game focused and hands off.

`RUN_NAME` in config.json is `SAC_canyon_line` — as long as that is unchanged, the trainer
picks up the checkpoint. **Change `RUN_NAME` to start fresh** instead of deleting anything.

## Current settings (stock tmrl, deliberately)

game speed 1x · control 20 Hz · `CONSTANT_PENALTY` 0.0 · `END_OF_TRACK` 100 ·
`BATCH_SIZE` 256 · `SLEEP_TIME_AT_RESET` 4.5 s

The only non-stock value is the reset wait: Canyon's post-respawn countdown measures
**3.1 s** (verified repeatedly), and tmrl's stock 1.5 s starts the episode while the car is
still immobilised. 4.5 s is the single most important Canyon-specific fix.

## Why it was slow, honestly

The 3060 does **~10.7 gradient updates/s** (93 ms each: 26 ms CPU batch assembly, 67 ms GPU).
The worker collects ~20 samples/s at 1x. That is an update-to-data ratio of **0.54**, where
tmrl's hyperparameters — including the deliberately low 1e-5/5e-5 learning rates — assume
**4.0**. The buffer fills ~7x faster than the intended pace, so the policy chases a shifting
data distribution with too few updates. That is the most likely cause of the oscillation
(24% → 64% → 12% → 68% finish rate) rather than steady improvement.

This was true from the first run; it is not caused by anything we changed.

## If you pick this up again, in order of value

1. **`BATCH_SIZE` 256 → 128.** Roughly doubles updates/s (both halves of the cost scale with
   batch size), taking the ratio to ~1.1. Cheapest real fix for the instability. Everything
   else stays stock.
2. **Upcoming-centerline observations.** The agent currently infers the track from a 64x64
   grayscale image. tmrl's own competition winner fed the next ~15 track points in car-frame
   coordinates, scoring 38.7 s in the FREESTYLE category (custom env, privileged data, may pause
   the sim) — not directly comparable to the 47.2 s LIDAR baseline in the official category, and
   the official VISION baseline has no published time at all. Linesight uses 40 points + 1 frame.
   We already compute the position along the centerline for the reward, so the data exists.
   **Note:** this needs care — `MemoryTMFull` stores observations component-by-component
   (`append_buffer` indexes, `get_transition` reconstructs, plus the sample compressor), and a
   wrong index there corrupts training data silently rather than crashing. That is what made
   the SideSpeed attempt fail; do it deliberately, not as a side change.
3. **A longer / more technical track.** Full throttle alone completes this one in ~10-12 s,
   so there is little for a racing line to improve on. Recording is reliable now.
4. **Game speed** — only after the above. It works (verified to 20x) but every acceleration
   bug we hit came from timing assumptions breaking. Re-introduce at 2-4x and verify.

## Hard-won Canyon facts (do not re-derive these)

- Post-respawn countdown: **3.1 s**. Episodes must not start before it elapses.
- **Give-up (pad B) does NOT clear the finish screen — only pad A does.**
- `RaceState` can stick in `BeforeStart` in a way *no* controller input clears; the game must
  be restarted. Happened once, cost an hour of dead training.
- Maniaplanet throttles rendering to **~43 FPS when unfocused** (~1900 focused). Fine at 1x
  (20 Hz needed) but it caps accelerated training, which then requires a focused window.
- The UI runs on `HumanTime`, which is **never** accelerated — menu waits must not be scaled
  by game speed. Game-time waits (countdowns) must be.
- Diagnostic signatures: return **exactly 0.0** with episode length **exactly 81** means the
  car never moved. Returns of ~1-2 with 81 steps mean it moved a little and stalled. A real
  finish is ~122.1 (22 progress + 100 bonus).

## Disk note

`TmrlData\checkpoints\` holds ~950 MB across four runs. `SAC_canyon_line_t.tcpt` is the one
worth keeping; `SAC_canyon_1`, `SAC_canyon_16x` and `SAC_canyon_fixed` are from earlier broken
or superseded runs and can be deleted if you want the space.
