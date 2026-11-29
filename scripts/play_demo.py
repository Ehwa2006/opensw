"""Godot 클라이언트 대신 서버를 끝까지 플레이해 보는 테스트 스크립트.

사용법:
  터미널 1: uvicorn escape_server.main:app --port 8000
  터미널 2: python scripts/play_demo.py [http://localhost:8000]
"""
import asyncio
import json
import sys

import socketio

URL = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
EVENTS = ["game_started", "action_result", "state_update", "hint", "game_over", "error"]


async def main() -> None:
    sio = socketio.AsyncClient()

    def make_handler(name):
        async def handler(data):
            if name == "state_update":
                print(f"  <- state_update  remaining={data['remaining_seconds']}s inv={[i['id'] for i in data['inventory']]}")
            else:
                print(f"  <- {name}  {json.dumps(data, ensure_ascii=False)}")
        return handler

    for name in EVENTS:
        sio.on(name, make_handler(name))

    await sio.connect(URL)
    steps = [
        ("start_game", {"scenario_id": "study_room", "player_name": "데모"}),
        ("interact", {"object_id": "bookshelf"}),
        ("interact", {"object_id": "calendar"}),
        ("submit_answer", {"puzzle_id": "p_drawer", "answer": "1234"}),  # 일부러 오답
        ("request_hint", {}),
        ("submit_answer", {"puzzle_id": "p_drawer", "answer": "0427"}),
        ("use_item", {"item_id": "key", "target_id": "door"}),
        ("interact", {"object_id": "door"}),  # 종료 후 행동 -> game_over 에러
    ]
    for event, payload in steps:
        print(f"-> {event} {json.dumps(payload, ensure_ascii=False)}")
        await sio.emit(event, payload)
        await asyncio.sleep(0.4)
    await sio.disconnect()


asyncio.run(main())
