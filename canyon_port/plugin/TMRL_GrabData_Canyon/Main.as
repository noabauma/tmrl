// TMRL grab data — Trackmania 2 Canyon (Maniaplanet 4) port of tmrl's TM2020 plugin.
//
// Protocol: IDENTICAL to the TM2020 plugin. A TCP server on 127.0.0.1:9000 streams,
// once per rendered frame, 11 little-endian float32 values in this exact order:
//   [0] Speed          [1] Distance       [2] Pos.x   [3] Pos.y   [4] Pos.z
//   [5] InputSteer     [6] InputGasPedal  [7] InputIsBraking(1/0)
//   [8] finish_flag(1/0)                  [9] EngineCurGear       [10] EngineRpm
//   [11] SideSpeed  <-- ADDED v0.5.0: lateral (sideways) velocity in the car frame.
//        This is the drift signal. Without it the agent is blind to sliding: speed, gear and
//        rpm plus a 64x64 grayscale image cannot express that the car is sideways.
//        slip angle = atan2(SideSpeed, FrontSpeed) if you want it derived Python-side.
// tmrl's Python client (TM2020OpenPlanetClient) consumes this stream unchanged.
//
// What changed vs the TM2020 original: ONLY the game-object reads. TM2020's
// CSmArenaClient -> CSmArena -> Players[0] -> CSmScriptPlayer chain and the
// CGameTerminal UISequence finish enum are the ShootMania-derived "Sm" model,
// which does not exist on Maniaplanet 4 (mp4.openplanet.dev). Here instead:
//   * Vehicle fields (speed/pos/inputs/gear/rpm) come from the VehicleState
//     dependency — the exact path the proven MP4 "Data Sender" plugin uses.
//   * Distance [1] and finish_flag [8] come from CTrackManiaScriptPlayer
//     (MP4's replacement for CSmScriptPlayer), reached via
//     GetApp() -> CurrentPlayground -> GameTerminals[0] -> player -> ScriptAPI.
//
// Robustness notes:
//   * All reads are null-guarded: on menus/loading the plugin streams zeros
//     instead of crashing, so the Python client never times out between races.
//   * tmrl's Python side never reads [1] Distance, so if sp.Distance misbehaves
//     nothing breaks. The finish flag [8] matters for reward recording and the
//     episode-end bonus — verify it flips to 1.0 when crossing the finish line.

// Maniaplanet normally ignores gamepad input unless its window has focus, which is why the
// RL worker required a focused game. The engine has an official off-switch for that gating:
// Input::CInputPort::IgnoreFocusForGamePads (writable; verified present in this build's API
// dump). Enabling it lets the virtual pad drive the car while the window is in the
// background — so you can use the PC while training, and it is the prerequisite for ever
// running several game instances in parallel.
// GetApp().InputPort is a const *handle*: the pointer cannot be reassigned, but member writes
// should work. If the plain write does not stick, force it through raw memory instead.
void EnableUnfocusedGamepadInput()
{
	auto app = GetApp();
	if (app is null) { print("TMRL: no app object, cannot set IgnoreFocusForGamePads"); return; }
	auto port = app.InputPort;
	if (port is null) { print("TMRL: no InputPort, cannot set IgnoreFocusForGamePads"); return; }

	port.IgnoreFocusForGamePads = true;
	if (port.IgnoreFocusForGamePads) {
		print("TMRL: IgnoreFocusForGamePads = true (pad works while unfocused)");
		return;
	}

	// Fallback: write the field directly, using the offset reflection reports.
	auto ci = Reflection::GetType("CInputPort");
	if (ci !is null) {
		auto mi = ci.GetMember("IgnoreFocusForGamePads");
		if (mi !is null) {
			Dev::SetOffset(port, mi.Offset, uint8(1));
			print("TMRL: IgnoreFocusForGamePads forced via Dev::SetOffset -> "
			      + (port.IgnoreFocusForGamePads ? "true" : "still false"));
			return;
		}
	}
	print("TMRL: WARNING - could not enable IgnoreFocusForGamePads; keep the game focused.");
}

