// TMRL grab data — Trackmania 2 Canyon (Maniaplanet 4) port of tmrl's TM2020 plugin.
//
// Protocol: IDENTICAL to the TM2020 plugin. A TCP server on 127.0.0.1:9000 streams,
// once per rendered frame, 11 little-endian float32 values in this exact order:
//   [0] Speed          [1] Distance       [2] Pos.x   [3] Pos.y   [4] Pos.z
//   [5] InputSteer     [6] InputGasPedal  [7] InputIsBraking(1/0)
//   [8] finish_flag(1/0)                  [9] EngineCurGear       [10] EngineRpm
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
	while (true) {
		auto sock_serv = Net::Socket();
		if (!sock_serv.Listen("127.0.0.1", 9000)) {
			print("Could not initiate server socket.");
			return;
		}
		print(Time::Now + " Waiting for incoming connection...");
		// Modern OpenPlanet Net API (1.29+): CanRead()/CanWrite() are deprecated and
		// CanRead() no longer signals pending connections on a listening socket.
		// Accept() returns null until a client is pending — poll it once per frame
		// (same pattern as the Data Sender plugin, proven on Maniaplanet 4).
		Net::Socket@ sock = null;
		while (sock is null) {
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

			float o_gear   = (vis !is null) ? float(vis.CurGear) : 0.0f;         // [9]  TM2020: api.EngineCurGear
			// GetRPM native export is what Data Sender uses on MP4; vis.RPM is the fallback.
			float o_rpm    = (vis !is null) ? VehicleState::GetRPM(vis) : 0.0f;  // [10] TM2020: api.EngineRpm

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

			yield();  // once per rendered frame, like the TM2020 original
		}
		sock.Close();
		sock_serv.Close();
	}
}
