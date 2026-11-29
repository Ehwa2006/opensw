"""저장소 인터페이스.

DB/통합 담당자는 GameRepository 를 상속해서 PostgreSQL/SQLite 등으로 구현하고,
main.py 에서 InMemoryRepository() 를 자신의 구현으로 바꿔 끼우기만 하면 된다.
서버의 나머지 코드는 이 인터페이스만 안다.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from .models import GameResult, Status


class GameRepository(ABC):
    @abstractmethod
    async def save_result(self, result: GameResult) -> None: ...

    @abstractmethod
    async def leaderboard(self, scenario_id: str, limit: int = 10) -> list[GameResult]: ...


class InMemoryRepository(GameRepository):
    """서버를 끄면 사라지는 임시 구현 (개발/테스트용)."""

    def __init__(self) -> None:
        self._results: list[GameResult] = []

    async def save_result(self, result: GameResult) -> None:
        self._results.append(result)

    async def leaderboard(self, scenario_id: str, limit: int = 10) -> list[GameResult]:
        cleared = [r for r in self._results if r.scenario_id == scenario_id and r.status is Status.CLEARED]
        return sorted(cleared, key=lambda r: r.score, reverse=True)[:limit]
