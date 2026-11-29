"""GameSession: C 코어 핸들을 감싼 파이썬 래퍼.

게임 규칙은 전부 C(native/escape.c)에서 처리한다. 이 클래스는
  - C 구조체 결과를 ActionResult / GameError 로 변환하고
  - 시계(now)를 C 로 넘겨주고
  - 세션 id 같은 서버 쪽 부가 정보를 들고 있을 뿐이다.
"""
from __future__ import annotations

import ctypes as C
import time
import uuid
from typing import Any, Callable

from . import native
from .models import ActionResult, GameError, GameResult, Status
from .scenario import ScenarioInfo

_STATUS = {0: Status.PLAYING, 1: Status.CLEARED, 2: Status.FAILED}


class GameSession:
    def __init__(
        self,
        scenario: ScenarioInfo,
        player_name: str = "player",
        clock: Callable[[], float] = time.monotonic,
    ):
        self.session_id = uuid.uuid4().hex
        self.scenario = scenario
        self.player_name = player_name
        self.reported = False  # 종료 처리(DB 저장, game_over 전송)를 한 번만 하기 위한 플래그
        self._clock = clock
        self._handle = native.lib.eg_create(native.b(scenario.id), clock())
        if not self._handle:
            raise RuntimeError(f"C 코어가 시나리오를 만들지 못했다: {scenario.id}")

    def __del__(self) -> None:
        handle, self._handle = getattr(self, "_handle", None), None
        if handle:
            native.lib.eg_destroy(handle)

    # ------------------------------------------------------------------
    # 상태 조회
    # ------------------------------------------------------------------
    def _state(self) -> native.EgState:
        st = native.EgState()
        native.lib.eg_get_state(self._handle, self._clock(), C.byref(st))
        return st

    @property
    def status(self) -> Status:
        return _STATUS[self._state().status]

    @property
    def inventory(self) -> list[str]:
        st = self._state()
        return [self._raw_str(st.inventory[i]) for i in range(st.n_inventory)]

    def tick(self) -> None:
        native.lib.eg_tick(self._handle, self._clock())

    def remaining_seconds(self) -> float:
        return self._state().remaining

    def elapsed_seconds(self) -> float:
        return self._state().elapsed

    def score(self) -> int:
        return self._state().score

    def snapshot(self) -> dict[str, Any]:
        st = self._state()
        inventory_ids = [self._raw_str(st.inventory[i]) for i in range(st.n_inventory)]
        return {
            "session_id": self.session_id,
            "scenario_id": self.scenario.id,
            "status": _STATUS[st.status].value,
            "remaining_seconds": int(st.remaining),
            "inventory": [self._item_dict(i) for i in inventory_ids],
            "solved_puzzles": sorted(self._raw_str(st.solved[i]) for i in range(st.n_solved)),
            "hints_used": st.hints_used,
        }

    def result(self) -> GameResult:
        st = self._state()
        return GameResult(
            session_id=self.session_id,
            player_name=self.player_name,
            scenario_id=self.scenario.id,
            status=_STATUS[st.status],
            elapsed_sec=round(st.elapsed, 1),
            hints_used=st.hints_used,
            score=st.score,
            finished_at=time.time(),
        )

    # ------------------------------------------------------------------
    # 플레이어 행동 (규칙 위반은 GameError, 오답 등은 ok=False 인 ActionResult)
    # ------------------------------------------------------------------
    def interact(self, object_id: str) -> ActionResult:
        r = native.EgResult()
        native.lib.eg_interact(self._handle, native.b(object_id), self._clock(), C.byref(r))
        return self._convert(r)

    def use_item(self, item_id: str, target_id: str) -> ActionResult:
        r = native.EgResult()
        native.lib.eg_use_item(self._handle, native.b(item_id), native.b(target_id), self._clock(), C.byref(r))
        return self._convert(r)

    def submit_answer(self, puzzle_id: str, answer: str) -> ActionResult:
        r = native.EgResult()
        native.lib.eg_submit_answer(
            self._handle, native.b(puzzle_id), native.b(answer), self._clock(), C.byref(r)
        )
        return self._convert(r, puzzle_id=puzzle_id)

    def begin_hint(self) -> tuple[str, int, str]:
        """(대상 퍼즐 id, 힌트 단계 0.., 기본 힌트 문장). 불가능하면 GameError."""
        h = native.EgHint()
        native.lib.eg_begin_hint(self._handle, self._clock(), C.byref(h))
        if not h.ok:
            raise GameError(native.s(h.code), native.s(h.message))
        return native.s(h.puzzle_id), h.level, native.s(h.text)

    # ------------------------------------------------------------------
    # 내부 헬퍼
    # ------------------------------------------------------------------
    @staticmethod
    def _raw_str(raw: Any) -> str:
        return native.s(bytes(raw).split(b"\0", 1)[0])

    def _item_dict(self, item_id: str) -> dict[str, str]:
        info = native.EgItemInfo()
        if native.lib.eg_item_info(self._handle, native.b(item_id), C.byref(info)) != 0:
            return {"id": item_id, "name": item_id, "description": ""}
        return {"id": native.s(info.id), "name": native.s(info.name), "description": native.s(info.description)}

    def _convert(self, r: native.EgResult, puzzle_id: str | None = None) -> ActionResult:
        code = native.s(r.code)
        message = native.s(r.message)
        if r.error:
            raise GameError(code, message)

        data: dict[str, Any] = {}
        if r.object_id:
            data["object_id"] = native.s(r.object_id)
        if r.puzzle_id:
            data["puzzle"] = {
                "id": native.s(r.puzzle_id),
                "kind": native.s(r.puzzle_kind),
                "prompt": native.s(r.puzzle_prompt),
            }
        if r.gained_item:
            data["gained_item"] = self._item_dict(native.s(r.gained_item))
        if r.solved_puzzle:
            data["solved_puzzle"] = native.s(r.solved_puzzle)
        if r.cleared:
            data["cleared"] = True
        if not r.ok:
            data["code"] = code
            if code == "wrong_answer":
                data["puzzle_id"] = puzzle_id
                data["penalty_sec"] = r.penalty_sec
        return ActionResult(ok=bool(r.ok), message=message, data=data)
