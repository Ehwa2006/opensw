class_name SocketClient
extends Node
## Socket.IO 최소 클라이언트 (WebSocketPeer 위에서 Engine.IO v4 / Socket.IO v5 프레임만 처리).
## 서버 → 게임 방향(run:news, leaderboard:update)만 받는다. 게임 → 서버는 REST(RankingClient)로 보낸다.
## 프레임 순서는 server/tools/integration_check.py [7]번 단계에서 검증한다.

signal event_received(event: String, data: Variant)

const RETRY_SEC := 5.0

var _ws := WebSocketPeer.new()
var _url := ""
var _joined := false        # "40" 응답을 받은 뒤부터 네임스페이스 접속 상태
var _retry_in := 0.0


## http_host 예: "http://127.0.0.1:8000". 빈 문자열이면 연결을 끊는다.
func open(http_host: String) -> void:
	close()
	if http_host == "":
		return
	var ws_host := http_host
	if ws_host.begins_with("https://"):
		ws_host = "wss://" + ws_host.substr(8)
	elif ws_host.begins_with("http://"):
		ws_host = "ws://" + ws_host.substr(7)
	_url = ws_host.trim_suffix("/") + "/socket.io/?EIO=4&transport=websocket"
	_connect()


func close() -> void:
	_url = ""
	_joined = false
	if _ws.get_ready_state() != WebSocketPeer.STATE_CLOSED:
		_ws.close()


func is_joined() -> bool:
	return _joined


func _connect() -> void:
	_joined = false
	_ws = WebSocketPeer.new()
	if _ws.connect_to_url(_url) != OK:
		_retry_in = RETRY_SEC


func _process(delta: float) -> void:
	if _url == "":
		return
	_ws.poll()
	var state := _ws.get_ready_state()
	if state == WebSocketPeer.STATE_CLOSED:
		_joined = false          # 끊기면 일정 시간 뒤 다시 접속
		_retry_in -= delta
		if _retry_in <= 0.0:
			_retry_in = RETRY_SEC
			_connect()
		return
	if state != WebSocketPeer.STATE_OPEN:
		return
	while _ws.get_available_packet_count() > 0:
		_handle(_ws.get_packet().get_string_from_utf8())


func _handle(msg: String) -> void:
	if msg == "2":                          # ping → pong (안 보내면 서버가 약 45초 뒤 끊음)
		_ws.send_text("3")
	elif msg.begins_with("40"):             # 네임스페이스 접속 완료
		_joined = true
	elif msg.begins_with("44"):             # 네임스페이스 접속 거부
		_ws.close()
	elif msg.begins_with("42"):             # 이벤트 ["이름", 데이터]
		var arr = JSON.parse_string(msg.substr(2))
		if arr is Array and arr.size() >= 2 and arr[0] is String:
			event_received.emit(arr[0], arr[1])
	elif msg.begins_with("0"):              # Engine.IO 열림 → 기본 네임스페이스 접속 요청
		_ws.send_text("40")
