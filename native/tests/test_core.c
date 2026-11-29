/* C 코어 단위 테스트. 실행: make test */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "../escape.h"

static int passed = 0;
#define CHECK(cond) do { assert(cond); passed++; } while (0)

static void test_full_playthrough(void)
{
    double t = 1000.0;
    EgGame *g = eg_create("study_room", t);
    CHECK(g != NULL);

    EgResult r;
    eg_interact(g, "bookshelf", t, &r);
    CHECK(r.ok && strcmp(r.gained_item, "note") == 0);

    eg_interact(g, "drawer", t, &r);
    CHECK(r.ok && strcmp(r.puzzle_id, "p_drawer") == 0 && strcmp(r.puzzle_kind, "code") == 0);

    eg_submit_answer(g, "p_drawer", "  0427 ", t, &r);   /* 공백 무시 */
    CHECK(r.ok && strcmp(r.gained_item, "key") == 0);

    eg_use_item(g, "key", "door", t + 5, &r);
    CHECK(r.ok && r.cleared && r.status == EG_CLEARED);

    EgState s;
    eg_get_state(g, t + 100, &s);                         /* 종료 후엔 시간이 멈춘다 */
    CHECK(s.status == EG_CLEARED);
    CHECK(s.n_inventory == 1);                            /* key 는 소모됨, note 만 남음 */
    CHECK(s.score == 1000 + 595 * 5);
    CHECK(s.elapsed > 4.9 && s.elapsed < 5.1);

    eg_destroy(g);
}

static void test_wrong_answer_penalty_and_timeout(void)
{
    double t = 0.0;
    EgGame *g = eg_create("study_room", t);
    EgResult r;

    eg_submit_answer(g, "p_drawer", "0000", t, &r);
    CHECK(!r.ok && !r.error && strcmp(r.code, "wrong_answer") == 0 && r.penalty_sec == 10);

    EgState s;
    eg_get_state(g, t, &s);
    CHECK(s.remaining == 590.0);

    eg_interact(g, "calendar", t + 591, &r);              /* 시간 초과 */
    CHECK(!r.ok && r.error && strcmp(r.code, "game_over") == 0);
    eg_get_state(g, t + 591, &s);
    CHECK(s.status == EG_FAILED && s.score == 0);

    eg_destroy(g);
}

static void test_rule_errors(void)
{
    EgGame *g = eg_create("study_room", 0);
    EgResult r;

    eg_use_item(g, "key", "door", 0, &r);
    CHECK(r.error && strcmp(r.code, "not_in_inventory") == 0);

    eg_interact(g, "nope", 0, &r);
    CHECK(r.error && strcmp(r.code, "unknown_object") == 0);

    eg_submit_answer(g, "p_door", "x", 0, &r);
    CHECK(r.error && strcmp(r.code, "not_a_code_puzzle") == 0);

    eg_destroy(g);
    CHECK(eg_create("no_such_room", 0) == NULL);
}

static void test_looting_once(void)
{
    EgGame *g = eg_create("study_room", 0);
    EgResult r;
    eg_interact(g, "bookshelf", 0, &r);
    CHECK(strcmp(r.gained_item, "note") == 0);
    eg_interact(g, "bookshelf", 1, &r);
    CHECK(r.gained_item[0] == '\0');                      /* 두 번째엔 아이템 없음 */
    eg_destroy(g);
}

static void test_hints(void)
{
    EgGame *g = eg_create("study_room", 0);
    EgHint h;

    eg_begin_hint(g, 0, &h);
    CHECK(h.ok && h.level == 0 && strcmp(h.puzzle_id, "p_drawer") == 0);

    eg_begin_hint(g, 5, &h);                              /* 쿨다운 */
    CHECK(!h.ok && strcmp(h.code, "hint_cooldown") == 0);

    eg_begin_hint(g, 15, &h);
    CHECK(h.ok && h.level == 1);

    EgState s;
    eg_get_state(g, 15, &s);
    CHECK(s.hints_used == 2);
    eg_destroy(g);
}

static void test_scenario_info(void)
{
    EgScenarioInfo info;
    CHECK(eg_scenario_count() >= 1);
    CHECK(eg_scenario_at(0, &info) == 0);
    CHECK(strcmp(info.id, "study_room") == 0 && info.n_objects == 4);
    CHECK(eg_scenario_at(99, &info) == -1);
}

int main(void)
{
    test_full_playthrough();
    test_wrong_answer_penalty_and_timeout();
    test_rule_errors();
    test_looting_once();
    test_hints();
    test_scenario_info();
    printf("C core tests passed (%d checks)\n", passed);
    return 0;
}
