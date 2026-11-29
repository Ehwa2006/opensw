"""REST API: 서버 상태, 시나리오 목록, 랭킹."""
from fastapi import APIRouter, HTTPException

from ..manager import SessionManager
from ..repository import GameRepository
from ..scenario import ScenarioInfo


def create_router(scenarios: dict[str, ScenarioInfo], repo: GameRepository, manager: SessionManager) -> APIRouter:
    router = APIRouter()

    def public(sc: ScenarioInfo) -> dict:
        # 정답/힌트는 절대 내보내지 않는다
        return {"id": sc.id, "title": sc.title, "intro": sc.intro, "time_limit_sec": sc.time_limit_sec}

    @router.get("/health")
    async def health():
        return {"status": "ok", "active_sessions": manager.active_count()}

    @router.get("/scenarios")
    async def list_scenarios():
        return [public(sc) for sc in scenarios.values()]

    @router.get("/scenarios/{scenario_id}")
    async def get_scenario(scenario_id: str):
        sc = scenarios.get(scenario_id)
        if sc is None:
            raise HTTPException(404, "시나리오를 찾을 수 없다")
        return public(sc)

    @router.get("/leaderboard/{scenario_id}")
    async def leaderboard(scenario_id: str, limit: int = 10):
        if scenario_id not in scenarios:
            raise HTTPException(404, "시나리오를 찾을 수 없다")
        rows = await repo.leaderboard(scenario_id, min(max(limit, 1), 100))
        return [r.model_dump(exclude={"session_id"}) for r in rows]

    return router
