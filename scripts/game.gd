extends Node3D
## 게임 전체 흐름: 맵/로봇/LLM 생성, 텍스트 입력 → LLM → 행동 실행, 배터리, 승리/패배, 화면 UI.
## 화면에는 로봇 카메라 영상과 텍스트 입력창 두 가지만 띄운다.

const BATTERY_PER_METER := 0.55
const BATTERY_PER_SCAN := 1.0
const SETTINGS_PATH := "user://settings.cfg"
const VERSION := "0.2"

## 랭킹 기록 요청(판 종료)이 끝나면 결과와 함께 보낸다 (테스트에서 기다릴 때 사용)
signal ranking_finished(result: Dictionary)

var level: LevelBuilder
var robot: Robot
var llm: LlmClient

var battery := 100.0
var busy := false
var _stop_requested := false   # Esc로 현재 명령 취소
var offline := false
var state := "play"           # play / win / dead
var elapsed := 0.0
var glitch := 0.0
var last_results := PackedStringArray()
var _warned := {}

# ---- 랭킹 서버 (server/API.md). 이름(/name)을 정해야 기록된다.
var ranking: RankingClient
var socket: SocketClient
var player_name := ""
var show_news := true
var _tokens := {}              # 이름(소문자) → 서버가 발급한 토큰
var run_id := 0                # 0이면 이번 판은 기록하지 않음
var run_start := 0.0           # 판을 만든 순간의 elapsed. 서버에 보내는 시간은 elapsed - run_start
var run_offline := false       # 한 번이라도 오프라인 해석기를 썼는지 → mode
var orders := 0
var llm_wait := 0.0
var ranking_pending := false
var last_ranking := {}
var _run_tried := false

var _log: RichTextLabel
var _entry: LineEdit
var _status: Label
var _osd_left: Label
var _osd_right: Label
var _overlay: Label
var _fx: ShaderMaterial
var _music: AudioStreamPlayer


func _ready() -> void:
	level = LevelBuilder.new()
	level.name = "Level"
	add_child(level)
	level.build()

	robot = Robot.new()
	robot.name = "R7"
	robot.level = level
	add_child(robot)
	robot.global_position = level.start_position
	robot.rotation.y = level.start_yaw
	robot.moved.connect(_on_robot_moved)
	robot.room_entered.connect(func(room: String): _send_event("room_enter", room))
	robot.keycard_taken.connect(func(): _send_event("keycard", level.room_name_at(robot.global_position)))
	level.exit_opened.connect(func(): _send_event("exit_open", level.room_name_at(robot.global_position)))

	llm = LlmClient.new()
	llm.name = "LLM"
	add_child(llm)
	ranking = RankingClient.new()
	ranking.name = "Ranking"
	add_child(ranking)
	socket = SocketClient.new()
	socket.name = "Socket"
	add_child(socket)
	socket.event_received.connect(_on_socket_event)
	_load_settings()
	_apply_test_args()

	_build_ui()
	_play_music("res://assets/audio/ambience_unsettling.ogg", -10.0)
	_intro()
	_reconnect_news()
	if not "--autotest" in OS.get_cmdline_user_args():
		_check_llm()


func _process(delta: float) -> void:
	if state == "play":
		elapsed += delta
	var base := 0.0
	if battery < 20.0:
		base = 0.12
	if state == "dead":
		base = 1.0
	glitch = move_toward(glitch, base, delta * 0.8)
	_fx.set_shader_parameter("glitch", glitch)
	_update_osd()


func _physics_process(_delta: float) -> void:
	if state == "play" and level.exit_open and robot.global_position.x > level.exit_win_x:
		_win()


## Esc 정지: 입력창(LineEdit)이 포커스를 갖고 있어도 먼저 받도록 _input에서 처리한다.
## LLM 응답을 기다리는 중에 눌러도 응답이 온 뒤 행동을 실행하지 않는다.
func _input(event: InputEvent) -> void:
	if not event.is_action_pressed("stop_robot") or event.is_echo():
		return
	get_viewport().set_input_as_handled()
	if busy and not _stop_requested:
		_stop_requested = true
		robot.abort()
		_say("[color=#ffb070]■ 정지 명령[/color]")


# ---------------------------------------------------------------- 명령 처리

