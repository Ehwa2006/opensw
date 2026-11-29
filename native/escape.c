/*
 * escape.c - 방탈출 게임 코어 구현
 *
 * 규칙 위반(없는 id, 이미 끝난 게임 등)은 out->error = 1 로,
 * 정상 처리된 실패(오답, 안 맞는 아이템)는 error = 0, ok = 0 으로 돌려준다.
 */
#include "escape.h"
#include "scenario_data.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct EgGame {
    const ScenarioDef *sc;
    int status;

    int n_inv;
    const char *inv[EG_MAX_INV];       /* 시나리오 데이터를 가리키는 아이템 id */
    int solved[EG_MAX_PUZ];            /* puzzle index -> 해결 여부 */
    int looted[EG_MAX_OBJ];            /* object index -> 이미 아이템을 줬는지 */
    int hints_used[EG_MAX_PUZ];        /* puzzle index -> 사용한 힌트 수 */

    double started;
    double deadline;
    double ended;
    int has_ended;
    double last_hint;
    int has_last_hint;
};

/* ------------------------------------------------------------------ */
/* 작은 도우미들                                                       */
/* ------------------------------------------------------------------ */
static void copy_str(char *dst, size_t n, const char *src)
{
    if (!src) {
        dst[0] = '\0';
        return;
    }
    snprintf(dst, n, "%s", src);
}

/* 앞뒤 공백을 무시하고 ASCII 대소문자를 구분하지 않고 비교 */
static int answers_equal(const char *a, const char *b)
{
    while (a && isspace((unsigned char)*a)) a++;
    while (b && isspace((unsigned char)*b)) b++;
    if (!a || !b) return 0;

    size_t la = strlen(a), lb = strlen(b);
    while (la > 0 && isspace((unsigned char)a[la - 1])) la--;
    while (lb > 0 && isspace((unsigned char)b[lb - 1])) lb--;
    if (la != lb) return 0;

    for (size_t i = 0; i < la; i++) {
        if (tolower((unsigned char)a[i]) != tolower((unsigned char)b[i])) return 0;
    }
    return 1;
}

static int find_item(const ScenarioDef *sc, const char *id)
{
    if (!id) return -1;
    for (int i = 0; i < sc->n_items; i++)
        if (strcmp(sc->items[i].id, id) == 0) return i;
    return -1;
}

static int find_object(const ScenarioDef *sc, const char *id)
{
    if (!id) return -1;
    for (int i = 0; i < sc->n_objects; i++)
        if (strcmp(sc->objects[i].id, id) == 0) return i;
    return -1;
}

static int find_puzzle(const ScenarioDef *sc, const char *id)
{
    if (!id) return -1;
    for (int i = 0; i < sc->n_puzzles; i++)
        if (strcmp(sc->puzzles[i].id, id) == 0) return i;
    return -1;
}

static int has_item(const EgGame *g, const char *item_id)
{
    for (int i = 0; i < g->n_inv; i++)
        if (strcmp(g->inv[i], item_id) == 0) return 1;
    return 0;
}

static void inv_add(EgGame *g, const char *item_id)
{
    if (has_item(g, item_id) || g->n_inv >= EG_MAX_INV) return;
    int idx = find_item(g->sc, item_id);
    if (idx >= 0) g->inv[g->n_inv++] = g->sc->items[idx].id;
}

static void inv_remove(EgGame *g, const char *item_id)
{
    for (int i = 0; i < g->n_inv; i++) {
        if (strcmp(g->inv[i], item_id) == 0) {
            for (int j = i; j < g->n_inv - 1; j++) g->inv[j] = g->inv[j + 1];
            g->n_inv--;
            return;
        }
    }
}

static double remaining_at(const EgGame *g, double now)
{
    double t = g->has_ended ? g->ended : now;
    double rem = g->deadline - t;
    return rem > 0 ? rem : 0;
}

static int total_hints(const EgGame *g)
{
    int sum = 0;
    for (int i = 0; i < g->sc->n_puzzles; i++) sum += g->hints_used[i];
    return sum;
}

