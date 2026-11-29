# Socket.IO 이벤트 명세 (Godot ↔ 서버)

접속 주소: `ws://<host>:8000/socket.io/` (Socket.IO v4 / EIO4)
모든 payload 는 JSON 객체. **정답 판정은 전부 서버가 한다.** 클라이언트는 "무엇을 했는지"만 보낸다.

## 클라이언트 → 서버

| 이벤트 | payload | 설명 |
|---|---|---|
| `start_game` | `{"scenario_id": "study_room", "player_name": "홍길동"}` | 새 게임 시작 (둘 다 생략 가능) |
| `resume_game` | `{"session_id": "..."}` | 연결이 끊겼다가 같은 게임 이어하기 |
| `interact` | `{"object_id": "bookshelf"}` | 오브젝트 조사 |
| `use_item` | `{"item_id": "key", "target_id": "door"}` | 인벤토리 아이템을 오브젝트에 사용 |
| `submit_answer` | `{"puzzle_id": "p_drawer", "answer": "0427"}` | 비밀번호/정답 입력 (오답 시 시간 감소) |
| `request_hint` | `{}` | 힌트 요청 (쿨다운 있음, 사용 횟수는 점수에 반영) |
| `get_state` | `{}` | 현재 상태 다시 받기 |

## 서버 → 클라이언트

| 이벤트 | payload | 설명 |
|---|---|---|
| `game_started` | `{session_id, scenario{id,title,intro,time_limit_sec}, objects[{id,name}], state}` | 시작 응답. **session_id 는 저장해 둘 것** (재접속용) |
| `action_result` | `{action, ok, message, data}` | 행동 결과. `message` 는 그대로 화면에 출력 가능 |
| `state_update` | `{session_id, scenario_id, status, remaining_seconds, inventory[], solved_puzzles[], hints_used}` | 행동 직후마다 오는 전체 상태 스냅샷 |
| `hint` | `{puzzle_id, level, text}` | 힌트 내용 |
| `game_over` | `{status: "cleared" or "failed", score, elapsed_sec, hints_used}` | 탈출 성공 / 시간 초과 |
| `error` | `{code, message}` | 잘못된 payload, 세션 없음 등 |

### `action_result.data` 필드 (있을 때만)
- `gained_item`: `{id, name, description}` 아이템 획득
- `puzzle`: `{id, kind, prompt}` 이 오브젝트에 아직 안 풀린 퍼즐이 있음 (kind: `code` | `item`) → 비밀번호 UI를 띄울 시점
- `solved_puzzle`: 방금 푼 퍼즐 id
- `cleared`: true 면 탈출 성공
- `code`: ok=false 일 때 실패 이유 (`wrong_answer`, `wrong_item`, `not_in_inventory`, `hint_cooldown`, `game_over` ...)
- `penalty_sec`: 오답으로 깎인 시간

## 클라이언트 구현 팁
- 남은 시간은 클라이언트가 `remaining_seconds` 를 받은 시점부터 로컬로 카운트다운하고, **`state_update` 가 올 때마다 서버 값으로 보정**한다. 시간 초과 판정은 서버가 하고 `game_over` 로 알려준다.
- Godot 는 Socket.IO 공식 지원이 없다. 애드온(godot-socketio 계열)을 쓰거나, 안 맞으면 팀과 상의해서 이벤트 구조를 유지한 채 WebSocket 으로 바꿀 수 있다.

## 예시 흐름
```
C→S start_game {"player_name":"A"}
S→C game_started {...}
C→S interact {"object_id":"bookshelf"}
S→C action_result {ok:true, message:"...쪽지가...", data:{gained_item:{id:"note",...}}}
S→C state_update {...}
C→S submit_answer {"puzzle_id":"p_drawer","answer":"0427"}
S→C action_result {ok:true, data:{solved_puzzle:"p_drawer", gained_item:{id:"key"}}}
C→S use_item {"item_id":"key","target_id":"door"}
S→C action_result {ok:true, data:{cleared:true}}
S→C state_update ...
S→C game_over {status:"cleared", score:3835, ...}
```
