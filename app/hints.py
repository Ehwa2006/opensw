"""힌트 제공자.

기본 힌트 문장은 C 코어(native/scenario_data.c)에 들어 있고, 코어가 단계/쿨다운을 관리한다.
여기서는 그 문장을 그대로 쓸지(ScriptedHintProvider), LLM 이 다시 써 줄지(LLMHintProvider)만 정한다.
LLM 담당자는 `llm_call(prompt) -> str` 비동기 함수만 넘겨주면 된다. 실패/타임아웃이면 기본 힌트로 폴백.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable, Protocol

from .engine import GameSession


class HintProvider(Protocol):
    async def get_hint(self, session: GameSession, puzzle_id: str, level: int, default_text: str) -> str: ...


class ScriptedHintProvider:
    async def get_hint(self, session: GameSession, puzzle_id: str, level: int, default_text: str) -> str:
        return default_text


class LLMHintProvider:
    def __init__(self, llm_call: Callable[[str], Awaitable[str]], timeout_sec: float = 8.0):
        self._llm_call = llm_call
        self._timeout = timeout_sec

    async def get_hint(self, session: GameSession, puzzle_id: str, level: int, default_text: str) -> str:
        snap = session.snapshot()
        prompt = (
            f"너는 방탈출 게임의 힌트 마스터다. 시나리오: {session.scenario.title}\n"
            f"플레이어 인벤토리: {[i['id'] for i in snap['inventory']]}\n"
            f"해결한 퍼즐: {snap['solved_puzzles']}\n"
            f"막힌 퍼즐: {puzzle_id} (힌트 단계 {level + 1}, 단계가 높을수록 더 직접적으로)\n"
            f"기본 힌트: {default_text}\n"
            "정답을 직접 말하지 말고, 한두 문장의 한국어 힌트만 출력해라."
        )
        try:
            text = await asyncio.wait_for(self._llm_call(prompt), timeout=self._timeout)
            return text.strip() or default_text
        except Exception:
            return default_text
