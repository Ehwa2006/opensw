"""Python 래퍼 + C 코어 통합 테스트 (C 라이브러리를 먼저 빌드해야 한다)."""
import pytest

from escape_server.engine import GameSession
from escape_server.models import GameError, Status
from escape_server.scenario import load_scenarios


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def advance(self, sec):
        self.t += sec


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def session(clock):
    return GameSession(load_scenarios()["study_room"], "tester", clock=clock)


def test_scenarios_load_from_c_core():
    sc = load_scenarios()["study_room"]
    assert sc.title == "버려진 서재"
    assert {o.id for o in sc.objects} == {"bookshelf", "calendar", "drawer", "door"}


def test_full_playthrough(session):
    r = session.interact("bookshelf")
    assert r.ok and r.data["gained_item"]["id"] == "note"
    assert "note" in session.inventory

    r = session.interact("drawer")
    assert r.data["puzzle"]["id"] == "p_drawer"

    r = session.submit_answer("p_drawer", " 0427 ")
    assert r.ok and "key" in session.inventory

    r = session.use_item("key", "door")
    assert r.ok and r.data["cleared"]
    assert session.status is Status.CLEARED
    assert "key" not in session.inventory
    assert session.score() > 0


def test_wrong_answer_costs_time(session):
    before = session.remaining_seconds()
    r = session.submit_answer("p_drawer", "0000")
    assert not r.ok and r.data["code"] == "wrong_answer"
    assert session.remaining_seconds() == before - session.scenario.wrong_answer_penalty_sec


def test_timeout_fails_game(session, clock):
    clock.advance(session.scenario.time_limit_sec + 1)
    with pytest.raises(GameError) as e:
        session.interact("bookshelf")
    assert e.value.code == "game_over"
    assert session.status is Status.FAILED


def test_rule_violations_raise(session):
    with pytest.raises(GameError) as e:
        session.use_item("key", "door")
    assert e.value.code == "not_in_inventory"
    with pytest.raises(GameError):
        session.interact("nope")
    with pytest.raises(GameError):
        session.submit_answer("nope", "1")


def test_hint_levels_and_cooldown(session, clock):
    assert session.begin_hint()[:2] == ("p_drawer", 0)
    with pytest.raises(GameError) as e:
        session.begin_hint()
    assert e.value.code == "hint_cooldown"
    clock.advance(session.scenario.hint_cooldown_sec)
    pid, level, text = session.begin_hint()
    assert (pid, level) == ("p_drawer", 1) and text


def test_korean_text_roundtrip(session):
    r = session.interact("calendar")
    assert "4월 27일" in r.message