func _on_submit(text: String) -> void:
	text = text.strip_edges()
	_entry.clear()
	if text == "":
		return
	if text.begins_with("/"):
		_command(text)
		return
	if busy or state != "play":
		return
	await submit_order(text)


## 조종사 명령 하나를 처리한다 (테스트에서도 호출)
func submit_order(text: String) -> void:
	busy = true
	_stop_requested = false
	robot.clear_abort()
	_entry.editable = false
	_say("[color=#8fd8ff]▶ 조종사:[/color] " + text.replace("[", "[lb]"))
	if not _run_tried:
		await _start_run()
	orders += 1
	var result: Dictionary
	if offline:
		run_offline = true
		result = CommandParser.parse_offline(text, robot.visible_objects())
	else:
		_set_status("R-7 응답 수신 중...")
		var ctx := robot.sense_text(battery)
		if not last_results.is_empty():
			ctx += "\n[직전 행동 결과]\n" + "\n".join(last_results)
		var t0 := Time.get_ticks_msec()
		result = await llm.ask(text, ctx)
		llm_wait += (Time.get_ticks_msec() - t0) / 1000.0
		if not result["ok"]:
			_say("[color=#ff9060]⚠ LLM 오류: %s → 오프라인 해석기로 처리[/color]" % result["error"])
			run_offline = true
			result = CommandParser.parse_offline(text, robot.visible_objects())
	if _stop_requested:
		_say("[color=#ffb070]   · 명령 취소됨 (행동 실행 안 함)[/color]")
	else:
		_say("[color=#b8ffb0]R-7:[/color] " + String(result["reply"]).replace("[", "[lb]"))
		await _execute(result["actions"])
	_stop_requested = false
	robot.clear_abort()
	busy = false
	_entry.editable = true
	_entry.grab_focus()
	_set_status("대기 중  |  Esc 정지  /help 도움말")


func _execute(actions: Array) -> void:
	last_results.clear()
	for a in actions:
		if state != "play" or robot.is_aborted() or battery <= 0.0:
			break
		_set_status("실행 중: " + String(a["type"]))
		if a["type"] == "scan":
			_drain(BATTERY_PER_SCAN)
		var res := await robot.run_action(a)
		last_results.append(res)
		var color := "#ffb070" if res.begins_with("⚠") else "#9aa89a"
		_say("   [color=%s]· %s[/color]" % [color, res.replace("[", "[lb]")])
		if res.begins_with("⚠"):
			glitch = 0.55
	robot.clear_abort()


func _command(text: String) -> void:
	var parts := text.split(" ", false, 1)
	var cmd := parts[0].to_lower()
	var arg := parts[1].strip_edges() if parts.size() > 1 else ""
	match cmd:
		"/help":
			_say("[color=#cccccc]명령어: /model 이름  /host 주소  /online  /offline  /status  /sensor  /restart\n" +
				"랭킹: /name 이름  /rank [llm|offline]  /server 주소|off  /news on|off\n" +
				"Esc: 로봇 즉시 정지. 그 외의 말은 전부 R-7에게 전달됩니다.[/color]")
		"/name":
			_set_name(arg)
		"/rank":
			_show_rank(arg if arg in ["llm", "offline"] else ("offline" if offline else "llm"))
		"/server":
			if arg != "":
				ranking.host = "" if arg == "off" else arg.trim_suffix("/")
				_save_settings()
				_reconnect_news()
			_say("랭킹 서버: " + (ranking.host if ranking.host != "" else "꺼짐"))
		"/news":
			if arg in ["on", "off"]:
				show_news = arg == "on"
				_save_settings()
				_reconnect_news()
			_say("다른 조종사 무전: " + ("켜짐" if show_news else "꺼짐"))
		"/model":
			if arg != "":
				llm.model = arg
				_save_settings()
			_say("모델: " + llm.model)
			_check_llm()
		"/host":
			if arg != "":
				llm.host = arg.trim_suffix("/")
				_save_settings()
			_say("Ollama 주소: " + llm.host)
			_check_llm()
		"/online", "/status":
			_check_llm()
		"/offline":
			offline = true
			_say("오프라인 해석기 모드 (간단한 명령만 이해합니다)")
		"/sensor":
			_say("[color=#9aa89a]" + robot.sense_text(battery).replace("[", "[lb]") + "[/color]")
		"/restart":
			get_tree().reload_current_scene()
		_:
			_say("알 수 없는 명령어입니다. /help")


