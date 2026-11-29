"""진입점. 실행: uvicorn escape_server.main:app --reload --port 8000

Godot 클라이언트는 ws://<host>:8000/socket.io/ 로 접속한다.
"""
import socketio
from fastapi import FastAPI

from .config import Settings
from .hints import ScriptedHintProvider
from .manager import SessionManager
from .repository import InMemoryRepository
from .routers.api import create_router
from .scenario import load_scenarios
from .sockets import register_handlers

settings = Settings()
scenarios = load_scenarios()  # C 코어에 등록된 시나리오 목록

# ↓ DB 담당자가 구현한 Repository 로 교체하는 지점
repo = InMemoryRepository()
# ↓ LLM 담당자가 LLMHintProvider(llm_call=...) 로 교체하는 지점
hint_provider = ScriptedHintProvider()

manager = SessionManager(scenarios)

sio = socketio.AsyncServer(async_mode="asgi", cors_allowed_origins=settings.cors_origins)
api = FastAPI(title="Escape Room Server")
api.include_router(create_router(scenarios, repo, manager))
register_handlers(sio, manager, repo, hint_provider)

# Socket.IO(/socket.io) + FastAPI(REST)를 하나의 ASGI 앱으로 합친다
app = socketio.ASGIApp(sio, other_asgi_app=api)
