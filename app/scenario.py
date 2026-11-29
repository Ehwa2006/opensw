"""시나리오(방) 정보. 실제 데이터와 규칙은 C 코어(native/scenario_data.c)에 있고,
여기서는 목록/소개 화면에 필요한 정보만 읽어 온다."""
from __future__ import annotations

import ctypes as C
from dataclasses import dataclass

from . import native


@dataclass(frozen=True)
class ObjectInfo:
    id: str
    name: str


@dataclass(frozen=True)
class ScenarioInfo:
    id: str
    title: str
    intro: str
    time_limit_sec: int
    wrong_answer_penalty_sec: int
    hint_cooldown_sec: int
    objects: tuple[ObjectInfo, ...]


def load_scenarios() -> dict[str, ScenarioInfo]:
    scenarios: dict[str, ScenarioInfo] = {}
    for i in range(native.lib.eg_scenario_count()):
        raw = native.EgScenarioInfo()
        if native.lib.eg_scenario_at(i, C.byref(raw)) != 0:
            continue
        scenarios[native.s(raw.id)] = ScenarioInfo(
            id=native.s(raw.id),
            title=native.s(raw.title),
            intro=native.s(raw.intro),
            time_limit_sec=raw.time_limit_sec,
            wrong_answer_penalty_sec=raw.wrong_penalty_sec,
            hint_cooldown_sec=raw.hint_cooldown_sec,
            objects=tuple(
                ObjectInfo(native.s(raw.objects[j].id), native.s(raw.objects[j].name))
                for j in range(raw.n_objects)
            ),
        )
    if not scenarios:
        raise RuntimeError("C 코어에 등록된 시나리오가 없다")
    return scenarios