func _check_llm() -> void:
	_set_status("Ollama 연결 확인 중...")
	var res := await llm.check()
	if not res["ok"]:
		offline = true
		_say("[color=#ff9060]⚠ Ollama에 연결할 수 없습니다 (%s).\n   오프라인 해석기로 진행합니다. Ollama를 켠 뒤 /online 을 입력하세요.[/color]" % llm.host)
	elif not llm.has_model(res["models"]):
		offline = true
		_say("[color=#ff9060]⚠ 모델 '%s'이(가) 없습니다. 터미널에서 [b]ollama pull %s[/b] 실행 후 /online\n   (설치된 모델: %s)[/color]" % [llm.model, llm.model, ", ".join(res["models"])])
	else:
		offline = false
		_say("[color=#7dffa0]● LLM 연결됨: %s[/color]" % llm.model)
	_set_status("대기 중  |  Esc 정지  /help 도움말")


# ---------------------------------------------------------------- 배터리 / 승패

func _on_robot_moved(meters: float) -> void:
	_drain(meters * BATTERY_PER_METER)


func _drain(amount: float) -> void:
	if state != "play":
		return
	battery = maxf(battery - amount, 0.0)
	for th in [30, 15]:
		if battery <= th and not _warned.has(th):
			_warned[th] = true
			_say("[color=#ff6050]⚠ 배터리 %d%% — 신호가 불안정합니다[/color]" % th)
			glitch = 0.7
			_send_event("battery_low", level.room_name_at(robot.global_position))
	if battery <= 0.0:
		_lose()


func _lose() -> void:
	state = "dead"
	robot.abort()
	_say("[color=#ff4040]■ 배터리 방전. R-7과의 신호가 끊겼습니다.[/color]")
	_show_overlay("NO SIGNAL\n\n배터리 방전 — R-7 신호 두절\n/restart 로 다시 시작", Color(1, 0.3, 0.3))
	_finish_run("dead")


func _win() -> void:
	state = "win"
	robot.abort()
	var t := "%02d:%02d" % [int(elapsed) / 60, int(elapsed) % 60]
	_say("[color=#7dffa0]★ R-7이 요양원 밖으로 탈출했습니다! (시간 %s, 남은 배터리 %d%%)[/color]" % [t, roundi(battery)])
	_show_overlay("SIGNAL RESTORED\n\nR-7 탈출 성공\n시간 %s  ·  배터리 %d%%\n\n/restart 로 다시 하기" % [t, roundi(battery)], Color(0.5, 1, 0.6))
	_play_music("res://assets/audio/escape_ending.ogg", -6.0)
	_finish_run("win")


# ---------------------------------------------------------------- 랭킹 서버

func _ranking_enabled() -> bool:
	return ranking.host != "" and player_name != ""


## 이번 판의 첫 명령 때 한 번 호출. 실패하면 이번 판은 기록 없이 진행한다.
func _start_run() -> void:
	_run_tried = true
	if not _ranking_enabled():
		return
	_set_status("랭킹 서버에 판 등록 중...")
	var key := player_name.to_lower()
	var res := await ranking.start_run(player_name, llm.model, VERSION, _tokens.get(key, ""))
	if not res["ok"]:
		if res["code"] == 403:
			_say("[color=#ff9060]⚠ '%s'은(는) 다른 조종사가 쓰는 이름입니다. /name 으로 다른 이름을 정하면 다음 판부터 기록됩니다.[/color]" % _esc(player_name))
		else:
			_say("[color=#9aa89a]· 랭킹 서버에 연결하지 못해 이번 판은 기록되지 않습니다 (%s)[/color]" % _esc(res["error"]))
		return
	run_id = int(res["data"]["run_id"])
	run_start = elapsed
	var token = res["data"].get("token")
	if token is String and token != "":
		_tokens[key] = token
		_save_settings()
	_send_event("room_enter", level.room_name_at(robot.global_position))


