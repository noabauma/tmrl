// TMRL speed probe — live game-speed monitor and control panel.
//
// WHAT CHANGED (v0.3.0): this plugin no longer writes engine memory.
// Earlier it wrote CMwCmdBufferCore::SimulationRelativeSpeed directly, and so does the
// telemetry plugin (TMRL_GrabData_Canyon v0.3.0+). Two writers fought every frame: this one
// polled the shared control file, saw 1.0, and pinned the speed back to 1x a second after you
// moved the slider. Now there is exactly ONE writer of the engine field (the telemetry
// plugin), and this plugin only:
//   * READS the four engine clocks and reports the achieved speed, and
//   * WRITES the requested multiplier into the shared control file, which the telemetry
//     plugin picks up. Identical mechanism to canyon_port/set_game_speed.py, just with a UI.
//
// So the telemetry plugin must be loaded for the buttons here to have any effect. It refuses
// slow motion (below 1x) unless the game is offline.
//
// Reading the display:
//   game / sim  = how fast the physics and game clocks advance per real second (1.0 = real time)
//   human       = the UI clock; stays 1.0 even when the simulation is accelerated
//   engine field= SimulationRelativeSpeed as the engine currently reports it
//
// Reminder: raising the multiplier alone does NOT give more RL samples. tmrl's wall-clock
// timings must be divided by N too — use canyon_port/apply_speed_config.py N.

const string SPEED_FILE = "C:/Users/Noah/TmrlData/speed_control.txt";

float g_request = 1.0f;      // what we ask for (written to the control file)

// Closed until you open it in the Plugins menu, and then remembered. A window costs some time at
// every frame.
[Setting category="General" name="Show the window"]
bool  g_windowOpen = false;

uint  g_pComputer = 0, g_pHuman = 0, g_pGame = 0, g_pSim = 0;
float g_rGame = 0.0f, g_rSim = 0.0f, g_rHuman = 0.0f;
float g_engineField = -1.0f;
string g_status = "starting";
uint  g_lastLog = 0;
int64 g_fileTime = -1;       // when the control file was written
uint64 g_logUntil = 0;

// The log is for scripts and for training. While you just play at normal speed it would only fill
// up. A script writes the control file before it measures, also when it asks for 1x.
bool ShouldLog()
{
	int64 written = IO::FileExists(SPEED_FILE) ? IO::FileModifiedTime(SPEED_FILE) : 0;
	if (written != g_fileTime) {
		if (g_fileTime >= 0) g_logUntil = Time::Now + 60000;
		g_fileTime = written;
	}
	return g_windowOpen || Time::Now < g_logUntil || g_engineField < 0.99f || g_engineField > 1.01f;
}

void WriteRequest(float v)
{
	IO::File f;
	f.Open(SPEED_FILE, IO::FileMode::Write);
	f.Write("" + v);
	f.Close();
	g_request = v;
	print("TMRL_SpeedProbe: requested " + Text::Format("%.2f", v)
	      + "x (via control file; the telemetry plugin applies it)");
}

void SampleClocks()
{
	auto core = GetCmdBufferCore();
	if (core is null) { g_status = "GetCmdBufferCore() null"; return; }

	uint computer = core.ComputerTime;
	uint human    = core.HumanTime;
	uint game     = core.GameTime;
	uint sim      = core.SimulationTime;
	g_engineField = core.SimulationRelativeSpeed;

	if (g_pComputer != 0 && computer > g_pComputer) {
		float dc = float(computer - g_pComputer);
		g_rGame  = float(game  - g_pGame)  / dc;
		g_rSim   = float(sim   - g_pSim)   / dc;
		g_rHuman = float(human - g_pHuman) / dc;
		g_status = "ok";
		// Logged so scripts can read the ACHIEVED rate (canyon_port/speed_ladder.py parses this).
		if (Time::Now - g_lastLog > 900) {
			g_lastLog = Time::Now;
			if (!ShouldLog()) { StoreClocks(computer, human, game, sim); return; }
			auto vp = Viewport();
			print("TMRL_SpeedProbe: achieved game=" + Text::Format("%.3f", g_rGame)
			      + " sim=" + Text::Format("%.3f", g_rSim)
			      + " human=" + Text::Format("%.3f", g_rHuman)
			      + " engine=" + Text::Format("%.3f", g_engineField)
			      + " fps=" + (vp is null ? "?" : Text::Format("%.0f", vp.AverageFps)));
		}
	}
	StoreClocks(computer, human, game, sim);
}

void StoreClocks(uint computer, uint human, uint game, uint sim)
{
	g_pComputer = computer; g_pHuman = human; g_pGame = game; g_pSim = sim;
}

