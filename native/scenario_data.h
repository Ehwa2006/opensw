/* scenario_data.h - 시나리오(방) 정의 구조체. 코어 내부용. */
#ifndef SCENARIO_DATA_H
#define SCENARIO_DATA_H

typedef struct {
    const char *id, *name, *description;
} ItemDef;

typedef struct {
    const char *id, *name, *description;
    const char *puzzle_id;            /* 없으면 NULL */
    const char *locked_description;   /* 퍼즐이 안 풀렸을 때 */
    const char *solved_description;   /* 퍼즐이 풀린 뒤 */
    const char *gives_item;           /* 퍼즐 없는 오브젝트: 처음 조사할 때 얻는 아이템 */
} ObjectDef;

typedef enum { PZ_CODE = 0, PZ_ITEM = 1 } PuzzleKind;

typedef struct {
    const char *id;
    PuzzleKind kind;
    const char *prompt;
    const char *answer;         /* PZ_CODE */
    const char *required_item;  /* PZ_ITEM */
    int consume_item;
    const char *reward_item;
    const char *success_message;
    const char *fail_message;
    const char *hints[4];
    int n_hints;
} PuzzleDef;

typedef struct {
    const char *id, *title, *intro;
    int time_limit_sec, wrong_penalty_sec, hint_cooldown_sec;
    const ItemDef *items;       int n_items;
    const ObjectDef *objects;   int n_objects;
    const PuzzleDef *puzzles;   int n_puzzles;
    const char *exit_puzzle;                 /* 이 퍼즐을 풀면 탈출 */
    const char *puzzle_order[8]; int n_order; /* 힌트가 가리키는 진행 순서 */
} ScenarioDef;

extern const ScenarioDef *const g_scenarios[];
extern const int g_scenario_count;

#endif