static void result_error(EgGame *g, EgResult *r, const char *code, const char *msg)
{
    r->ok = 0;
    r->error = 1;
    r->status = g->status;
    copy_str(r->code, sizeof r->code, code);
    copy_str(r->message, sizeof r->message, msg);
}

/* 행동 전 공통 검사: 시간 반영 후 진행 중이 아니면 에러 */
static int require_playing(EgGame *g, double now, EgResult *r)
{
    eg_tick(g, now);
    if (g->status != EG_PLAYING) {
        result_error(g, r, "game_over", "이미 끝난 게임이다.");
        return 0;
    }
    return 1;
}

/* 퍼즐 해결 처리: 보상 지급, 탈출 판정 */
static void solve_puzzle(EgGame *g, int pi, double now, EgResult *r)
{
    const PuzzleDef *p = &g->sc->puzzles[pi];
    g->solved[pi] = 1;

    r->ok = 1;
    copy_str(r->solved_puzzle, sizeof r->solved_puzzle, p->id);
    copy_str(r->message, sizeof r->message, p->success_message);

    if (p->reward_item) {
        inv_add(g, p->reward_item);
        copy_str(r->gained_item, sizeof r->gained_item, p->reward_item);
    }
    if (strcmp(p->id, g->sc->exit_puzzle) == 0) {
        g->status = EG_CLEARED;
        g->ended = now;
        g->has_ended = 1;
        r->cleared = 1;
    }
    r->status = g->status;
}

/* ------------------------------------------------------------------ */
/* 시나리오 목록                                                       */
/* ------------------------------------------------------------------ */
int eg_scenario_count(void)
{
    return g_scenario_count;
}

int eg_scenario_at(int index, EgScenarioInfo *out)
{
    if (index < 0 || index >= g_scenario_count) return -1;
    const ScenarioDef *sc = g_scenarios[index];

    memset(out, 0, sizeof *out);
    copy_str(out->id, sizeof out->id, sc->id);
    copy_str(out->title, sizeof out->title, sc->title);
    copy_str(out->intro, sizeof out->intro, sc->intro);
    out->time_limit_sec = sc->time_limit_sec;
    out->wrong_penalty_sec = sc->wrong_penalty_sec;
    out->hint_cooldown_sec = sc->hint_cooldown_sec;
    out->n_objects = sc->n_objects;
    for (int i = 0; i < sc->n_objects && i < EG_MAX_OBJ; i++) {
        copy_str(out->objects[i].id, sizeof out->objects[i].id, sc->objects[i].id);
        copy_str(out->objects[i].name, sizeof out->objects[i].name, sc->objects[i].name);
    }
    return 0;
}

/* ------------------------------------------------------------------ */
/* 생명주기                                                            */
/* ------------------------------------------------------------------ */
EgGame *eg_create(const char *scenario_id, double now)
{
    if (!scenario_id) return NULL;
    for (int i = 0; i < g_scenario_count; i++) {
        const ScenarioDef *sc = g_scenarios[i];
        if (strcmp(sc->id, scenario_id) != 0) continue;
        if (sc->n_objects > EG_MAX_OBJ || sc->n_puzzles > EG_MAX_PUZ) return NULL;

        EgGame *g = calloc(1, sizeof *g);
        if (!g) return NULL;
        g->sc = sc;
        g->status = EG_PLAYING;
        g->started = now;
        g->deadline = now + sc->time_limit_sec;
        return g;
    }
    return NULL;
}

void eg_destroy(EgGame *g)
{
    free(g);
}

void eg_tick(EgGame *g, double now)
{
    if (g->status == EG_PLAYING && now >= g->deadline) {
        g->status = EG_FAILED;
        g->ended = now;
        g->has_ended = 1;
    }
}

