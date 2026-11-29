# LOST SIGNAL 랭킹 서버 — 통합 계약서

게임(Godot) · 서버(FastAPI + Socket.IO) · DB가 주고받는 모든 데이터의 약속이다.
**이 문서와 `server/app/contract.py`가 기준**이며, 둘은 항상 같은 PR에서 함께 고친다.

| 담당 | 맡는 것 | 주로 만지는 파일 |
|---|---|---|
| Godot·LLM | 게임 로직, 서버 호출 클라이언트, 게임 이벤트 연결, 랭킹 UI | `scripts/*.gd`, `scripts/net/` |
| 서버 | REST 라우트, Socket.IO 처리·브로드캐스트 | `server/app/main.py` |
| DB·통합 | 스키마, DB 함수, 이 계약서, 가짜 서버, 통합 점검 | `server/schema.sql`, `server/app/db.py`, `server/app/contract.py`, `server/tools/mock_server.py`, `server/tools/integration_check.py` |

규칙: **서버는 SQL을 직접 쓰지 않고 `app.db`의 함수만 호출한다.**

> 저장소 루트의 `app/`·`native/`(C 코어 방탈출 서버, `app/README.md`)는 이 계약과 별개다.

---

## 1. 공통 규칙

- 모든 본문은 UTF-8 JSON. 시간은 **초(float)**, 배터리는 **% (0~100)**.
- 시각 문자열은 **UTC ISO 8601** (`2026-11-29T11:19:40.023Z`). 화면에 보일 때는 각자 현지 시간으로 바꾼다.
- 정수 필드(`run_id`, `orders`)에 `3.0` 같은 float가 와도 받아 준다 (Godot의 `JSON.parse_string`은 숫자를 전부 float로 돌려준다).
- REST 오류 응답은 FastAPI 기본 형식 `{"detail": ...}` (422는 `detail`이 배열일 수 있음).

| 상태 | 뜻 |
|---|---|
| 403 | 다른 조종사가 쓰는 이름 (토큰이 없거나 다름) |
| 404 | 없는 run |
| 409 | 이미 끝난 run (종료를 두 번 보냄 → 클라이언트는 "이미 기록됨"으로 처리) |
| 422 | 값이 잘못됨 (범위, 모르는 값, 서버 시계보다 앞선 시간, 검증 실패 — 4장) |

## 2. 한 판의 흐름

```
첫 명령   ──POST /api/runs────────────────► run_id, token?  (서버가 판 시작 시각을 기록)
진행 중   ──POST /api/runs/{id}/events ×N─► run:news 내용   → 모든 접속자에게 run:news
게임 종료 ──POST /api/runs/{id}/finish────► {rank}          → 모두에게 run:news(win/dead)
                                                           → 승리면 모두에게 leaderboard:update
랭킹 화면 ──GET /api/leaderboard──────────► {mode, rows}
```

게임 → 서버는 모두 **REST**다 (응답으로 성공 여부를 확실히 알 수 있음). Socket.IO는 서버 → 게임 방향 소식을 받는 데만 쓴다.
`run:event` Socket.IO 이벤트도 하위 호환으로 계속 받는다 (5장).

## 3. REST

### `POST /api/runs` — 판 시작
```json
{"player": "하늘", "model": "qwen2.5:3b", "version": "0.2", "token": "저장해 둔 토큰 (처음이면 생략)"}
```
- `player` 1~16자 (앞뒤 공백 제거, 대소문자 무시로 같은 사람), `model` ≤64자(기본 `""`), `version` ≤16자(기본 `"dev"`), `token` ≤64자
- 응답 `200 {"run_id": 17, "token": "..."|null}`
  - 처음 쓰는 이름이면 서버가 **토큰을 발급**한다 (`token`이 문자열). 게임은 이름별로 저장해 두고 다음부터 같이 보낸다.
  - 이미 주인이 있는 이름인데 토큰이 없거나 다르면 **403**. 게임은 안내만 하고 그 판은 기록 없이 진행한다.
- 판은 **조종사가 첫 명령을 보낼 때** 만든다. 서버가 꺼져 있어 실패하면 그 판은 기록 없이 진행한다.
- **시간 기준:** 게임은 응답을 받은 순간의 `elapsed`를 `run_start`로 저장하고, 이후 보내는 모든 시간(`time_sec`, `t_sec`)은 **`elapsed - run_start`** 로 보낸다.

### `POST /api/runs/{run_id}/events` — 진행 이벤트
```json
{"type": "keycard", "t_sec": 51.33, "room": "영안실", "battery": 71.5}
```
- `type`: `room_enter`(방 진입) / `keycard`(카드키 획득) / `exit_open`(비상구 열림) / `battery_low`(배터리 30%·15% 경고)
- `t_sec`: 판 시작부터 잰 시간 (서버 시계 + 5초보다 크면 422), `room`: 방 이름(≤64자, 없으면 `""`), `battery`: 0~100 또는 `null`
- 응답 `200` = 모두에게 보낸 `run:news` 내용. 오류는 404 / 409 / 422.
- 게임은 판 생성 직후 현재 방으로 `room_enter`(t_sec 0)를 한 번 보낸다.

