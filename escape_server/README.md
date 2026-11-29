# 방탈출 게임 서버 (C 게임 코어 + Python socket.io, 싱글 플레이)

> 이 문서는 저장소 루트의 `escape_server/`·`native/`(C 코어 방탈출 서버)에 대한 설명이다. 아래 명령은 **저장소 루트**에서 실행한다.
> LOST SIGNAL 게임 설명은 루트 [`README.md`](../README.md), 랭킹 서버는 [`server/`](../server/README.md)를 본다.

게임 규칙(퍼즐 판정, 인벤토리, 시간, 힌트, 점수)은 **C**로 작성했고,
Godot 클라이언트와의 통신은 **python-socketio**(오픈소스)가 맡는다.
Python은 ctypes 로 C 라이브러리(`escape.dll`)를 호출한다.

```
Godot --socket.io--> [Python: FastAPI + python-socketio] --ctypes--> [C: escape.dll 게임 코어]
```

## 실행 (Windows)

1. Python 설치: https://www.python.org/downloads/ (설치 첫 화면에서 **Add python.exe to PATH** 체크) 후 PowerShell 을 새로 연다.
2. 프로젝트 폴더에서:
   ```
   python -m pip install -r requirements-dev.txt
   python -m uvicorn escape_server.main:app --reload --port 8000
   ```
3. 브라우저에서 http://localhost:8000/health 가 열리면 성공.
4. (선택) 새 PowerShell 에서 Godot 없이 한 판 테스트: `python scripts/play_demo.py`

`native/escape.dll` 은 **Windows 64비트용으로 미리 빌드**되어 있다. 32비트 Python 이면 로드되지 않으니 64비트 Python 을 쓸 것.

## C 코드를 수정했다면 다시 빌드

| 환경 | 방법 |
|---|---|
| Windows (MSYS2/MinGW gcc 필요) | `cd native` 후 `build.bat` |
| Linux / macOS / MSYS2 | `cd native` 후 `make` |
| C 단위 테스트 | `cd native` 후 `make test` |

다른 위치의 라이브러리를 쓰려면 환경변수 `ESCAPE_LIB` 에 경로를 지정한다.

## 구조
```
native/                  <- C 게임 코어
├── escape.h             공개 API (Python 과의 약속)
├── escape.c             게임 규칙 구현
├── scenario_data.c      방/퍼즐/아이템/힌트 데이터  <- 새 방은 여기에 추가
├── scenario_data.h      시나리오 구조체 정의
├── tests/test_core.c    C 단위 테스트
├── Makefile, build.bat  빌드
└── escape.dll           Windows x64 미리 빌드본
escape_server/           <- Python 서버
├── main.py              진입점 (Repository / HintProvider 를 갈아끼우는 지점)
├── sockets.py           Socket.IO 이벤트 핸들러
├── native.py            ctypes 바인딩 (escape.h 구조체와 1:1 대응)
├── engine.py            C 코어를 감싼 GameSession
├── manager.py           세션 보관, 재접속, 시간 초과 감시
├── repository.py        저장소 인터페이스  <- DB 담당자가 구현
├── hints.py             힌트 제공자        <- LLM 담당자가 연결
├── schemas.py, models.py, scenario.py, config.py
└── routers/api.py       REST (health, scenarios, leaderboard)
docs/EVENTS.md           Godot 담당자에게 줄 이벤트 명세
```

## 팀 연동 포인트
- **Godot/LLM 담당**: `docs/EVENTS.md` 공유. LLM 힌트는 `hints.py` 의 `LLMHintProvider(llm_call=...)` 에 `async def(prompt) -> str` 를 넘기면 되고, 실패하면 C 코어의 기본 힌트로 자동 폴백된다.
- **DB/통합 담당**: `repository.py` 의 `GameRepository` 를 구현해서 `main.py` 의 `InMemoryRepository()` 만 교체.

## 새 방 만들기
`native/scenario_data.c` 에 `ScenarioDef` 를 추가하고 `g_scenarios[]` 에 등록한 뒤 다시 빌드한다. 오브젝트 id 는 Godot 씬의 오브젝트 id 와 맞춘다.

## 테스트
```
python -m pytest        # Python <-> C 통합 테스트 (루트의 pytest.ini 가 tests/ 만 돌린다)
cd native && make test  # C 단위 테스트
```
랭킹 DB 테스트는 `server/` 폴더에서 따로 돌린다: `cd server && python -m pytest`