// ---------------------------------------------------------------- FPS controls
//
// The telemetry plugin emits one frame per RENDERED frame, so the game's FPS is a hard ceiling
// on the RL sample rate: at multiplier N you need FPS > 20*N. Measured ~43 FPS by default,
// which caps N at about 2 no matter how fast the physics run. CHmsViewport exposes writable
// frame-pacing controls, reachable as GetApp().Viewport:
//     DisplaySyncIntervalCount  vsync interval (0 = off, 1 = every refresh, 2 = half rate...)
//     TargetFpsEnable / TargetFps   the engine's own frame limiter
//     AverageFps                read-only, what the game is actually achieving

bool  g_fpsSaved = false;
uint  g_savedSync = 1;
bool  g_savedTargetEnable = false;
uint  g_savedTargetFps = 60;

CHmsViewport@ Viewport()
{
	auto app = GetApp();
	return (app is null) ? null : app.Viewport;
}

void UncapFps()
{
	auto vp = Viewport();
	if (vp is null) { print("TMRL_SpeedProbe: no viewport"); return; }
	if (!g_fpsSaved) {
		g_savedSync = vp.DisplaySyncIntervalCount;
		g_savedTargetEnable = vp.TargetFpsEnable;
		g_savedTargetFps = vp.TargetFps;
		g_fpsSaved = true;
	}
	vp.DisplaySyncIntervalCount = 0;   // vsync off
	vp.TargetFpsEnable = false;        // engine frame limiter off
	print("TMRL_SpeedProbe: FPS uncapped (sync=0, limiter off). Was sync="
	      + g_savedSync + " limiter=" + (g_savedTargetEnable ? "on" : "off")
	      + " target=" + g_savedTargetFps);
}

void RestoreFps()
{
	auto vp = Viewport();
	if (vp is null || !g_fpsSaved) return;
	vp.DisplaySyncIntervalCount = g_savedSync;
	vp.TargetFpsEnable = g_savedTargetEnable;
	vp.TargetFps = g_savedTargetFps;
	print("TMRL_SpeedProbe: FPS settings restored.");
}

void RenderMenu()
{
	if (UI::MenuItem("TMRL speed probe", "", g_windowOpen)) g_windowOpen = !g_windowOpen;
}

void Render()
{
	if (!g_windowOpen) return;
	if (UI::Begin("TMRL speed probe", g_windowOpen)) {
		UI::Text("status: " + g_status);
		UI::Text("achieved   game=" + Text::Format("%.3f", g_rGame)
		         + "  sim=" + Text::Format("%.3f", g_rSim)
		         + "  human=" + Text::Format("%.3f", g_rHuman));
		UI::Text("engine field: " + Text::Format("%.3f", g_engineField)
		         + "   requested: " + Text::Format("%.2f", g_request));
		UI::Text("(the telemetry plugin is what applies this)");

		// Typed entry rather than a slider, so exact values (e.g. 3.5) are possible.
		// step = 0.1 with the +/- buttons, ctrl+click or double-click to type directly.
		g_request = UI::InputFloat("multiplier", g_request, 0.1f, 1.0f, "%.3f");
		if (g_request < 0.05f) g_request = 0.05f;      // 0 would stall the engine
		if (g_request > 20.0f) g_request = 20.0f;
		if (g_request < 1.0f) UI::Text("below 1x only works offline (start the game with /offline)");
		if (UI::Button("Apply")) WriteRequest(g_request);
		if (UI::Button("1x"))  WriteRequest(1.0f);
		if (UI::Button("2x"))  WriteRequest(2.0f);
		if (UI::Button("4x"))  WriteRequest(4.0f);
		if (UI::Button("8x"))  WriteRequest(8.0f);

		UI::Text("--- frame rate (caps the RL sample rate at 20*N) ---");
		auto vp = Viewport();
		if (vp is null) {
			UI::Text("no viewport");
		} else {
			UI::Text("AverageFps " + Text::Format("%.0f", vp.AverageFps)
			         + "   vsync interval " + vp.DisplaySyncIntervalCount
			         + "   limiter " + (vp.TargetFpsEnable ? ("on @" + vp.TargetFps) : "off"));
			if (UI::Button("Uncap FPS")) UncapFps();
			if (UI::Button("Restore FPS settings")) RestoreFps();
		}
	}
	UI::End();
}

void Main()
{
	print("TMRL_SpeedProbe: monitor mode (reads clocks; sets speed via the control file).");
	while (true) {
		SampleClocks();
		sleep(500);
	}
}
