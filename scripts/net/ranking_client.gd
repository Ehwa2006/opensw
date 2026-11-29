class_name RankingClient
extends Node
## 랭킹 서버 REST 클라이언트. 계약: server/API.md
## 모든 함수는 {"ok": bool, "code": HTTP 상태(연결 실패면 0), "data": Dictionary, "error": String}을 돌려준다.

var host := "http://127.0.0.1:8000"


func start_run(player: String, model: String, version: String, token: String) -> Dictionary:
	var body := {"player": player, "model": model, "version": version}
	if token != "":
		body["token"] = token
	return await _request(HTTPClient.METHOD_POST, "/api/runs", body, 3.0)


func send_event(run_id: int, type: String, t_sec: float, room: String, battery: Variant) -> Dictionary:
	var body := {"type": type, "t_sec": snappedf(t_sec, 0.01), "room": room, "battery": battery}
	return await _request(HTTPClient.METHOD_POST, "/api/runs/%d/events" % run_id, body, 5.0)


func finish(run_id: int, result: String, time_sec: float, llm_wait_sec: float,
		battery: float, orders: int, mode: String) -> Dictionary:
	var body := {"result": result, "time_sec": snappedf(time_sec, 0.01),
		"llm_wait_sec": snappedf(minf(llm_wait_sec, time_sec), 0.01),
		"battery": snappedf(battery, 0.1), "orders": orders, "mode": mode}
	return await _request(HTTPClient.METHOD_POST, "/api/runs/%d/finish" % run_id, body, 5.0)


func leaderboard(mode: String, limit: int = 10) -> Dictionary:
	return await _request(HTTPClient.METHOD_GET, "/api/leaderboard?mode=%s&limit=%d" % [mode, limit], null, 5.0)


func _request(method: int, path: String, body: Variant, timeout: float) -> Dictionary:
	var req := HTTPRequest.new()
	req.timeout = timeout
	add_child(req)
	var payload := "" if body == null else JSON.stringify(body)
	var err := req.request(host + path, ["Content-Type: application/json"], method, payload)
	if err != OK:
		req.queue_free()
		return {"ok": false, "code": 0, "data": {}, "error": "요청을 보낼 수 없음 (%s)" % error_string(err)}
	var r: Array = await req.request_completed
	req.queue_free()
	if r[0] != HTTPRequest.RESULT_SUCCESS:
		var why := "시간 초과" if r[0] == HTTPRequest.RESULT_TIMEOUT else "서버가 꺼져 있거나 주소가 다름"
		return {"ok": false, "code": 0, "data": {}, "error": "%s (%s)" % [why, host]}
	var code: int = r[1]
	var data = JSON.parse_string((r[3] as PackedByteArray).get_string_from_utf8())
	if not data is Dictionary:
		data = {}
	if code != 200:
		return {"ok": false, "code": code, "data": data, "error": _detail(code, data)}
	return {"ok": true, "code": code, "data": data, "error": ""}


static func _detail(code: int, data: Dictionary) -> String:
	var d = data.get("detail", "")
	if d is Array and not d.is_empty() and d[0] is Dictionary:   # FastAPI 422 형식
		d = d[0].get("msg", "")
	return "HTTP %d %s" % [code, str(d)]
