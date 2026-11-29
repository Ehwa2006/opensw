# server/ — 랭킹 서버와 DB

랭킹 서버·DB 관련 코드는 **전부 이 `server/` 폴더 안에만** 있다. 바깥 폴더(`scripts/`, `tools/`, `assets/` …)는 Godot 게임 코드다.
계약(요청·응답·이벤트 형식)은 [`API.md`](API.md)를 기준으로 한다.
빈 파일 `.gdignore`가 있어서 Godot 에디터는 이 폴더(가상환경 `.venv` 포함)를 통째로 건너뛴다.

```
server/
  API.md                    팀 통합 계약서 (REST, Socket.IO, 랭킹 규칙, 연결 가이드)  ← DB·통합
  schema.sql                DB 스키마 (players, runs, run_events, v_leaderboard 뷰)  ← DB·통합
  app/db.py                 DB 함수 — 서버는 SQL 대신 이것만 호출                       ← DB·통합
  app/contract.py           API 요청·응답 형식 (pydantic) — 서버·가짜 서버가 같이 사용  ← DB·통합
  app/main.py               FastAPI + Socket.IO 서버                                   ← 서버
  tests/                    DB 테스트 (pytest)                                         ← DB·통합
  seed.py                   시연용 샘플 데이터                                          ← DB·통합
  tools/mock_server.py      가짜 서버 (실제 서버 + 임시 DB, Godot 개발용)               ← DB·통합
  tools/integration_check.py 계약대로 동작하는지 처음부터 끝까지 점검                   ← DB·통합
```

## 준비

```bash
cd server
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## 자주 쓰는 명령 (server/ 폴더에서)

```bash
python -m pytest                      # DB 테스트
python seed.py --reset                # 데모 데이터로 DB 새로 만들기 (data/lost_signal.db)
uvicorn app.main:asgi_app --port 8000 # 실제 서버 실행
```

```bash
# Godot 개발용 가짜 서버 = 실제 서버 + 임시 DB(끄면 사라짐) + 검증 완화.
# --chatter 15: 15초마다 가짜 '다른 조종사' 소식
python tools/mock_server.py --port 8000 --chatter 15

# 통합 점검: 가짜 서버나 실제 서버를 띄워 둔 상태에서
python tools/integration_check.py --url http://127.0.0.1:8000
```

실제 서버를 점검할 때는 테스트용 DB를 쓰고 빠른 클리어도 받도록 검증을 풀어서 띄운다 (진짜 랭킹을 더럽히지 않도록):

```bash
LOST_SIGNAL_DB=/tmp/it.db LOST_SIGNAL_MIN_WIN_SEC=0 LOST_SIGNAL_MAX_WIN_BATTERY=100 \
    uvicorn app.main:asgi_app --port 8000
```

게임까지 이어서 확인하려면 (저장소 루트에서, 실제 서버 기본 설정 그대로 띄운 상태):

```bash
godot --headless -s res://tools/autoplay_test.gd -- --autotest \
    --ranking-server=http://127.0.0.1:8000 --ranking-name=AUTO
# → 82초쯤 걸려 탈출하고, "RANKING { ok: true ... rank: 1 }" / "AUTOPLAY PASS"
```

## 환경변수

| 이름 | 기본값 | 설명 |
|---|---|---|
| `LOST_SIGNAL_DB` | `server/data/lost_signal.db` | DB 파일 경로 |
| `LOST_SIGNAL_MIN_WIN_SEC` | `60` | 서버가 잰 시간으로 이보다 빠른 클리어는 거부 (자동 플레이 최단 경로가 82초) |
| `LOST_SIGNAL_MAX_WIN_BATTERY` | `70` | 승리 시 남은 배터리가 이보다 많으면 거부 (자동 플레이 경로는 56.6% 남음) |

## 기록 검증 (조작 방지)

게임이 클라이언트에서 돌기 때문에 완벽히 막을 수는 없지만, 아래는 서버가 막는다.

| 조작 | 막는 방법 |
|---|---|
| `llm_wait_sec`를 부풀려 플레이 시간 줄이기 | 랭킹 시간은 **서버가 잰 시간**(판 생성 ~ 종료 요청). 게임이 보낸 시간은 참고용 |
| 게임 진행 없이 바로 승리 보내기 | `keycard` → `exit_open` 이벤트가 이 순서로 있어야 승리 인정 |
| 실제보다 빠른 시간 | 이벤트 `t_sec`·종료 `time_sec`가 서버 시계보다 앞서면 422, 최소 클리어 시간 |
| 배터리 부풀리기 | 진행 중 보고한 배터리 최솟값보다 많거나, 상한(70%)보다 많으면 422 |
| 남의 이름으로 기록 | 이름을 처음 쓸 때 토큰 발급, 이후 같은 토큰이 있어야 그 이름으로 판 생성 (403) |

남는 한계: 이벤트 자체를 그럴듯하게 꾸며서 실제 시간만큼 기다렸다가 보내는 조작은 막지 못한다.

## 스키마 1 DB 옮기기

예전 버전으로 만든 `data/lost_signal.db`가 있으면 서버를 켤 때 자동으로 스키마 2로 옮긴다 (기록 유지).
예전 이름에는 토큰이 없으므로, 그 이름을 **먼저 쓰는 사람**에게 토큰이 발급된다. 시연 전에는 `python seed.py --reset` 권장.

## 수업 시연

노트북 한 대에서 `uvicorn app.main:asgi_app --host 0.0.0.0 --port 8000`으로 띄우면
같은 와이파이의 다른 PC는 `http://<그 노트북 IP>:8000`으로 접속할 수 있다.