func _send_event(type: String, room: String) -> void:
	if run_id == 0 or state != "play":
		return
	var res := await ranking.send_event(run_id, type, elapsed - run_start, room, snappedf(battery, 0.1))
	if not res["ok"] and res["code"] != 0:
		push_warning("랭킹 이벤트 거부: " + res["error"])


func _finish_run(result: String) -> void:
	if run_id == 0:
		return
	var id := run_id
	run_id = 0
	ranking_pending = true
	var mode := "offline" if run_offline or offline else "llm"
	var res := await ranking.finish(id, result, elapsed - run_start, llm_wait, battery, orders, mode)
	if res["ok"] and result == "win":
		var rank = res["data"].get("rank")
		var mode_name := "LLM" if mode == "llm" else "오프라인"
		_say("[color=#7dffa0]★ 랭킹 기록 완료 — %s 부문 %s위  (/rank 로 순위표 보기)[/color]" % [mode_name, str(int(rank)) if rank != null else "?"])
	elif not res["ok"]:
		_say("[color=#ff9060]⚠ 랭킹에 기록되지 않았습니다: %s[/color]" % _esc(res["error"]))
	last_ranking = res
	ranking_pending = false
	ranking_finished.emit(res)


func _set_name(name_: String) -> void:
	name_ = name_.strip_edges()
	if name_ == "":
		_say("조종사 이름: " + (_esc(player_name) if player_name != "" else "없음 (랭킹에 기록되지 않음)"))
		return
	if name_.length() > 16:
		_say("⚠ 이름은 16자까지입니다")
		return
	player_name = name_
	_save_settings()
	var note := "다음 명령부터 이번 판이 기록됩니다." if not _run_tried else "다음 판(/restart)부터 기록됩니다."
	_say("조종사 이름: %s — %s" % [_esc(player_name), note])


func _show_rank(mode: String) -> void:
	if ranking.host == "":
		_say("랭킹 서버가 꺼져 있습니다. /server 주소")
		return
	var res := await ranking.leaderboard(mode, 10)
	if not res["ok"]:
		_say("[color=#ff9060]⚠ 순위표를 불러오지 못했습니다: %s[/color]" % _esc(res["error"]))
		return
	var rows: Array = res["data"].get("rows", [])
	var lines := PackedStringArray(["[color=#7dffa0]■ 랭킹 TOP 10 — %s 부문[/color]" % ("LLM" if mode == "llm" else "오프라인")])
	if rows.is_empty():
		lines.append("   아직 기록이 없습니다")
	for r in rows:
		var me := player_name != "" and String(r["name"]).to_lower() == player_name.to_lower()
		lines.append("   %s%2d위  %s  %s  배터리 %d%%  명령 %d회%s" % ["[b]" if me else "", int(r["rank"]),
			_esc(r["name"]), _clock(float(r["play_sec"])), roundi(float(r["battery"])), int(r["orders"]),
			"[/b]" if me else ""])
	_say("\n".join(lines))


func _reconnect_news() -> void:
	socket.open(ranking.host if show_news else "")


## 다른 조종사 소식을 무전처럼 보여 준다. 내 판 소식은 무시.
func _on_socket_event(event: String, data: Variant) -> void:
	if event != "run:news" or not data is Dictionary:
		return
	var id := int(data.get("run_id", 0))
	if id != 0 and id == run_id:
		return
	var who := _esc(String(data.get("name", "?")))
	var room := _esc(String(data.get("room", "")))
	var text := ""
	match String(data.get("type", "")):
		"room_enter": text = "%s의 로봇이 %s에 들어갔습니다" % [who, room]
		"keycard": text = "%s의 로봇이 카드키를 찾았습니다" % who
		"exit_open": text = "%s의 로봇이 비상구를 열었습니다" % who
		"battery_low": text = "%s의 로봇 배터리가 %d%%입니다" % [who, roundi(float(data.get("battery", 0)))]
		"win":
			var rank = data.get("rank")
			text = "%s의 로봇이 탈출했습니다%s" % [who, (" (%d위)" % int(rank)) if rank != null else ""]
		"dead": text = "%s의 로봇 신호가 %s에서 끊겼습니다" % [who, room if room != "" else "어딘가"]
		_: return
	_say("[color=#6f8f9f]   ≋ 무전: %s[/color]" % text)