/* ------------------------------------------------------------------ */
/* 플레이어 행동                                                       */
/* ------------------------------------------------------------------ */
void eg_interact(EgGame *g, const char *object_id, double now, EgResult *r)
{
    memset(r, 0, sizeof *r);
    if (!require_playing(g, now, r)) return;

    int oi = find_object(g->sc, object_id);
    if (oi < 0) {
        result_error(g, r, "unknown_object", "알 수 없는 오브젝트다.");
        return;
    }
    const ObjectDef *o = &g->sc->objects[oi];
    const char *text = o->description;

    r->ok = 1;
    copy_str(r->object_id, sizeof r->object_id, o->id);

    if (o->puzzle_id) {
        int pi = find_puzzle(g->sc, o->puzzle_id);
        if (pi >= 0 && g->solved[pi]) {
            if (o->solved_description) text = o->solved_description;
        } else if (pi >= 0) {
            const PuzzleDef *p = &g->sc->puzzles[pi];
            if (o->locked_description) text = o->locked_description;
            copy_str(r->puzzle_id, sizeof r->puzzle_id, p->id);
            copy_str(r->puzzle_kind, sizeof r->puzzle_kind, p->kind == PZ_CODE ? "code" : "item");
            copy_str(r->puzzle_prompt, sizeof r->puzzle_prompt, p->prompt);
        }
    } else if (o->gives_item && !g->looted[oi]) {
        g->looted[oi] = 1;
        inv_add(g, o->gives_item);
        copy_str(r->gained_item, sizeof r->gained_item, o->gives_item);
    }

    copy_str(r->message, sizeof r->message, text);
    r->status = g->status;
}

void eg_use_item(EgGame *g, const char *item_id, const char *target_id, double now, EgResult *r)
{
    memset(r, 0, sizeof *r);
    if (!require_playing(g, now, r)) return;

    if (!item_id || !has_item(g, item_id)) {
        result_error(g, r, "not_in_inventory", "그런 물건을 갖고 있지 않다.");
        return;
    }
    int oi = find_object(g->sc, target_id);
    if (oi < 0) {
        result_error(g, r, "unknown_object", "알 수 없는 오브젝트다.");
        return;
    }
    const ObjectDef *o = &g->sc->objects[oi];
    int pi = o->puzzle_id ? find_puzzle(g->sc, o->puzzle_id) : -1;

    if (pi < 0) {
        r->ok = 0;
        r->status = g->status;
        copy_str(r->code, sizeof r->code, "no_effect");
        copy_str(r->message, sizeof r->message, "아무 일도 일어나지 않았다.");
        return;
    }
    if (g->solved[pi]) {
        result_error(g, r, "already_solved", "이미 해결한 퍼즐이다.");
        return;
    }

    const PuzzleDef *p = &g->sc->puzzles[pi];
    if (p->kind != PZ_ITEM || !p->required_item || strcmp(p->required_item, item_id) != 0) {
        r->ok = 0;
        r->status = g->status;
        copy_str(r->code, sizeof r->code, "wrong_item");
        copy_str(r->message, sizeof r->message, p->fail_message);
        return;
    }

    if (p->consume_item) inv_remove(g, item_id);
    solve_puzzle(g, pi, now, r);
}

void eg_submit_answer(EgGame *g, const char *puzzle_id, const char *answer, double now, EgResult *r)
{
    memset(r, 0, sizeof *r);
    if (!require_playing(g, now, r)) return;

    int pi = find_puzzle(g->sc, puzzle_id);
    if (pi < 0) {
        result_error(g, r, "unknown_puzzle", "알 수 없는 퍼즐이다.");
        return;
    }
    const PuzzleDef *p = &g->sc->puzzles[pi];
    if (p->kind != PZ_CODE) {
        result_error(g, r, "not_a_code_puzzle", "비밀번호로 푸는 퍼즐이 아니다.");
        return;
    }
    if (g->solved[pi]) {
        result_error(g, r, "already_solved", "이미 해결한 퍼즐이다.");
        return;
    }

    if (answers_equal(answer, p->answer)) {
        solve_puzzle(g, pi, now, r);
        return;
    }

    /* 오답: 제한 시간이 줄어든다 */
    g->deadline -= g->sc->wrong_penalty_sec;
    eg_tick(g, now);

    r->ok = 0;
    r->penalty_sec = g->sc->wrong_penalty_sec;
    r->status = g->status;
    copy_str(r->code, sizeof r->code, "wrong_answer");
    snprintf(r->message, sizeof r->message, "%s (시간 -%d초)", p->fail_message, g->sc->wrong_penalty_sec);
}

