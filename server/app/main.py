"""LOST SIGNAL 랭킹 서버 (FastAPI + Socket.IO). 계약 문서: server/API.md

    cd server
    uvicorn app.main:asgi_app --host 0.0.0.0 --port 8000

- REST: 판 시작·이벤트·종료, 랭킹·통계 조회
- Socket.IO: 다른 조종사 소식(run:news), 랭킹 갱신(leaderboard:update)을 모든 접속자에게 보낸다
- DB는 app.db 함수로만 다룬다 (SQL 직접 사용 금지). DB 함수는 동기라서 asyncio.to_thread로 부른다.

tools/mock_server.py도 이 파일의 create_app()을 그대로 쓴다 (임시 DB + 개발용 옵션만 다름).
"""
from __future__ import annotations

import asyncio
import random
from contextlib import asynccontextmanager, suppress
from typing import Any, Callable

import socketio
from fastapi import FastAPI, HTTPException, Query
from pydantic import ValidationError

from . import contract as c
from . import db

BOARD_SIZE = 10                 # leaderboard:update에 담는 행 수
CLEANUP_INTERVAL_SEC = 600      # 끝나지 않은 판 정리 주기
STALE_RUN_MINUTES = 180         # 이보다 오래 'playing'인 판은 abandoned로


def _status(e: Exception) -> int:
    if isinstance(e, db.NotFound):
        return 404
    if isinstance(e, db.Forbidden):
        return 403
    if isinstance(e, db.Conflict):
        return 409
    return 422


async def _call(fn: Callable, *args: Any, **kwargs: Any) -> Any:
    """DB 함수를 스레드에서 실행하고, DB 예외를 HTTP 오류로 바꾼다."""
    try:
        return await asyncio.to_thread(fn, *args, **kwargs)
    except (db.NotFound, db.Forbidden, db.Conflict, ValueError) as e:
        raise HTTPException(_status(e), str(e)) from None


def create_app(*, echo_to_sender: bool = False, chatter_sec: float = 0.0) -> socketio.ASGIApp:
    """서버 앱을 만든다.

    echo_to_sender: Socket.IO run:event를 보낸 사람에게도 run:news를 돌려준다 (가짜 서버용)
    chatter_sec: 0보다 크면 그 간격으로 가짜 '다른 조종사' 소식을 보낸다 (가짜 서버용)
    """
    sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins="*")

    async def cleanup_loop() -> None:
        while True:
            await asyncio.sleep(CLEANUP_INTERVAL_SEC)
            with suppress(Exception):
                await asyncio.to_thread(db.abandon_stale_runs, STALE_RUN_MINUTES)

    async def chatter_loop() -> None:
        names = ["조종사-K", "야간근무자", "R-9 담당"]
        rooms = ["복도", "병실", "영안실", "수술실", "원장실", "로비"]
        while True:
            await asyncio.sleep(chatter_sec)
            await sio.emit(c.EV_RUN_NEWS, {
                "run_id": 0, "name": random.choice(names), "room": random.choice(rooms),
                "type": random.choice(["room_enter", "keycard", "battery_low"]),
                "battery": round(random.uniform(10, 90), 1), "t_sec": 0.0, "rank": None})

    @asynccontextmanager
    async def lifespan(_app):
        await asyncio.to_thread(db.init_db)
        await asyncio.to_thread(db.abandon_stale_runs, STALE_RUN_MINUTES)
        tasks = [asyncio.create_task(cleanup_loop())]
        if chatter_sec > 0:
            tasks.append(asyncio.create_task(chatter_loop()))
        yield
        for t in tasks:
            t.cancel()

    api = FastAPI(title="LOST SIGNAL ranking server", lifespan=lifespan)

    async def broadcast_board(mode: str) -> None:
        rows = await asyncio.to_thread(db.get_leaderboard, mode, BOARD_SIZE)
        await sio.emit(c.EV_LEADERBOARD_UPDATE, {"mode": mode, "rows": rows})

    # ------------------------------------------------------------ REST

    @api.get("/api/health")
    async def health():
        return {"ok": True, "min_win_sec": db.MIN_WIN_SEC}

    @api.post("/api/runs", response_model=c.RunCreated)
    async def create_run(body: c.RunCreate):
        return await _call(db.create_run, body.player, body.model, body.version, body.token)

    @api.post("/api/runs/{run_id}/events", response_model=c.RunNews)
    async def add_event(run_id: int, body: c.EventBody):
        news = await _call(db.add_event, run_id, **body.model_dump())
        await sio.emit(c.EV_RUN_NEWS, news)   # 보낸 게임도 받으므로 자기 run_id면 무시한다
        return news

    @api.post("/api/runs/{run_id}/finish", response_model=c.RunFinished)
    async def finish_run(run_id: int, body: c.RunFinish):
        rank = await _call(db.finish_run, run_id, **body.model_dump())
        run = await asyncio.to_thread(db.get_run, run_id)
        await sio.emit(c.EV_RUN_NEWS, {
            "run_id": run_id, "name": run["player"], "type": body.result, "room": run["last_room"],
            "battery": body.battery, "t_sec": run["server_sec"], "rank": rank})
        if body.result == "win":
            await broadcast_board(body.mode)
        return {"rank": rank}

    @api.get("/api/leaderboard", response_model=c.Leaderboard)
    async def leaderboard(mode: c.Mode = "llm", limit: int = Query(10, ge=1, le=db.LEADERBOARD_MAX)):
        return {"mode": mode, "rows": await _call(db.get_leaderboard, mode, limit)}

    @api.get("/api/stats")
    async def stats(mode: c.Mode | None = None):
        return await _call(db.get_stats, mode)

    # ------------------------------------------------------------ Socket.IO (하위 호환)

    @sio.on(c.EV_RUN_EVENT)
    async def run_event(sid, data):
        try:
            ev = c.RunEvent.model_validate(data)
            news = await asyncio.to_thread(db.add_event, **ev.model_dump())
        except ValidationError as e:
            return c.ack_error(422, str(e.errors()[0].get("msg", "잘못된 데이터")))
        except (db.NotFound, db.Conflict, ValueError) as e:
            return c.ack_error(_status(e), str(e))
        await sio.emit(c.EV_RUN_NEWS, news, skip_sid=None if echo_to_sender else sid)
        return c.ack_ok()

    return socketio.ASGIApp(sio, other_asgi_app=api)


asgi_app = create_app()
