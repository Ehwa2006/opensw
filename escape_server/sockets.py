"""Socket.IO 이벤트 핸들러.

클라이언트 -> 서버: start_game, resume_game, interact, use_item, submit_answer, request_hint, get_state
서버 -> 클라이언트: game_started, action_result, state_update, hint, game_over, error
자세한 payload 는 docs/EVENTS.md 참고.
"""
from __future__ import annotations

from typing import Any, TypeVar

import socketio
from pydantic import BaseModel, ValidationError

from .engine import GameSession
from .hints import HintProvider
from .manager import SessionManager
from .models import ActionResult, GameError, GameResult, Status
from .repository import GameRepository
from .schemas import Interact, ResumeGame, StartGame, SubmitAnswer, UseItem

M = TypeVar("M", bound=BaseModel)


def register_handlers(
    sio: socketio.AsyncServer,
    manager: SessionManager,
    repo: GameRepository,
    hints: HintProvider,
) -> None:
    # ------------------------------------------------------------------
    # 공통 헬퍼
    # ------------------------------------------------------------------
    async def send_error(sid: str, code: str, message: str) -> None:
        await sio.emit("error", {"code": code, "message": message}, to=sid)

    async def parse(sid: str, model: type[M], data: Any) -> M | None:
        try:
            return model.model_validate(data if data is not None else {})
        except ValidationError as e:
            detail = "; ".join(f"{'.'.join(map(str, err['loc']))}: {err['msg']}" for err in e.errors())
            await send_error(sid, "invalid_payload", detail)
            return None

    async def require_session(sid: str) -> GameSession | None:
        session = manager.for_sid(sid)
        if session is None:
            await send_error(sid, "no_session", "진행 중인 게임이 없다. start_game 을 먼저 보내라.")
        return session

    async def send_game_over(sid: str, result: GameResult) -> None:
        await sio.emit(
            "game_over",
            {
                "status": result.status.value,
                "score": result.score,
                "elapsed_sec": result.elapsed_sec,
                "hints_used": result.hints_used,
            },
            to=sid,
        )

    async def finish(session: GameSession) -> None:
        """게임 종료 처리. 여러 번 호출돼도 한 번만 실행된다."""
        if session.reported:
            return
        session.reported = True
        result = session.result()
        await repo.save_result(result)
        sid = manager.sid_of(session)
        if sid:
            await send_game_over(sid, result)
        else:  # 접속이 끊긴 채 끝난 세션은 정리
            manager.drop(session)

    async def respond(sid: str, session: GameSession, action: str, result: ActionResult) -> None:
        await sio.emit("action_result", {"action": action, **result.model_dump()}, to=sid)
        await sio.emit("state_update", session.snapshot(), to=sid)
        if session.status is not Status.PLAYING:
            await finish(session)

    async def run_action(sid: str, action: str, fn) -> None:
        session = await require_session(sid)
        if session is None:
            return
        try:
            result = fn(session)
        except GameError as e:
            result = ActionResult(ok=False, message=e.message, data={"code": e.code})
        await respond(sid, session, action, result)

    # ------------------------------------------------------------------
    # 연결
    # ------------------------------------------------------------------
    @sio.event
    async def connect(sid, environ, auth=None):
        pass

    @sio.event
    async def disconnect(sid, *args):
        session = manager.unbind(sid)
        # 이미 끝난 게임은 정리, 진행 중이면 resume_game 으로 이어할 수 있게 보관
        if session is not None and session.status is not Status.PLAYING:
            manager.drop(session)

    # ------------------------------------------------------------------
    # 게임 시작 / 재개
    # ------------------------------------------------------------------
    @sio.on("start_game")
    async def on_start_game(sid, data=None):
        req = await parse(sid, StartGame, data)
        if req is None:
            return
        try:
            session = manager.create(sid, req.scenario_id, req.player_name)
        except GameError as e:
            await send_error(sid, e.code, e.message)
            return
        manager.start_watcher(session, finish)
        sc = session.scenario
        await sio.emit(
            "game_started",
            {
                "session_id": session.session_id,
                "scenario": {
                    "id": sc.id,
                    "title": sc.title,
                    "intro": sc.intro,
                    "time_limit_sec": sc.time_limit_sec,
                },
                "objects": [{"id": o.id, "name": o.name} for o in sc.objects],
                "state": session.snapshot(),
            },
            to=sid,
        )

    @sio.on("resume_game")
    async def on_resume_game(sid, data=None):
        req = await parse(sid, ResumeGame, data)
        if req is None:
            return
        try:
            session = manager.resume(sid, req.session_id)
        except GameError as e:
            await send_error(sid, e.code, e.message)
            return
        await sio.emit("state_update", session.snapshot(), to=sid)
        if session.status is not Status.PLAYING:
            if session.reported:
                # 이미 저장된 결과다. DB 에는 다시 저장하지 않고 game_over 만 다시 보내준다.
                await send_game_over(sid, session.result())
            else:
                await finish(session)

    @sio.on("get_state")
    async def on_get_state(sid, data=None):
        session = await require_session(sid)
        if session is not None:
            await sio.emit("state_update", session.snapshot(), to=sid)

    # ------------------------------------------------------------------
    # 게임 행동
    # ------------------------------------------------------------------
    @sio.on("interact")
    async def on_interact(sid, data=None):
        req = await parse(sid, Interact, data)
        if req is not None:
            await run_action(sid, "interact", lambda s: s.interact(req.object_id))

    @sio.on("use_item")
    async def on_use_item(sid, data=None):
        req = await parse(sid, UseItem, data)
        if req is not None:
            await run_action(sid, "use_item", lambda s: s.use_item(req.item_id, req.target_id))

    @sio.on("submit_answer")
    async def on_submit_answer(sid, data=None):
        req = await parse(sid, SubmitAnswer, data)
        if req is not None:
            await run_action(sid, "submit_answer", lambda s: s.submit_answer(req.puzzle_id, req.answer))

    @sio.on("request_hint")
    async def on_request_hint(sid, data=None):
        session = await require_session(sid)
        if session is None:
            return
        try:
            puzzle_id, level, default_text = session.begin_hint()
        except GameError as e:
            await respond(sid, session, "request_hint", ActionResult(ok=False, message=e.message, data={"code": e.code}))
            return
        text = await hints.get_hint(session, puzzle_id, level, default_text)
        await sio.emit("hint", {"puzzle_id": puzzle_id, "level": level + 1, "text": text}, to=sid)
        await sio.emit("state_update", session.snapshot(), to=sid)
