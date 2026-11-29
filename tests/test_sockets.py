"""Socket.IO 핸들러 테스트: 끝난 게임을 resume_game 해도 결과가 중복 저장되지 않아야 한다."""
import asyncio

import socketio

from escape_server.hints import ScriptedHintProvider
from escape_server.manager import SessionManager
from escape_server.repository import InMemoryRepository
from escape_server.scenario import load_scenarios
from escape_server.sockets import register_handlers


def test_resume_finished_game_does_not_duplicate_result():
    async def scenario():
        sio = socketio.AsyncServer(async_mode="asgi")
        emitted: list[tuple[str, str]] = []

        async def fake_emit(event, data=None, to=None, **kw):
            emitted.append((event, to))

        sio.emit = fake_emit
        repo = InMemoryRepository()
        manager = SessionManager(load_scenarios())
        register_handlers(sio, manager, repo, ScriptedHintProvider())
        h = sio.handlers["/"]

        await h["start_game"]("sid1", {"player_name": "A"})
        session = manager.for_sid("sid1")
        await h["interact"]("sid1", {"object_id": "bookshelf"})
        await h["interact"]("sid1", {"object_id": "calendar"})
        await h["submit_answer"]("sid1", {"puzzle_id": "p_drawer", "answer": "0427"})
        await h["use_item"]("sid1", {"item_id": "key", "target_id": "door"})

        for _ in range(3):  # 같은 연결에서 반복
            await h["resume_game"]("sid1", {"session_id": session.session_id})
        await h["resume_game"]("sid2", {"session_id": session.session_id})  # 다른 연결에서

        manager.drop(session)
        return emitted, await repo.leaderboard("study_room")

    emitted, rows = asyncio.run(scenario())
    assert len(rows) == 1
    # 처음 1번 + resume 4번 모두 game_over 는 다시 받아야 한다
    assert sum(1 for e, _ in emitted if e == "game_over") == 5
    assert ("game_over", "sid2") in emitted