void eg_begin_hint(EgGame *g, double now, EgHint *h)
{
    memset(h, 0, sizeof *h);
    EgResult tmp;
    memset(&tmp, 0, sizeof tmp);

    if (!require_playing(g, now, &tmp)) {
        copy_str(h->code, sizeof h->code, tmp.code);
        copy_str(h->message, sizeof h->message, tmp.message);
        return;
    }

    int cooldown = g->sc->hint_cooldown_sec;
    if (g->has_last_hint && now - g->last_hint < cooldown) {
        double left = cooldown - (now - g->last_hint);
        int wait = (int)left;
        if ((double)wait < left) wait++;  /* 올림 */
        copy_str(h->code, sizeof h->code, "hint_cooldown");
        snprintf(h->message, sizeof h->message, "힌트는 %d초 뒤에 다시 요청할 수 있다.", wait);
        return;
    }

    int target = -1;
    for (int i = 0; i < g->sc->n_order; i++) {
        int pi = find_puzzle(g->sc, g->sc->puzzle_order[i]);
        if (pi >= 0 && !g->solved[pi]) { target = pi; break; }
    }
    if (target < 0) {
        copy_str(h->code, sizeof h->code, "no_hint");
        copy_str(h->message, sizeof h->message, "더 줄 힌트가 없다.");
        return;
    }

    const PuzzleDef *p = &g->sc->puzzles[target];
    int level = g->hints_used[target];
    const char *text = "주변을 더 자세히 살펴보자.";
    if (p->n_hints > 0) text = p->hints[level < p->n_hints ? level : p->n_hints - 1];

    g->hints_used[target]++;
    g->last_hint = now;
    g->has_last_hint = 1;

    h->ok = 1;
    h->level = level;
    copy_str(h->puzzle_id, sizeof h->puzzle_id, p->id);
    copy_str(h->text, sizeof h->text, text);
}

/* ------------------------------------------------------------------ */
/* 조회                                                                */
/* ------------------------------------------------------------------ */
void eg_get_state(EgGame *g, double now, EgState *s)
{
    memset(s, 0, sizeof *s);
    eg_tick(g, now);

    double t = g->has_ended ? g->ended : now;
    s->status = g->status;
    s->remaining = remaining_at(g, now);
    s->elapsed = t > g->started ? t - g->started : 0;
    s->hints_used = total_hints(g);

    s->n_inventory = g->n_inv;
    for (int i = 0; i < g->n_inv; i++)
        copy_str(s->inventory[i], sizeof s->inventory[i], g->inv[i]);

    for (int i = 0; i < g->sc->n_puzzles; i++) {
        if (g->solved[i] && s->n_solved < EG_MAX_PUZ)
            copy_str(s->solved[s->n_solved++], EG_ID_LEN, g->sc->puzzles[i].id);
    }

    if (g->status == EG_CLEARED) {
        int score = 1000 + (int)s->remaining * 5 - s->hints_used * 100;
        s->score = score > 0 ? score : 0;
    }
}

int eg_item_info(const EgGame *g, const char *item_id, EgItemInfo *out)
{
    int idx = find_item(g->sc, item_id);
    if (idx < 0) return -1;
    const ItemDef *it = &g->sc->items[idx];
    memset(out, 0, sizeof *out);
    copy_str(out->id, sizeof out->id, it->id);
    copy_str(out->name, sizeof out->name, it->name);
    copy_str(out->description, sizeof out->description, it->description);
    return 0;
}
