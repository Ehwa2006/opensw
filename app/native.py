"""C 코어(escape.dll / libescape.so)를 ctypes 로 불러오는 바인딩.

native/escape.h 의 구조체와 **필드 순서/크기가 정확히 같아야** 한다.
헤더를 고치면 여기도 같이 고칠 것.
"""
from __future__ import annotations

import ctypes as C
import os
import sys
from pathlib import Path

ID_LEN, NAME_LEN, MSG_LEN = 32, 64, 512
MAX_INV, MAX_OBJ, MAX_PUZ = 16, 16, 16


class EgResult(C.Structure):
    _fields_ = [
        ("ok", C.c_int), ("error", C.c_int), ("status", C.c_int),
        ("cleared", C.c_int), ("penalty_sec", C.c_int),
        ("code", C.c_char * ID_LEN),
        ("message", C.c_char * MSG_LEN),
        ("object_id", C.c_char * ID_LEN),
        ("gained_item", C.c_char * ID_LEN),
        ("solved_puzzle", C.c_char * ID_LEN),
        ("puzzle_id", C.c_char * ID_LEN),
        ("puzzle_kind", C.c_char * ID_LEN),
        ("puzzle_prompt", C.c_char * MSG_LEN),
    ]


class EgHint(C.Structure):
    _fields_ = [
        ("ok", C.c_int), ("level", C.c_int),
        ("code", C.c_char * ID_LEN),
        ("message", C.c_char * MSG_LEN),
        ("puzzle_id", C.c_char * ID_LEN),
        ("text", C.c_char * MSG_LEN),
    ]


class EgItemInfo(C.Structure):
    _fields_ = [
        ("id", C.c_char * ID_LEN),
        ("name", C.c_char * NAME_LEN),
        ("description", C.c_char * MSG_LEN),
    ]


class EgState(C.Structure):
    _fields_ = [
        ("status", C.c_int), ("hints_used", C.c_int), ("score", C.c_int),
        ("n_inventory", C.c_int), ("n_solved", C.c_int),
        ("remaining", C.c_double), ("elapsed", C.c_double),
        ("inventory", (C.c_char * ID_LEN) * MAX_INV),
        ("solved", (C.c_char * ID_LEN) * MAX_PUZ),
    ]


class EgObjectInfo(C.Structure):
    _fields_ = [("id", C.c_char * ID_LEN), ("name", C.c_char * NAME_LEN)]


class EgScenarioInfo(C.Structure):
    _fields_ = [
        ("time_limit_sec", C.c_int), ("wrong_penalty_sec", C.c_int),
        ("hint_cooldown_sec", C.c_int), ("n_objects", C.c_int),
        ("id", C.c_char * ID_LEN),
        ("title", C.c_char * NAME_LEN),
        ("intro", C.c_char * MSG_LEN),
        ("objects", EgObjectInfo * MAX_OBJ),
    ]


def _lib_path() -> Path:
    env = os.environ.get("ESCAPE_LIB")
    if env:
        return Path(env)
    name = {"win32": "escape.dll", "darwin": "libescape.dylib"}.get(sys.platform, "libescape.so")
    return Path(__file__).resolve().parent.parent / "native" / name


def _load() -> C.CDLL:
    path = _lib_path()
    if not path.exists():
        raise RuntimeError(
            f"C 라이브러리를 찾을 수 없다: {path}\n"
            "먼저 native 폴더에서 빌드하세요. (Windows: build.bat / 그 외: make)"
        )
    lib = C.CDLL(str(path))
    P = C.POINTER
    lib.eg_scenario_count.restype = C.c_int
    lib.eg_scenario_at.argtypes = [C.c_int, P(EgScenarioInfo)]
    lib.eg_scenario_at.restype = C.c_int
    lib.eg_create.argtypes = [C.c_char_p, C.c_double]
    lib.eg_create.restype = C.c_void_p
    lib.eg_destroy.argtypes = [C.c_void_p]
    lib.eg_destroy.restype = None
    lib.eg_tick.argtypes = [C.c_void_p, C.c_double]
    lib.eg_tick.restype = None
    lib.eg_interact.argtypes = [C.c_void_p, C.c_char_p, C.c_double, P(EgResult)]
    lib.eg_use_item.argtypes = [C.c_void_p, C.c_char_p, C.c_char_p, C.c_double, P(EgResult)]
    lib.eg_submit_answer.argtypes = [C.c_void_p, C.c_char_p, C.c_char_p, C.c_double, P(EgResult)]
    lib.eg_begin_hint.argtypes = [C.c_void_p, C.c_double, P(EgHint)]
    lib.eg_get_state.argtypes = [C.c_void_p, C.c_double, P(EgState)]
    lib.eg_item_info.argtypes = [C.c_void_p, C.c_char_p, P(EgItemInfo)]
    lib.eg_item_info.restype = C.c_int
    for fn in (lib.eg_interact, lib.eg_use_item, lib.eg_submit_answer, lib.eg_begin_hint, lib.eg_get_state):
        fn.restype = None
    return lib


lib = _load()


def s(raw: bytes) -> str:
    """C 문자열(UTF-8) -> Python str"""
    return raw.decode("utf-8", errors="replace")


def b(text: str) -> bytes:
    return text.encode("utf-8")