### `POST /api/runs/{run_id}/finish` — 판 종료
```json
{"result": "win", "time_sec": 312.4, "llm_wait_sec": 95.1, "battery": 41.5, "orders": 18, "mode": "llm"}
```
| 필드 | 설명 |
|---|---|
| `result` | `"win"` / `"dead"` |
| `time_sec` | 판 시작부터 잰 시간 = `elapsed - run_start` (0~86400). **참고용** — 랭킹은 서버가 잰 시간을 쓴다 |
| `llm_wait_sec` | 그중 LLM 응답을 기다린 시간 합계 (기본 0, `time_sec` 이하). 참고용 |
| `battery` | 남은 배터리 0~100 |
| `orders` | 조종사가 보낸 명령 수 (`/` 명령 제외) |
| `mode` | 한 판에서 **한 턴이라도** 오프라인 해석기로 처리했으면 `"offline"`, 아니면 `"llm"` |

- 응답 `200 {"rank": 3}` — 승리면 그 플레이어의 해당 모드 순위(개인 최고 기록 기준), 패배면 `null`
- 승리 검증 실패는 422 (4장). 패배는 시간 상한만 검사한다.

### `GET /api/leaderboard?mode=llm&limit=10`
- `mode` = `llm`(기본) / `offline`, `limit` 1~100 (기본 10)
```json
{"mode": "llm", "rows": [
  {"rank": 1, "run_id": 42, "name": "하늘", "play_sec": 157.5, "battery": 9.0,
   "orders": 14, "model": "qwen2.5:3b", "ended_at": "2026-11-29T11:19:40.023Z"}
]}
```
`play_sec` = 서버가 잰 판 시간 (0.1초 단위).

### `GET /api/stats?mode=llm` (선택)
```json
{"mode": "llm", "finished": 12, "wins": 7, "deaths": 5, "clear_rate": 0.583,
 "avg_win_play_sec": 231.2, "death_rooms": [{"room": "영안실", "deaths": 3}]}
```
`mode`를 빼면 전체. `death_rooms`는 패배한 판의 마지막 방 기준.

### `GET /api/health`
`{"ok": true, "min_win_sec": 60.0}` — 서버가 켜져 있는지 확인용.

## 4. 랭킹 규칙과 기록 검증

1. 모드(`llm` / `offline`)별로 따로 매긴다. 오프라인 해석기는 `D1` 같은 ID를 직접 입력할 수 있어 훨씬 쉽기 때문.
2. 플레이어마다 **최고 기록 1개**만 랭킹에 오른다.
3. 정렬: **서버가 잰 판 시간**(판 생성 ~ 종료 요청) 짧은 순 → **남은 배터리** 많은 순 → **명령 수** 적은 순
4. 세 값이 모두 같으면 같은 순위(1, 1, 3…), 표시는 먼저 달성한 사람이 위.

LLM 대기 시간은 순위 계산에서 **빼지 않는다**. 예전에는 뺐지만, 그 값은 게임이 보고하는 것이라
부풀려 보내면 플레이 시간을 마음대로 줄일 수 있었다. 대신 모델이 화면에 함께 표시된다.

승리 기록은 아래를 모두 통과해야 한다 (아니면 422).

| 검사 | 기준 |
|---|---|
| 최소 시간 | 서버 시간 ≥ `LOST_SIGNAL_MIN_WIN_SEC` (기본 60초. 자동 플레이 최단 경로가 82초) |
| 게임 순서 | `keycard` → `exit_open` 이벤트가 이 순서로 기록돼 있음 |
| 시계 | 이벤트 `t_sec`, 종료 `time_sec`가 서버가 잰 경과 시간 + 5초 이하 |
| 배터리 | 진행 중 이벤트로 보고한 배터리 최솟값 + 0.5 이하, 그리고 `LOST_SIGNAL_MAX_WIN_BATTERY`(기본 70%) 이하 |

한계: 게임이 클라이언트에서 돌기 때문에, 이벤트를 그럴듯하게 꾸며 실제 시간만큼 기다렸다 보내는 조작은 막지 못한다.

구현: `server/app/db.py`의 `finish_run`·`_check_win`, `server/schema.sql`의 `v_leaderboard` 뷰.

## 5. Socket.IO

- 주소: 서버와 같은 호스트·포트, 기본 네임스페이스 `/` (예: `http://127.0.0.1:8000`)
- 서버는 python-socketio (Engine.IO v4 / Socket.IO v5 프로토콜)

| 방향 | 이벤트 | 내용 |
|---|---|---|
| 서버 → 전체 | `run:news` | `{"run_id", "name", "type", "room", "battery", "t_sec", "rank"}` |
| 서버 → 전체 | `leaderboard:update` | `GET /api/leaderboard` 응답과 같은 `{"mode", "rows"}` (TOP 10) |
| 게임 → 서버 (하위 호환) | `run:event` | `{"run_id", "type", "t_sec", "room", "battery"}`, ack `{"ok": true}` 또는 `{"ok": false, "code", "error"}` |

