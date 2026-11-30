extends SceneTree
## Esc 정지 테스트: 입력창에 포커스가 있는 상태에서
##  1) 로봇 이동 중 Esc → 즉시 멈추고 남은 행동 취소
##  2) LLM 응답 대기 중 Esc → 응답이 와도 행동 실행 안 함
## python3 tools/mock_ollama.py 11500 - 1.5 &
## godot --headless -s res://tools/esc_test.gd -- --autotest http://127.0.0.1:11500


func _press_esc() -> void:
	var ev := InputEventKey.new()
	ev.physical_keycode = KEY_ESCAPE
	ev.keycode = KEY_ESCAPE
	ev.pressed = true
	Input.parse_input_event(ev)
	await process_frame
	ev = ev.duplicate()
	ev.pressed = false
	Input.parse_input_event(ev)
	await process_frame


func _init() -> void:
	var game: Node = load("res://scenes/main.tscn").instantiate()
	root.add_child(game)
	await process_frame
	game._entry.grab_focus()
	var ok := true

	# 1) 이동 중 정지 (오프라인 해석기)
	game.offline = true
	var p0: Vector3 = game.robot.global_position
	var done := [false]
	var run := func():
		await game.submit_order("앞으로 5미터 가고 오른쪽으로 돌아")
		done[0] = true
	run.call()
	await create_timer(1.0).timeout
	await _press_esc()
	while not done[0]:
		await process_frame
	var moved: float = game.robot.global_position.distance_to(p0)
	print("1) 이동 거리 %.2fm, 결과 %s" % [moved, game.last_results])
	ok = ok and moved < 2.0 and game.last_results.size() == 1 and String(game.last_results[0]).begins_with("정지")

	# 2) LLM 대기 중 정지
	game.llm.host = OS.get_cmdline_user_args()[-1]
	game.offline = false
	var yaw0: float = game.robot.rotation.y
	p0 = game.robot.global_position
	done[0] = false
	var run2 := func():
		await game.submit_order("왼쪽으로 돌고 2미터 가")
		done[0] = true
	run2.call()
	await create_timer(0.4).timeout
	await _press_esc()
	while not done[0]:
		await process_frame
	var still: bool = is_equal_approx(yaw0, game.robot.rotation.y) and game.robot.global_position.distance_to(p0) < 0.01
	print("2) 로봇 그대로? %s, busy=%s" % [still, game.busy])
	ok = ok and still and not game.busy

	# 3) 정지 뒤 다음 명령은 정상 실행
	game.offline = true
	await game.submit_order("오른쪽으로 돌아")
	print("3) 다음 명령 결과 %s" % [game.last_results])
	ok = ok and game.last_results.size() == 1 and String(game.last_results[0]).contains("오른쪽")

	print("ESC_TEST ", "PASS" if ok else "FAIL")
	quit(0 if ok else 1)
