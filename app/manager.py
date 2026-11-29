"""세션 보관소: sid <-> 세션 연결, 재접속, 시간 초과 감시 태스크."""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from .engine import GameSession
from .models import GameError, Status
from .scenario import ScenarioInfo


class SessionManager:
    def __init__(self, scenarios: dict[str, ScenarioInfo]):
        self.scenarios = scenarios
        self._sessions: dict[str, GameSession] = {}
        self._sid_to_session: dict[str, str] = {}
        self._session_to_sid: dict[str, str] = {}
        self._watchers: dict[str, asyncio.Task] = {}

    # --- 조회 -----------------------------------------------------------
    def active_count(self) -> int:
        return len(self._sessions)

    def for_sid(self, sid: str) -> GameSession | None:
        session_id = self._sid_to_session.get(sid)
        return self._sessions.get(session_id) if session_id else None

    def sid_of(self, session: GameSession) -> str | None:
        return self._session_to_sid.get(session.session_id)

    # --- 생성 / 재접속 / 해제 -----------------------------------------------
    def create(self, sid: str, scenario_id: str, player_name: str) -> GameSession:
        scenario = self.scenarios.get(scenario_id)
        if scenario is None:
            raise GameError("unknown_scenario", f"없는 시나리오: {scenario_id}")
        old = self.for_sid(sid)
        if old is not None:  # 같은 연결에서 새 게임을 시작하면 이전 게임은 버린다
            self.drop(old)
        session = GameSession(scenario, player_name)
        self._sessions[session.session_id] = session
        self._bind(sid, session)
        return session

    def resume(self, sid: str, session_id: str) -> GameSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise GameError("unknown_session", "세션을 찾을 수 없다. (만료되었거나 잘못된 id)")
        self._bind(sid, session)
        return session

    def unbind(self, sid: str) -> GameSession | None:
        session_id = self._sid_to_session.pop(sid, None)
        if session_id is None:
            return None
        self._session_to_sid.pop(session_id, None)
        return self._sessions.get(session_id)

    def drop(self, session: GameSession) -> None:
        sid = self._session_to_sid.pop(session.session_id, None)
        if sid:
            self._sid_to_session.pop(sid, None)
        self._sessions.pop(session.session_id, None)
        task = self._watchers.pop(session.session_id, None)
        if task:
            task.cancel()

    def _bind(self, sid: str, session: GameSession) -> None:
        prev_sid = self._session_to_sid.get(session.session_id)
        if prev_sid:
            self._sid_to_session.pop(prev_sid, None)
        self._sid_to_session[sid] = session.session_id
        self._session_to_sid[session.session_id] = sid

    # --- 시간 초과 감시 ---------------------------------------------------
    def start_watcher(self, session: GameSession, on_over: Callable[[GameSession], Awaitable[None]]) -> None:
        async def _watch() -> None:
            while session.status is Status.PLAYING:
                await asyncio.sleep(min(max(session.remaining_seconds(), 0.05), 1.0))
                session.tick()
            await on_over(session)

        self._watchers[session.session_id] = asyncio.create_task(_watch())
