"""서버 전반에서 공용으로 쓰는 모델."""
from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Status(str, Enum):
    PLAYING = "playing"
    CLEARED = "cleared"
    FAILED = "failed"


class ActionResult(BaseModel):
    """플레이어 행동 1회의 결과. 클라이언트에 `action_result` 로 그대로 전달된다."""

    ok: bool
    message: str
    data: dict[str, Any] = Field(default_factory=dict)


class GameResult(BaseModel):
    """게임 종료 후 DB/랭킹에 저장되는 요약."""

    session_id: str
    player_name: str
    scenario_id: str
    status: Status
    elapsed_sec: float
    hints_used: int
    score: int
    finished_at: float  # epoch seconds


class GameError(Exception):
    """규칙 위반(없는 오브젝트, 이미 끝난 게임 등). 소켓 계층에서 ok=False 로 변환된다."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
