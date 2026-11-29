"""LOST SIGNAL 랭킹 DB 계층 (DB·통합 담당).

서버 담당은 SQL을 직접 쓰지 않고 이 모듈의 함수만 호출한다. 계약 문서: server/API.md

사용 규칙
- 서버 시작 시 `init_db()`, 이어서 `abandon_stale_runs()`를 한 번 호출한다.
- 모든 함수는 동기 함수다. async 코드(FastAPI async 라우트, Socket.IO 핸들러)에서는
  `await asyncio.to_thread(db.함수, ...)`로 호출한다.
- 호출마다 연결을 새로 열고 닫으므로 여러 스레드에서 동시에 불러도 안전하다.
- 예외 → HTTP 상태: NotFound → 404, Forbidden → 403, Conflict → 409, ValueError → 422

기록 검증 (게임이 보낸 값을 그대로 믿지 않는다)
- 랭킹 시간은 게임이 보낸 time_sec가 아니라 서버가 잰 server_sec(판 생성 ~ 종료 요청)이다.
  LLM 대기 시간도 클라이언트가 보고하는 값이라 순위 계산에서 빼지 않는다.
- 승리는 keycard → exit_open 이벤트가 이 순서로 기록돼 있어야 인정된다.
- 이벤트의 t_sec, 종료의 time_sec는 서버 시계보다 앞설 수 없다 (CLOCK_MARGIN_SEC 여유).
- 종료 배터리는 이벤트로 보고된 배터리 최솟값보다 클 수 없고, MAX_WIN_BATTERY 이하여야 한다.
- 이름은 처음 쓴 사람에게 토큰을 발급하고, 같은 이름으로 판을 만들려면 그 토큰이 있어야 한다.
한계: 게임이 클라이언트에서 돌기 때문에 조작을 완전히 막지는 못한다. 위 검증은
"실제로 흐른 시간보다 빠른 기록", "게임 순서를 건너뛴 기록", "남의 이름으로 남긴 기록"을 막는다.

설정 (환경변수)
- LOST_SIGNAL_DB: DB 파일 경로 (기본 server/data/lost_signal.db)
- LOST_SIGNAL_MIN_WIN_SEC: 서버 시간으로 이보다 빠른 클리어는 거부 (기본 60초, 통합 점검 때는 0)
- LOST_SIGNAL_MAX_WIN_BATTERY: 승리 시 남은 배터리 상한 (기본 70%)
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

SERVER_DIR = Path(__file__).resolve().parent.parent
SCHEMA_PATH = SERVER_DIR / "schema.sql"
SCHEMA_VERSION = 2

RESULTS = ("win", "dead")
MODES = ("llm", "offline")
EVENT_TYPES = ("room_enter", "keycard", "exit_open", "battery_low")
NAME_MAX = 16
TEXT_MAX = 64          # model, room, token
VERSION_MAX = 16
TIME_MAX = 86400.0
ORDERS_MAX = 100000
LEADERBOARD_MAX = 100

# 게임이 보고한 시간이 서버 시계로 잰 경과 시간보다 이만큼 넘게 길면 거부 (네트워크 지연 여유)
CLOCK_MARGIN_SEC = 5.0
# 맵을 실제로 돌아다니려면 최소 이만큼은 걸린다 (서버 시간 기준).
# 자동 플레이 테스트(tools/autoplay_test.gd, 명령 즉시 입력·LLM 없음)가 82.4초 걸려서 그보다 낮게 잡았다.
MIN_WIN_SEC = float(os.environ.get("LOST_SIGNAL_MIN_WIN_SEC", "60"))
# 카드키를 들고 비상구까지 가는 경로만으로도 배터리가 꽤 닳는다 → 이보다 많이 남으면 거부.
# 자동 플레이 테스트의 경로로 탈출하면 56.6%가 남는다. 더 짧은 경로를 고려해 여유를 두었다.
MAX_WIN_BATTERY = float(os.environ.get("LOST_SIGNAL_MAX_WIN_BATTERY", "70"))
# 종료 배터리가 이벤트로 보고된 최솟값보다 이만큼까지는 커도 봐준다 (반올림 오차)
BATTERY_MARGIN = 0.5

_db_path = Path(os.environ.get("LOST_SIGNAL_DB", SERVER_DIR / "data" / "lost_signal.db"))

TS_FORMAT = "%Y-%m-%dT%H:%M:%fZ"     # UTC ISO 8601
_NOW = f"strftime('{TS_FORMAT}', 'now')"
_ELAPSED = "(julianday('now') - julianday(r.started_at)) * 86400.0"
_LAST_ROOM = """COALESCE((SELECT e.room FROM run_events e
                          WHERE e.run_id = r.id AND e.room <> ''
                          ORDER BY e.t_sec DESC, e.id DESC LIMIT 1), '')"""


class NotFound(Exception):
    """해당 run이 없음 → HTTP 404"""


class Forbidden(Exception):
    """다른 사람이 쓰는 이름 (토큰 불일치) → HTTP 403"""


class Conflict(Exception):
    """이미 끝난 run에 다시 기록하려 함 → HTTP 409"""


# ---------------------------------------------------------------- 연결

def configure(path: str | Path) -> None:
    """DB 파일 경로를 바꾼다 (테스트·시드용). 그 다음 init_db()를 호출할 것."""
    global _db_path
    _db_path = Path(path)


def db_path() -> Path:
    return _db_path


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    con = sqlite3.connect(_db_path, timeout=5.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def init_db() -> None:
    """테이블·뷰를 만든다. 이미 있으면 그대로 두고, 예전 스키마면 옮긴다."""
    _db_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect() as con:
        con.execute("PRAGMA journal_mode = WAL")  # 읽기(랭킹 조회)와 쓰기를 동시에
        version = con.execute("PRAGMA user_version").fetchone()[0]
        has_tables = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'runs'").fetchone()
        if has_tables and version < 2:
            _migrate_v1(con)
        con.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _migrate_v1(con: sqlite3.Connection) -> None:
    """스키마 1 → 2: 토큰·server_sec 열 추가, 시각을 ISO 8601(UTC, Z)로 변환."""
    con.executescript("""
        DROP VIEW IF EXISTS v_leaderboard;
        ALTER TABLE players ADD COLUMN token_hash TEXT;
        ALTER TABLE runs ADD COLUMN server_sec REAL;
        UPDATE runs SET server_sec = time_sec WHERE status IN ('win', 'dead');
    """)
    for table, cols in (("players", ("created_at",)), ("runs", ("started_at", "ended_at")),
                        ("run_events", ("created_at",))):
        for col in cols:
            con.execute(f"""UPDATE {table} SET {col} = replace({col}, ' ', 'T') || 'Z'
                            WHERE {col} IS NOT NULL AND {col} NOT LIKE '%Z'""")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- 입력 검증

def _text(value: Any, field: str, max_len: int, *, required: bool = False) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field}: 문자열이어야 합니다")
    v = value.strip()
    if required and not v:
        raise ValueError(f"{field}: 비어 있으면 안 됩니다")
    if len(v) > max_len:
        raise ValueError(f"{field}: 최대 {max_len}자입니다")
    if any(ord(ch) < 32 for ch in v):
        raise ValueError(f"{field}: 제어 문자는 쓸 수 없습니다")
    return v


def _number(value: Any, field: str, lo: float = 0.0, hi: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field}: 숫자여야 합니다")
    v = float(value)
    if math.isnan(v) or math.isinf(v):
        raise ValueError(f"{field}: 올바른 숫자가 아닙니다")
    if v < lo or (hi is not None and v > hi):
        raise ValueError(f"{field}: {lo} ~ {hi if hi is not None else '∞'} 범위여야 합니다")
    return v


def _int(value: Any, field: str, lo: int = 0, hi: int | None = None) -> int:
    # Godot의 JSON.parse_string은 숫자를 전부 float로 돌려주므로 3.0 같은 값도 허용한다
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field}: 정수여야 합니다")
    if value < lo or (hi is not None and value > hi):
        raise ValueError(f"{field}: {lo} ~ {hi if hi is not None else '∞'} 범위여야 합니다")
    return value


def _choice(value: Any, field: str, options: tuple[str, ...]) -> str:
    if value not in options:
        raise ValueError(f"{field}: {', '.join(options)} 중 하나여야 합니다")
    return value


# ---------------------------------------------------------------- 한 판 기록

def create_run(player: str, model: str = "", version: str = "dev",
               token: str | None = None) -> dict:
    """판 시작 시 호출. {"run_id": 새 판 번호, "token": 새로 발급한 토큰 또는 None}을 돌려준다.

    - 처음 쓰는 이름(또는 주인 없는 이름)이면 토큰을 새로 발급한다. 게임은 이 토큰을 저장해 둔다.
    - 이미 주인이 있는 이름이면 같은 토큰을 보내야 한다. 다르거나 없으면 Forbidden.
    """
    name = _text(player, "player", NAME_MAX, required=True)
    model = _text(model, "model", TEXT_MAX)
    version = _text(version, "version", VERSION_MAX) or "dev"
    token = _text(token, "token", TEXT_MAX) or None
    issued = None
    with _connect() as con:
        row = con.execute("SELECT id, token_hash FROM players WHERE name = ?", (name,)).fetchone()
        if row is None:
            issued = secrets.token_urlsafe(18)
            pid = con.execute(f"INSERT INTO players (name, token_hash, created_at) VALUES (?, ?, {_NOW})",
                              (name, _hash(issued))).lastrowid
        elif row["token_hash"] is None:
            issued = secrets.token_urlsafe(18)
            pid = row["id"]
            con.execute("UPDATE players SET token_hash = ? WHERE id = ?", (_hash(issued), pid))
        else:
            if token is None or not hmac.compare_digest(_hash(token), row["token_hash"]):
                raise Forbidden(f"'{name}'은(는) 다른 조종사가 쓰는 이름입니다")
            pid = row["id"]
        # 시각은 직접 넣는다 (스키마 1에서 옮긴 DB는 열 기본값이 예전 형식이라서)
        cur = con.execute(f"INSERT INTO runs (player_id, model, version, started_at) VALUES (?, ?, ?, {_NOW})",
                          (pid, model, version))
        return {"run_id": int(cur.lastrowid), "token": issued}


def get_run(run_id: int) -> dict | None:
    """run 하나의 정보. last_room = 마지막으로 기록된 방 이름 (없으면 '')."""
    run_id = _int(run_id, "run_id", 1)
    with _connect() as con:
        row = con.execute(f"""
            SELECT r.id AS run_id, p.name AS player, r.status, r.mode, r.model, r.version,
                   r.started_at, r.ended_at, r.server_sec, r.time_sec, r.llm_wait_sec, r.battery, r.orders,
                   {_LAST_ROOM} AS last_room
            FROM runs r JOIN players p ON p.id = r.player_id
            WHERE r.id = ?""", (run_id,)).fetchone()
    return dict(row) if row else None


def add_event(run_id: int, type: str, t_sec: float, room: str = "",
              battery: float | None = None) -> dict:
    """진행 이벤트를 저장하고, 그대로 브로드캐스트할 run:news 내용을 돌려준다."""
    run_id = _int(run_id, "run_id", 1)
    type = _choice(type, "type", EVENT_TYPES)
    t_sec = _number(t_sec, "t_sec", 0.0)
    room = _text(room, "room", TEXT_MAX)
    if battery is not None:
        battery = _number(battery, "battery", 0.0, 100.0)
    with _connect() as con:
        row = con.execute(f"""SELECT r.status, p.name, {_ELAPSED} AS elapsed
                              FROM runs r JOIN players p ON p.id = r.player_id
                              WHERE r.id = ?""", (run_id,)).fetchone()
        if row is None:
            raise NotFound(f"run {run_id}이(가) 없습니다")
        if row["status"] != "playing":
            raise Conflict(f"run {run_id}은(는) 이미 끝났습니다 ({row['status']})")
        if t_sec > row["elapsed"] + CLOCK_MARGIN_SEC:
            raise ValueError(f"t_sec({t_sec:.1f}초)가 서버가 잰 경과 시간({row['elapsed']:.1f}초)보다 깁니다")
        con.execute(f"""INSERT INTO run_events (run_id, type, t_sec, room, battery, created_at)
                         VALUES (?, ?, ?, ?, ?, {_NOW})""",
                    (run_id, type, t_sec, room, battery))
    return {"run_id": run_id, "name": row["name"], "type": type, "room": room,
            "battery": battery, "t_sec": t_sec, "rank": None}


def finish_run(run_id: int, result: str, time_sec: float, llm_wait_sec: float,
               battery: float, orders: int, mode: str) -> int | None:
    """판 종료 시 호출. 승리면 그 플레이어의 (해당 모드) 현재 순위를, 패배면 None을 돌려준다.

    순위는 플레이어의 최고 기록 기준이다. 이번 판이 개인 최고 기록보다 느리면 순위는 그대로다.
    랭킹 시간은 서버가 잰 server_sec이다 (time_sec·llm_wait_sec는 참고용으로 저장).
    """
    run_id = _int(run_id, "run_id", 1)
    result = _choice(result, "result", RESULTS)
    mode = _choice(mode, "mode", MODES)
    time_sec = _number(time_sec, "time_sec", 0.0, TIME_MAX)
    llm_wait_sec = _number(llm_wait_sec, "llm_wait_sec", 0.0, TIME_MAX)
    battery = _number(battery, "battery", 0.0, 100.0)
    orders = _int(orders, "orders", 0, ORDERS_MAX)
    if llm_wait_sec > time_sec:
        raise ValueError("llm_wait_sec가 time_sec보다 클 수 없습니다")

    with _connect() as con:
        row = con.execute(f"""SELECT r.status, r.player_id, {_ELAPSED} AS elapsed
                              FROM runs r WHERE r.id = ?""", (run_id,)).fetchone()
        if row is None:
            raise NotFound(f"run {run_id}이(가) 없습니다")
        if row["status"] != "playing":
            raise Conflict(f"run {run_id}은(는) 이미 끝났습니다 ({row['status']})")
        server_sec = round(min(row["elapsed"], TIME_MAX), 1)   # 0.1초 단위
        if time_sec > server_sec + CLOCK_MARGIN_SEC:
            raise ValueError(f"time_sec({time_sec:.1f}초)가 서버가 잰 경과 시간"
                             f"({server_sec:.1f}초)보다 깁니다")
        if result == "win":
            _check_win(con, run_id, server_sec, battery)
        cur = con.execute(f"""
            UPDATE runs SET status = ?, mode = ?, server_sec = ?, time_sec = ?, llm_wait_sec = ?,
                            battery = ?, orders = ?, ended_at = {_NOW}
            WHERE id = ? AND status = 'playing'""",
            (result, mode, server_sec, time_sec, llm_wait_sec, battery, orders, run_id))
        if cur.rowcount == 0:  # 같은 run을 동시에 두 번 끝내려 한 경우
            raise Conflict(f"run {run_id}은(는) 이미 끝났습니다")
        if result != "win":
            return None
        r = con.execute("SELECT rank FROM v_leaderboard WHERE mode = ? AND player_id = ?",
                        (mode, row["player_id"])).fetchone()
        return int(r["rank"]) if r else None


def _check_win(con: sqlite3.Connection, run_id: int, server_sec: float, battery: float) -> None:
    """승리 기록이 게임 순서와 맞는지 확인한다. 맞지 않으면 ValueError (→ 422)."""
    if server_sec < MIN_WIN_SEC:
        raise ValueError(f"{MIN_WIN_SEC:g}초보다 짧은 클리어는 인정되지 않습니다 (서버 시간 {server_sec:.1f}초)")
    if battery > MAX_WIN_BATTERY:
        raise ValueError(f"탈출 경로를 지나면 배터리가 {MAX_WIN_BATTERY:g}%보다 많이 남을 수 없습니다")
    ev = con.execute("""
        SELECT MIN(CASE WHEN type = 'keycard'   THEN id END) AS key_id,
               MAX(CASE WHEN type = 'exit_open' THEN id END) AS exit_id,
               MIN(battery) AS min_battery
        FROM run_events WHERE run_id = ?""", (run_id,)).fetchone()
    if ev["key_id"] is None or ev["exit_id"] is None or ev["key_id"] > ev["exit_id"]:
        raise ValueError("카드키 획득 → 비상구 열림 기록이 없어 승리로 인정되지 않습니다")
    if ev["min_battery"] is not None and battery > ev["min_battery"] + BATTERY_MARGIN:
        raise ValueError(f"종료 배터리({battery:g}%)가 진행 중 보고된 배터리"
                         f"({ev['min_battery']:g}%)보다 많습니다")


def abandon_stale_runs(max_age_minutes: float = 180.0) -> int:
    """오래도록 끝나지 않은 run(창을 닫았거나 /restart)을 'abandoned'로 정리. 바뀐 개수를 돌려준다."""
    minutes = _number(max_age_minutes, "max_age_minutes", 0.0)
    with _connect() as con:
        cur = con.execute(f"""
            UPDATE runs SET status = 'abandoned', ended_at = {_NOW}
            WHERE status = 'playing' AND started_at < strftime('{TS_FORMAT}', 'now', ?)""",
            (f"-{minutes} minutes",))
        return cur.rowcount


# ---------------------------------------------------------------- 랭킹 / 통계

_ROW_COLUMNS = "rank, run_id, name, play_sec, battery, orders, model, ended_at"


def get_leaderboard(mode: str = "llm", limit: int = 10) -> list[dict]:
    """모드별 TOP N. 플레이어마다 최고 기록 1개. 동점이면 먼저 달성한 사람이 위에 표시된다."""
    mode = _choice(mode, "mode", MODES)
    limit = _int(limit, "limit", 1, LEADERBOARD_MAX)
    with _connect() as con:
        rows = con.execute(f"""SELECT {_ROW_COLUMNS} FROM v_leaderboard WHERE mode = ?
                               ORDER BY rank, ended_at, run_id LIMIT ?""", (mode, limit)).fetchall()
    return [dict(r) for r in rows]


def get_player_rank(player: str, mode: str = "llm") -> dict | None:
    """한 플레이어의 랭킹 행 (승리 기록이 없으면 None)."""
    name = _text(player, "player", NAME_MAX, required=True)
    mode = _choice(mode, "mode", MODES)
    with _connect() as con:
        row = con.execute(f"SELECT {_ROW_COLUMNS} FROM v_leaderboard WHERE mode = ? AND name = ?",
                          (mode, name)).fetchone()
    return dict(row) if row else None


def get_stats(mode: str | None = None) -> dict:
    """끝난 판 통계: 클리어율, 평균 클리어 시간(서버 시간), 방별 신호 두절(패배) 횟수."""
    if mode is not None:
        mode = _choice(mode, "mode", MODES)
    with _connect() as con:
        s = con.execute("""
            SELECT COUNT(*) AS finished,
                   COALESCE(SUM(status = 'win'), 0) AS wins,
                   COALESCE(SUM(status = 'dead'), 0) AS deaths,
                   ROUND(AVG(CASE WHEN status = 'win' THEN server_sec END), 2)
                       AS avg_win_play_sec
            FROM runs
            WHERE status IN ('win', 'dead') AND (:mode IS NULL OR mode = :mode)""",
            {"mode": mode}).fetchone()
        rooms = con.execute(f"""
            SELECT CASE WHEN last_room = '' THEN '알 수 없음' ELSE last_room END AS room,
                   COUNT(*) AS deaths
            FROM (SELECT {_LAST_ROOM} AS last_room FROM runs r
                  WHERE r.status = 'dead' AND (:mode IS NULL OR r.mode = :mode))
            GROUP BY room ORDER BY deaths DESC, room""", {"mode": mode}).fetchall()
    finished = s["finished"]
    return {
        "mode": mode,
        "finished": finished,
        "wins": s["wins"],
        "deaths": s["deaths"],
        "clear_rate": round(s["wins"] / finished, 3) if finished else None,
        "avg_win_play_sec": s["avg_win_play_sec"],
        "death_rooms": [dict(r) for r in rooms],
    }


# ---------------------------------------------------------------- 테스트·시드 전용

def _backdate(run_id: int, seconds: float) -> None:
    """run의 시작 시각을 과거로 옮긴다. 테스트와 seed.py에서만 쓴다 (서버에서 호출 금지)."""
    with _connect() as con:
        con.execute(f"""UPDATE runs SET started_at = strftime('{TS_FORMAT}', started_at, ?)
                        WHERE id = ?""", (f"-{float(seconds)} seconds", run_id))
