"""server/API.md의 요청·응답 형식을 코드로 옮긴 것 (DB·통합 담당).

실제 서버(서버 담당)와 server/tools/mock_server.py가 같이 import해서, 두 서버가 똑같이 검증하게 한다.
계약을 바꿀 때는 server/API.md와 이 파일을 같은 PR에서 함께 고친다.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from . import db

# 길이·범위 제한은 db.py의 값을 그대로 쓴다 (두 곳의 검증이 어긋나지 않도록).
# 최종 검증은 db.py가 하고, 여기서는 형식이 틀린 요청을 422로 먼저 걸러 준다.

# Socket.IO 이벤트 이름
EV_RUN_EVENT = "run:event"                 # 게임 → 서버
EV_RUN_NEWS = "run:news"                   # 서버 → 전체
EV_LEADERBOARD_UPDATE = "leaderboard:update"  # 서버 → 전체

Mode = Literal["llm", "offline"]
Result = Literal["win", "dead"]
EventType = Literal["room_enter", "keycard", "exit_open", "battery_low"]
NewsType = Literal["room_enter", "keycard", "exit_open", "battery_low", "win", "dead"]


class _In(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="ignore")


# ---------------------------------------------------------------- REST

class RunCreate(_In):
    """POST /api/runs"""
    player: str = Field(min_length=1, max_length=db.NAME_MAX)
    model: str = Field(default="", max_length=db.TEXT_MAX)
    version: str = Field(default="dev", max_length=db.VERSION_MAX)
    token: Optional[str] = Field(default=None, max_length=db.TEXT_MAX)


class RunCreated(BaseModel):
    """token은 이름을 처음 쓸 때만 문자열, 그 외에는 null. 게임은 이름별로 저장해 둔다."""
    run_id: int
    token: Optional[str] = None


class RunFinish(_In):
    """POST /api/runs/{run_id}/finish"""
    result: Result
    time_sec: float = Field(ge=0, le=db.TIME_MAX)
    llm_wait_sec: float = Field(default=0, ge=0, le=db.TIME_MAX)
    battery: float = Field(ge=0, le=100)
    orders: int = Field(ge=0, le=db.ORDERS_MAX)
    mode: Mode


class RunFinished(BaseModel):
    rank: Optional[int]


class LeaderboardRow(BaseModel):
    rank: int
    run_id: int
    name: str
    play_sec: float
    battery: float
    orders: int
    model: str
    ended_at: str


class Leaderboard(BaseModel):
    """GET /api/leaderboard 응답, leaderboard:update 내용"""
    mode: Mode
    rows: list[LeaderboardRow]


# ---------------------------------------------------------------- Socket.IO

class EventBody(_In):
    """POST /api/runs/{run_id}/events 본문 (게임이 쓰는 방식)"""
    type: EventType
    t_sec: float = Field(ge=0)
    room: str = Field(default="", max_length=db.TEXT_MAX)
    battery: Optional[float] = Field(default=None, ge=0, le=100)


class RunEvent(EventBody):
    """run:event (Socket.IO로 보내는 방식, 하위 호환용)"""
    run_id: int


class RunNews(BaseModel):
    """run:news (서버 → 전체). rank는 type이 win일 때만 숫자"""
    run_id: int
    name: str
    type: NewsType
    room: str
    battery: Optional[float]
    t_sec: float
    rank: Optional[int] = None


def ack_ok() -> dict:
    return {"ok": True}


def ack_error(code: int, error: str) -> dict:
    """run:event ack 실패 응답. code는 HTTP 상태와 같은 뜻 (404, 409, 422)"""
    return {"ok": False, "code": code, "error": error}
