/*
 * escape.h - 방탈출 게임 코어 (C 라이브러리)
 *
 * 게임 규칙(퍼즐 판정, 인벤토리, 시간, 힌트, 점수)을 전부 C로 구현한다.
 * 소켓 통신은 Python(python-socketio)이 맡고, ctypes 로 이 라이브러리를 호출한다.
 * 시간은 호출자가 now(초, 단조 증가)로 넘겨준다 -> 코어는 시계를 모르므로 테스트가 쉽다.
 */
#ifndef ESCAPE_H
#define ESCAPE_H

#include <stddef.h>

#ifdef _WIN32
#define EG_API __declspec(dllexport)
#else
#define EG_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define EG_ID_LEN   32
#define EG_NAME_LEN 64
#define EG_MSG_LEN  512
#define EG_MAX_INV  16
#define EG_MAX_OBJ  16
#define EG_MAX_PUZ  16

enum { EG_PLAYING = 0, EG_CLEARED = 1, EG_FAILED = 2 };

typedef struct EgGame EgGame; /* 불투명 핸들 */

/* 행동(interact / use_item / submit_answer) 1회의 결과 */
typedef struct {
    int ok;           /* 1: 성공, 0: 실패 */
    int error;        /* 1: 규칙 위반(없는 id, 게임 종료 등), 0: 정상 처리된 실패(오답 등) */
    int status;       /* 행동 직후 게임 상태 (EG_PLAYING / EG_CLEARED / EG_FAILED) */
    int cleared;      /* 1: 이 행동으로 탈출 성공 */
    int penalty_sec;  /* 오답으로 깎인 시간 */
    char code[EG_ID_LEN];           /* 실패 이유 코드 ("wrong_answer" 등) */
    char message[EG_MSG_LEN];       /* 화면에 보여줄 문장 */
    char object_id[EG_ID_LEN];      /* interact 한 오브젝트 */
    char gained_item[EG_ID_LEN];    /* 이번에 얻은 아이템 id */
    char solved_puzzle[EG_ID_LEN];  /* 이번에 푼 퍼즐 id */
    char puzzle_id[EG_ID_LEN];      /* 오브젝트에 걸린 미해결 퍼즐 id */
    char puzzle_kind[EG_ID_LEN];    /* "code" | "item" */
    char puzzle_prompt[EG_MSG_LEN];
} EgResult;

typedef struct {
    int ok;
    int level;                 /* 0부터 시작하는 힌트 단계 */
    char code[EG_ID_LEN];      /* ok == 0 일 때 이유 */
    char message[EG_MSG_LEN];  /* ok == 0 일 때 안내 문장 */
    char puzzle_id[EG_ID_LEN];
    char text[EG_MSG_LEN];     /* 기본(스크립트) 힌트 문장 */
} EgHint;

typedef struct {
    char id[EG_ID_LEN];
    char name[EG_NAME_LEN];
    char description[EG_MSG_LEN];
} EgItemInfo;

typedef struct {
    int status;
    int hints_used;
    int score;
    int n_inventory;
    int n_solved;
    double remaining;  /* 남은 시간(초) */
    double elapsed;    /* 경과 시간(초) */
    char inventory[EG_MAX_INV][EG_ID_LEN];
    char solved[EG_MAX_PUZ][EG_ID_LEN];
} EgState;

typedef struct {
    char id[EG_ID_LEN];
    char name[EG_NAME_LEN];
} EgObjectInfo;

typedef struct {
    int time_limit_sec;
    int wrong_penalty_sec;
    int hint_cooldown_sec;
    int n_objects;
    char id[EG_ID_LEN];
    char title[EG_NAME_LEN];
    char intro[EG_MSG_LEN];
    EgObjectInfo objects[EG_MAX_OBJ];
} EgScenarioInfo;

/* ---- 시나리오 목록 ---- */
EG_API int  eg_scenario_count(void);
EG_API int  eg_scenario_at(int index, EgScenarioInfo *out);   /* 0: 성공, -1: 범위 밖 */

/* ---- 게임 생명주기 ---- */
EG_API EgGame *eg_create(const char *scenario_id, double now); /* 없는 시나리오면 NULL */
EG_API void    eg_destroy(EgGame *g);
EG_API void    eg_tick(EgGame *g, double now);                 /* 시간 초과 반영 */

/* ---- 플레이어 행동 ---- */
EG_API void eg_interact(EgGame *g, const char *object_id, double now, EgResult *out);
EG_API void eg_use_item(EgGame *g, const char *item_id, const char *target_id, double now, EgResult *out);
EG_API void eg_submit_answer(EgGame *g, const char *puzzle_id, const char *answer, double now, EgResult *out);
EG_API void eg_begin_hint(EgGame *g, double now, EgHint *out);

/* ---- 조회 ---- */
EG_API void eg_get_state(EgGame *g, double now, EgState *out);
EG_API int  eg_item_info(const EgGame *g, const char *item_id, EgItemInfo *out); /* 0 / -1 */

#ifdef __cplusplus
}
#endif
#endif /* ESCAPE_H */