## 테스트용: -- --ranking-server=http://... --ranking-name=이름 [--ranking-news] (설정 파일에는 저장하지 않음)
## --autotest 실행에서는 이 인자가 없으면 랭킹 서버를 쓰지 않는다.
func _apply_test_args() -> void:
	var args := OS.get_cmdline_user_args()
	if not "--autotest" in args:
		return
	ranking.host = ""
	player_name = ""
	show_news = false
	for a in args:
		if a.begins_with("--ranking-server="):
			ranking.host = a.get_slice("=", 1).trim_suffix("/")
		elif a.begins_with("--ranking-name="):
			player_name = a.get_slice("=", 1)
		elif a == "--ranking-news":
			show_news = true
	_tokens = {}


static func _clock(sec: float) -> String:
	return "%02d:%04.1f" % [int(sec) / 60, fmod(sec, 60.0)]


static func _esc(t: String) -> String:
	return t.replace("[", "[lb]")


# ---------------------------------------------------------------- UI

func _intro() -> void:
	_say("[color=#7dffa0]■ 원격 조종 채널 연결 — 탐사로봇 R-7[/color]")
	_say("R-7이 버려진 [b]칼하인츠 요양원[/b]을 탐사하다 길을 잃었습니다. 화면은 R-7의 카메라 영상입니다.")
	_say("R-7에게 [b]말로[/b] 지시해서 [color=#7dffa0]보안 카드키[/color]를 찾고, 로비의 [b]비상구 문[/b]을 열어 탈출시키세요. 배터리는 이동할수록 닳습니다.")
	_say("[color=#9aa89a]예) 앞으로 3미터 가 · 오른쪽으로 돌아 · 왼쪽에 있는 문으로 나가봐 · 주변 둘러봐 · 카드 주워 · 문 열어[/color]")
	if ranking.host != "" and player_name == "":
		_say("[color=#9aa89a]랭킹에 기록하려면 먼저 [b]/name 이름[/b] 을 입력하세요.[/color]")
	elif _ranking_enabled():
		_say("[color=#9aa89a]조종사 %s · 첫 명령부터 랭킹에 기록됩니다 (/rank 순위표)[/color]" % _esc(player_name))


func _say(bbcode: String) -> void:
	_log.append_text(bbcode + "\n")


func _set_status(t: String) -> void:
	_status.text = t


func _update_osd() -> void:
	var rec := "●" if int(elapsed * 2.0) % 2 == 0 else "  "
	_osd_left.text = "%s REC   CAM-01  R-7\nT+%02d:%02d:%02d\nLOC: %s" % [rec, int(elapsed) / 3600,
		(int(elapsed) / 60) % 60, int(elapsed) % 60, level.room_name_at(robot.global_position)]
	var key := "\n[카드키 보유]" if robot.has_keycard else ""
	_osd_right.text = "BAT %3d%%%s" % [roundi(battery), key]
	_osd_right.modulate = Color(1, 0.35, 0.3) if battery < 20 else (Color(1, 0.85, 0.4) if battery < 45 else Color(0.75, 1, 0.8))


func _show_overlay(text: String, color: Color) -> void:
	_overlay.text = text
	_overlay.modulate = color
	_overlay.visible = true