// ---------------------------------------------------------------- game speed control
//
// The engine's time scale lives in CMwCmdBufferCore::SimulationRelativeSpeed (the class whose
// ::Run drives the physics buffers at 100/s). Reflection reports offset 0xffff for it — it is
// accessor-backed, not a plain struct field — so the offset is found empirically: write a
// probe value into each candidate slot inside the object and see which one the property getter
// echoes. Measured working: writing 3.884 made GameTime and SimulationTime advance 3.884x
// faster than real time while HumanTime stayed at 1.0.
//
// Python sets the multiplier by writing a number into SPEED_FILE; see canyon_port/set_game_speed.py.
// IMPORTANT: at multiplier N the RL loop must also run N times faster in wall-clock terms
// (time_step_duration = 0.05/N), otherwise the agent simply acts less often per game-second.

const string SPEED_FILE = "C:/Users/Noah/TmrlData/speed_control.txt";

uint  g_speedOffset = 0;
bool  g_haveSpeedOffset = false;
uint  g_coreSize = 288;
float g_speedTarget = 1.0f;
int   g_lastRaceState = -1;

float fabsf(float x) { return x < 0.0f ? -x : x; }

void FindSpeedOffset()
{
	auto core = GetCmdBufferCore();
	if (core is null) { print("TMRL: no CmdBufferCore; speed control unavailable"); return; }
	auto ci = Reflection::GetType("CMwCmdBufferCore");
	if (ci !is null) g_coreSize = ci.Size;

	float truth = core.SimulationRelativeSpeed;
	const float probe = 3.14159f;
	for (uint off = 0; off + 4 <= g_coreSize; off += 4) {
		float v = Dev::GetOffsetFloat(core, off);
		if (fabsf(v - truth) > 0.0001f) continue;
		Dev::SetOffset(core, off, probe);
		bool isIt = fabsf(core.SimulationRelativeSpeed - probe) < 0.0001f;
		Dev::SetOffset(core, off, v);           // always restore
		if (isIt) {
			g_speedOffset = off;
			g_haveSpeedOffset = true;
			print("TMRL: game-speed field found at offset 0x" + Text::Format("%x", off));
			return;
		}
	}
	print("TMRL: game-speed field not found; speed control disabled (game runs at 1x)");
}

void PollSpeedFile()
{
	if (!IO::FileExists(SPEED_FILE)) return;
	IO::File f;
	f.Open(SPEED_FILE, IO::FileMode::Read);
	string s = f.ReadToEnd();
	f.Close();
	float v = Text::ParseFloat(s);
	if (v > 0.0f && v <= 100.0f && v != g_speedTarget) {
		g_speedTarget = v;
		print("TMRL: game speed set to " + Text::Format("%.2f", v) + "x");
	}
}

void ApplySpeed()
{
	// NOTE: this must also run for a target of exactly 1.0. Skipping it there would merely
	// stop overwriting the field, leaving the engine stuck at whatever multiplier was set
	// last — i.e. "back to 1x" would silently do nothing.
	if (!g_haveSpeedOffset) return;
	if (g_speedOffset + 4 > g_coreSize) return;
	auto core = GetCmdBufferCore();
	if (core !is null) Dev::SetOffset(core, g_speedOffset, g_speedTarget);
}

bool send_data_float(Net::Socket@ sock, float val)
{
	if (!sock.Write(val)) {
		// If this fails, the socket might not be open. Something is wrong!
		print("INFO: Disconnected, could not send data.");
		return false;
	}
	return true;
}