`run:news`
- REST 이벤트·종료로 생긴 소식은 **보낸 게임에게도** 간다. 게임은 `run_id`가 자기 것이면 무시한다.
- `run:event`로 보낸 소식은 보낸 사람에게 오지 않는다 (가짜 서버는 혼자 시험할 수 있게 본인에게도 보냄).
- 판 종료 때는 `type: "win"|"dead"`, `room`은 마지막으로 기록된 방, `t_sec`는 서버 시간, `rank`는 승리 순위.

### Godot에서 받기 (`scripts/net/socket_client.gd`)

Godot에는 Socket.IO 클라이언트가 없어서 내장 `WebSocketPeer`로 아래 프레임만 처리한다.
순서는 `server/tools/integration_check.py` [7]번 단계에서 실제 서버로 검증한다.

| 순서 | 받음 / 보냄 | 프레임 |
|---|---|---|
| 1 | 접속 | `ws://호스트:포트/socket.io/?EIO=4&transport=websocket` |
| 2 | 받음 | `0{"sid":...,"pingInterval":25000,...}` → `40` 보냄 |
| 3 | 받음 | `40{"sid":...}` → 접속 완료 |
| 4 | 받음 | `42["run:news",{...}]`, `42["leaderboard:update",{...}]` |
| 항상 | 받음 | `2` → 바로 `3` 보냄 (안 보내면 약 45초 뒤 끊김) |

끊기면 5초마다 다시 접속한다.

## 6. 게임 쪽 구현 위치

| 할 일 | 위치 |
|---|---|
| REST 호출 | `scripts/net/ranking_client.gd` (`RankingClient`) |
| 소식 받기 | `scripts/net/socket_client.gd` (`SocketClient`) |
| 판 생성 (첫 명령 때) | `scripts/game.gd` `submit_order()` → `_start_run()` |
| `room_enter` / `keycard` / `exit_open` | `robot.gd`의 `room_entered`·`keycard_taken`, `level_builder.gd`의 `exit_opened` 시그널 → `game.gd` `_send_event()` |
| `battery_low` | `scripts/game.gd` `_drain()`의 30%·15% 경고 |
| 종료 | `scripts/game.gd` `_win()` / `_lose()` → `_finish_run()` |
| `orders`, `llm_wait_sec`, `mode` 집계 | `scripts/game.gd` `submit_order()` |
| 이름·토큰·서버 주소 저장 | `user://settings.cfg`의 `[ranking]` 섹션 |

게임 명령: `/name 이름`, `/rank [llm|offline]`, `/server 주소|off`, `/news on|off`.
`--autotest` 실행은 `--ranking-server=URL --ranking-name=이름` 인자가 있을 때만 서버를 쓰고, 설정 파일을 건드리지 않는다.

## 7. 서버 (`server/app/main.py`)

- `create_app(echo_to_sender=False, chatter_sec=0)`이 앱을 만들고, `asgi_app = create_app()`을 uvicorn으로 띄운다.
- 시작할 때 `init_db()`·`abandon_stale_runs()`, 이후 10분마다 오래된 판 정리.
- DB 호출은 모두 `asyncio.to_thread`. 예외 → 상태: NotFound 404, Forbidden 403, Conflict 409, ValueError 422.
- 가짜 서버(`tools/mock_server.py`)는 같은 `create_app`을 임시 DB, 검증 완화, `echo_to_sender=True`로 띄운다.

### `app.db` 함수 목록

| 함수 | 돌려주는 값 | 예외 |
|---|---|---|
| `init_db()` | — (스키마 1 DB면 자동으로 옮김) | |
| `create_run(player, model="", version="dev", token=None)` | `{"run_id", "token"}` | Forbidden, ValueError |
| `get_run(run_id)` | dict (`player`, `status`, `server_sec`, `last_room` …) 또는 None | ValueError |
| `add_event(run_id, type, t_sec, room="", battery=None)` | `run:news` 내용 dict | NotFound, Conflict, ValueError |
| `finish_run(run_id, result, time_sec, llm_wait_sec, battery, orders, mode)` | 순위 또는 None | NotFound, Conflict, ValueError |
| `get_leaderboard(mode="llm", limit=10)` | 행 dict 리스트 | ValueError |
| `get_player_rank(player, mode="llm")` | 행 dict 또는 None | ValueError |
| `get_stats(mode=None)` | 통계 dict | ValueError |
| `abandon_stale_runs(max_age_minutes=180)` | 정리한 개수 | |

## 8. 계약을 바꿀 때

1. 이 문서와 `server/app/contract.py`를 같은 PR에서 고친다 (필요하면 `db.py`·`schema.sql`도).
2. `server/tools/integration_check.py`를 맞춰 고친다 (가짜 서버는 실제 서버를 그대로 쓰므로 따로 고칠 필요 없음).
3. 가짜 서버와 실제 서버 양쪽에서 `integration_check.py`가 PASS인지, 게임 자동 플레이가 실제 서버 기본 설정에서 PASS인지 확인하고 팀원에게 알린다.