func _build_ui() -> void:
	# 1) 로봇 카메라 효과 (화면 전체)
	var fx_layer := CanvasLayer.new()
	fx_layer.layer = 1
	add_child(fx_layer)
	var fx := ColorRect.new()
	fx.set_anchors_preset(Control.PRESET_FULL_RECT)
	fx.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_fx = ShaderMaterial.new()
	_fx.shader = load("res://shaders/robot_cam.gdshader")
	fx.material = _fx
	fx_layer.add_child(fx)

	# 2) 카메라 OSD + 텍스트 입력창
	var ui := CanvasLayer.new()
	ui.layer = 2
	add_child(ui)
	var root := Control.new()
	root.set_anchors_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	ui.add_child(root)

	_osd_left = _make_label(root, 18, Color(0.75, 1, 0.8))
	_osd_left.position = Vector2(28, 20)
	_osd_right = _make_label(root, 22, Color(0.75, 1, 0.8))
	_osd_right.set_anchors_preset(Control.PRESET_TOP_RIGHT)
	_osd_right.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_osd_right.position = Vector2(-228, 20)
	_osd_right.size = Vector2(200, 60)

	var cross := _make_label(root, 20, Color(0.75, 1, 0.8, 0.5))
	cross.text = "+"
	cross.set_anchors_preset(Control.PRESET_CENTER)
	cross.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	cross.position = Vector2(-20, -14)
	cross.size = Vector2(40, 28)

	_overlay = _make_label(root, 34, Color.WHITE)
	_overlay.set_anchors_preset(Control.PRESET_FULL_RECT)
	_overlay.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_overlay.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_overlay.offset_bottom = -200
	_overlay.visible = false

	var panel := PanelContainer.new()
	panel.set_anchors_preset(Control.PRESET_BOTTOM_WIDE)
	panel.offset_top = -232
	panel.offset_left = 16
	panel.offset_right = -16
	panel.offset_bottom = -14
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.0, 0.03, 0.02, 0.72)
	sb.border_color = Color(0.3, 0.9, 0.5, 0.5)
	sb.set_border_width_all(1)
	sb.set_content_margin_all(10)
	panel.add_theme_stylebox_override("panel", sb)
	root.add_child(panel)

	var vb := VBoxContainer.new()
	vb.add_theme_constant_override("separation", 6)
	panel.add_child(vb)

	_log = RichTextLabel.new()
	_log.bbcode_enabled = true
	_log.scroll_following = true
	_log.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_log.add_theme_font_size_override("normal_font_size", 16)
	_log.add_theme_font_size_override("bold_font_size", 16)
	_log.add_theme_color_override("default_color", Color(0.85, 0.92, 0.86))
	vb.add_child(_log)

	var hb := HBoxContainer.new()
	vb.add_child(hb)
	var prompt := _make_label(hb, 18, Color(0.5, 1, 0.65))
	prompt.text = "R-7 >"
	_entry = LineEdit.new()
	_entry.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_entry.placeholder_text = "로봇에게 지시하기... (Enter)"
	_entry.add_theme_font_size_override("font_size", 18)
	var isb := StyleBoxFlat.new()
	isb.bg_color = Color(0, 0.1, 0.05, 0.8)
	isb.set_content_margin_all(6)
	_entry.add_theme_stylebox_override("normal", isb)
	_entry.add_theme_stylebox_override("focus", isb)
	_entry.text_submitted.connect(_on_submit)
	hb.add_child(_entry)
	_status = _make_label(hb, 14, Color(0.6, 0.75, 0.62))
	_status.text = "대기 중"
	_entry.call_deferred("grab_focus")


func _make_label(parent: Control, size: int, color: Color) -> Label:
	var l := Label.new()
	l.add_theme_font_size_override("font_size", size)
	l.add_theme_color_override("font_color", color)
	l.mouse_filter = Control.MOUSE_FILTER_IGNORE
	parent.add_child(l)
	return l


func _play_music(path: String, db: float) -> void:
	if _music == null:
		_music = AudioStreamPlayer.new()
		add_child(_music)
	var s: AudioStreamOggVorbis = load(path)
	s.loop = true
	_music.stream = s
	_music.volume_db = db
	_music.play()


# ---------------------------------------------------------------- 설정 저장

func _load_settings() -> void:
	var cfg := ConfigFile.new()
	if cfg.load(SETTINGS_PATH) == OK:
		llm.host = cfg.get_value("llm", "host", llm.host)
		llm.model = cfg.get_value("llm", "model", llm.model)
		ranking.host = cfg.get_value("ranking", "host", ranking.host)
		player_name = cfg.get_value("ranking", "name", player_name)
		show_news = cfg.get_value("ranking", "news", show_news)
		_tokens = cfg.get_value("ranking", "tokens", {})


func _save_settings() -> void:
	if "--autotest" in OS.get_cmdline_user_args():
		return   # 테스트 실행은 사용자 설정·토큰을 덮어쓰지 않는다
	var cfg := ConfigFile.new()
	cfg.set_value("llm", "host", llm.host)
	cfg.set_value("llm", "model", llm.model)
	cfg.set_value("ranking", "host", ranking.host)
	cfg.set_value("ranking", "name", player_name)
	cfg.set_value("ranking", "news", show_news)
	cfg.set_value("ranking", "tokens", _tokens)
	cfg.save(SETTINGS_PATH)