void Main()
{
	EnableUnfocusedGamepadInput();
	FindSpeedOffset();
	uint frame = 0;

	while (true) {
		// Reloading the plugin can leave the previous instance's listener holding port 9000
		// for a moment. The original code gave up permanently here; retry instead, otherwise
		// a reload silently leaves you with no telemetry until you reload again.
		Net::Socket@ sock_serv = Net::Socket();
		while (!sock_serv.Listen("127.0.0.1", 9000)) {
			print("TMRL: port 9000 busy (previous instance?), retrying in 1s...");
			for (uint i = 0; i < 60; i++) { ApplySpeed(); yield(); }
			@sock_serv = Net::Socket();
		}
		print(Time::Now + " Waiting for incoming connection...");
		// Modern OpenPlanet Net API (1.29+): CanRead()/CanWrite() are deprecated and
		// CanRead() no longer signals pending connections on a listening socket.
		// Accept() returns null until a client is pending — poll it once per frame
		// (same pattern as the Data Sender plugin, proven on Maniaplanet 4).
		Net::Socket@ sock = null;
		while (sock is null) {
			ApplySpeed();
			if (frame % 30 == 0) PollSpeedFile();
			frame++;
			@sock = sock_serv.Accept();
			yield();
		}
		print(Time::Now + " Accepted incoming connection.");
		while (!sock.IsReady()) {
			yield();
		}
		print(Time::Now + " Connected!");

		bool cc = true;
		while (cc) {
			// Vehicle-visual state of the local car (null on menus / loading screens).
			CSceneVehicleVisState@ vis = VehicleState::ViewingPlayerState();

			// Script player, for Distance [1] and the finish flag [8].
			CTrackManiaScriptPlayer@ sp = null;
			auto app = cast<CTrackMania>(GetApp());
			if (app !is null) {
				auto pg = app.CurrentPlayground;
				if (pg !is null && pg.GameTerminals.Length > 0) {
					auto term = pg.GameTerminals[0];
					auto player = cast<CTrackManiaPlayer>(term.GUIPlayer);
					if (player is null) @player = cast<CTrackManiaPlayer>(term.ControlledPlayer);
					if (player !is null) @sp = player.ScriptAPI;
				}
			}

			float o_speed  = (vis !is null) ? vis.FrontSpeed : 0.0f;             // [0]  TM2020: api.Speed
			float o_dist   = (sp  !is null) ? sp.Distance : 0.0f;                // [1]  TM2020: api.Distance (unused by tmrl Python)
			float o_posx   = (vis !is null) ? vis.Position.x : 0.0f;             // [2]  TM2020: api.Position.x
			float o_posy   = (vis !is null) ? vis.Position.y : 0.0f;             // [3]  TM2020: api.Position.y
			float o_posz   = (vis !is null) ? vis.Position.z : 0.0f;             // [4]  TM2020: api.Position.z
			float o_steer  = (vis !is null) ? vis.InputSteer : 0.0f;             // [5]  TM2020: api.InputSteer
			float o_gas    = (vis !is null) ? vis.InputGasPedal : 0.0f;          // [6]  TM2020: api.InputGasPedal
			float o_brake  = (vis !is null && vis.InputIsBraking) ? 1.0f : 0.0f; // [7]  TM2020: api.InputIsBraking

			// Finish: MP4 has no CGameTerminal UISequence — use the per-player race
			// state instead. ERaceState members: BeforeStart, Running, Finished,
			// Eliminated. (Fallback if this enum path rejects in the f3 console: the
			// same enum exists one level up as CTrackManiaPlayer::ERaceState on `player`.)
			float o_finish = (sp !is null && sp.RaceState == CTrackManiaScriptPlayer::ERaceState::Finished) ? 1.0f : 0.0f; // [8]

			// Diagnostic: log the raw race state whenever it changes. A car that receives input
			// but will not rev is usually stuck in BeforeStart (countdown never released) or in
			// the post-finish sequence. Values: 0 BeforeStart, 1 Running, 2 Finished, 3 Eliminated.
			if (sp !is null) {
				int rs = int(sp.RaceState);
				if (rs != g_lastRaceState) {
					g_lastRaceState = rs;
					string nm = (rs == 0) ? "BeforeStart" : (rs == 1) ? "Running"
					          : (rs == 2) ? "Finished" : (rs == 3) ? "Eliminated" : "?";
					print("TMRL: RaceState -> " + nm + " (" + rs + ")");
				}
			}

			float o_gear   = (vis !is null) ? float(vis.CurGear) : 0.0f;         // [9]  TM2020: api.EngineCurGear
			// GetRPM native export is what Data Sender uses on MP4; vis.RPM is the fallback.
			float o_rpm    = (vis !is null) ? VehicleState::GetRPM(vis) : 0.0f;  // [10] TM2020: api.EngineRpm
			// [11] lateral velocity. GetSideSpeed is a native VehicleState export available on MP4.
			float o_side   = (vis !is null) ? VehicleState::GetSideSpeed(vis) : 0.0f;

			cc = send_data_float(sock, o_speed);
			send_data_float(sock, o_dist);
			send_data_float(sock, o_posx);
			send_data_float(sock, o_posy);
			send_data_float(sock, o_posz);
			send_data_float(sock, o_steer);
			send_data_float(sock, o_gas);
			send_data_float(sock, o_brake);
			send_data_float(sock, o_finish);
			send_data_float(sock, o_gear);
			send_data_float(sock, o_rpm);
			send_data_float(sock, o_side);

			ApplySpeed();                        // re-applied each frame; engine may recompute
			if (frame % 30 == 0) PollSpeedFile();
			frame++;
			yield();  // once per rendered frame, like the TM2020 original
		}
		sock.Close();
		sock_serv.Close();
	}
}
