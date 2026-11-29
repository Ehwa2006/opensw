/* scenario_data.c - 방/퍼즐 데이터. 새 방은 여기에 ScenarioDef 를 추가하고 g_scenarios 에 등록한다. */
#include <stddef.h>
#include "scenario_data.h"

/* ===================== 시나리오: 버려진 서재 ===================== */
static const ItemDef study_items[] = {
    {"note", "구겨진 쪽지", "서랍 비밀번호는 달력에 표시된 날짜(월일, 4자리)라고 적혀 있다."},
    {"key",  "낡은 열쇠",   "문을 열 수 있을 것 같은 열쇠."},
};

static const ObjectDef study_objects[] = {
    {"bookshelf", "책장", "먼지 쌓인 책장이다. 책 사이에 접힌 쪽지가 꽂혀 있다.",
        NULL, NULL, NULL, "note"},
    {"calendar", "달력", "4월 27일에 빨간 동그라미가 그려져 있다.",
        NULL, NULL, NULL, NULL},
    {"drawer", "책상 서랍", "책상 서랍이다.",
        "p_drawer", "4자리 숫자 자물쇠가 걸려 있다.", "서랍이 열려 있다. 안은 비었다.", NULL},
    {"door", "문", "서재의 문이다.",
        "p_door", "굳게 잠긴 문. 열쇠 구멍이 있다.", "문이 열려 있다!", NULL},
};

static const PuzzleDef study_puzzles[] = {
    {"p_drawer", PZ_CODE, "4자리 비밀번호를 입력하세요.", "0427", NULL, 0, "key",
        "찰칵! 서랍이 열렸고, 안에서 열쇠를 찾았다.", "자물쇠가 열리지 않는다.",
        {"방 안의 오브젝트를 하나씩 조사해 보자.",
         "책장과 달력을 확인해 보자. 쪽지가 달력을 가리킨다.",
         "달력의 빨간 동그라미 날짜가 답이다. 월일 4자리."}, 3},
    {"p_door", PZ_ITEM, "", NULL, "key", 1, NULL,
        "열쇠가 맞았다. 문이 열린다! 탈출 성공!", "이 물건으로는 열리지 않는다.",
        {"문을 열려면 무언가가 필요하다.",
         "서랍 안에 있던 열쇠를 문에 사용해 보자."}, 2},
};

static const ScenarioDef study_room = {
    "study_room", "버려진 서재",
    "눈을 떠보니 낯선 서재다. 문은 굳게 잠겨 있다. 10분 안에 탈출해야 한다.",
    600, 10, 15,
    study_items,   sizeof study_items / sizeof study_items[0],
    study_objects, sizeof study_objects / sizeof study_objects[0],
    study_puzzles, sizeof study_puzzles / sizeof study_puzzles[0],
    "p_door",
    {"p_drawer", "p_door"}, 2,
};

/* ===================== 등록 ===================== */
const ScenarioDef *const g_scenarios[] = { &study_room };
const int g_scenario_count = sizeof g_scenarios / sizeof g_scenarios[0];
