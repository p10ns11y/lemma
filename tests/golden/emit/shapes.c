#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

static void lm_trap(const char *msg) {
    fprintf(stderr, "panic: %s\n", msg);
    fflush(stderr);
    abort();
}

static inline __attribute__((always_inline)) int32_t lm_add_i32(int32_t a, int32_t b) {
    int32_t r;
    if (__builtin_add_overflow(a, b, &r)) {
        lm_trap("integer overflow");
    }
    return r;
}

static inline __attribute__((always_inline)) int32_t lm_sub_i32(int32_t a, int32_t b) {
    int32_t r;
    if (__builtin_sub_overflow(a, b, &r)) {
        lm_trap("integer overflow");
    }
    return r;
}

static inline __attribute__((always_inline)) int32_t lm_mul_i32(int32_t a, int32_t b) {
    int32_t r;
    if (__builtin_mul_overflow(a, b, &r)) {
        lm_trap("integer overflow");
    }
    return r;
}

static inline __attribute__((always_inline)) int32_t lm_neg_i32(int32_t x) {
    int32_t r;
    if (__builtin_sub_overflow(INT32_C(0), x, &r)) {
        lm_trap("integer overflow");
    }
    return r;
}

static inline __attribute__((always_inline)) int32_t lm_div_i32(int32_t a, int32_t b) {
    if (b == 0) {
        lm_trap("division by zero");
    }
    if (a == INT32_MIN && b == -1) {
        lm_trap("integer overflow");
    }
    return a / b;
}

static inline __attribute__((always_inline)) int32_t lm_mod_i32(int32_t a, int32_t b) {
    if (b == 0) {
        lm_trap("modulo by zero");
    }
    if (a == INT32_MIN && b == -1) {
        lm_trap("integer overflow");
    }
    return a % b;
}

typedef enum {
    lm_e_geom_Quadrant_Origin,
    lm_e_geom_Quadrant_First,
    lm_e_geom_Quadrant_Other
} lm_t_geom_Quadrant;

typedef struct {
    int32_t f_x;
    int32_t f_y;
} lm_t_geom_Point;

typedef struct {
    const lm_t_geom_Point *data;
    int32_t len;
} lm_slice_geom_Point;

static lm_t_geom_Point lm_idx_geom_Point(lm_slice_geom_Point s, int32_t i) {
    if (i < 0 || i >= s.len) {
        fprintf(stderr, "panic: slice index %" PRId32 " out of bounds (len %" PRId32 ")\n", i, s.len);
        fflush(stderr);
        abort();
    }
    return s.data[i];
}

static int32_t lm_geom_abs_u5f_i32(int32_t v_n);
static int32_t lm_geom_manhattan(lm_t_geom_Point v_p);
static lm_t_geom_Quadrant lm_geom_classify(lm_t_geom_Point v_p);
static int32_t lm_geom_sum_u5f_manhattan(lm_slice_geom_Point v_pts);
int main(void);

static int32_t lm_geom_abs_u5f_i32(int32_t v_n) {
    bool t_1;
    t_1 = (v_n < INT32_C(0));
    if (t_1) {
        int32_t t_2;
        t_2 = lm_neg_i32(v_n);
        return (int32_t)(t_2);
    }
    return (int32_t)(v_n);
}

static int32_t lm_geom_manhattan(lm_t_geom_Point v_p) {
    int32_t t_1;
    t_1 = lm_geom_abs_u5f_i32((v_p).f_x);
    int32_t t_2;
    t_2 = lm_geom_abs_u5f_i32((v_p).f_y);
    int32_t t_3;
    t_3 = lm_add_i32(t_1, t_2);
    return (int32_t)(t_3);
}

static lm_t_geom_Quadrant lm_geom_classify(lm_t_geom_Point v_p) {
    bool t_1;
    t_1 = ((v_p).f_x == INT32_C(0));
    bool t_2;
    t_2 = t_1;
    if (t_2) {
        bool t_3;
        t_3 = ((v_p).f_y == INT32_C(0));
        t_2 = t_3;
    } else {
        t_2 = false;
    }
    if (t_2) {
        return (lm_t_geom_Quadrant)(lm_e_geom_Quadrant_Origin);
    }
    bool t_4;
    t_4 = ((v_p).f_x > INT32_C(0));
    bool t_5;
    t_5 = t_4;
    if (t_5) {
        bool t_6;
        t_6 = ((v_p).f_y > INT32_C(0));
        t_5 = t_6;
    } else {
        t_5 = false;
    }
    if (t_5) {
        return (lm_t_geom_Quadrant)(lm_e_geom_Quadrant_First);
    }
    return (lm_t_geom_Quadrant)(lm_e_geom_Quadrant_Other);
}

static int32_t lm_geom_sum_u5f_manhattan(lm_slice_geom_Point v_pts) {
    int32_t t_1;
    {
        int32_t t_2;
        t_2 = INT32_C(0);
        lm_t_geom_Point v_p;
        t_1 = INT32_C(0);
        for (; t_2 < (v_pts).len; ) {
            v_p = lm_idx_geom_Point(v_pts, t_2);
            int32_t t_3;
            t_3 = lm_geom_manhattan(v_p);
            if (__builtin_add_overflow(t_1, t_3, &t_1)) { lm_trap("integer overflow"); }
            t_2 = (t_2 + INT32_C(1));
        }
    }
    return (int32_t)(t_1);
}

int main(void) {
    lm_t_geom_Point t_1;
    t_1 = (lm_t_geom_Point){ .f_x = INT32_C(3), .f_y = INT32_C(4) };
    lm_t_geom_Point v_p1 = t_1;
    lm_t_geom_Point t_2;
    t_2 = (lm_t_geom_Point){ .f_x = INT32_C(-2), .f_y = INT32_C(5) };
    lm_t_geom_Point v_p2 = t_2;
    lm_t_geom_Point t_3;
    t_3 = (lm_t_geom_Point){ .f_x = INT32_C(0), .f_y = INT32_C(0) };
    lm_t_geom_Point v_origin = t_3;
    lm_slice_geom_Point t_4;
    t_4 = (lm_slice_geom_Point){ (const lm_t_geom_Point[]){ v_p1, v_p2, v_origin }, INT32_C(3) };
    lm_slice_geom_Point v_pts = t_4;
    int32_t t_5;
    t_5 = lm_geom_sum_u5f_manhattan(v_pts);
    int32_t v_total = t_5;
    lm_t_geom_Quadrant t_6;
    t_6 = lm_geom_classify(v_p1);
    bool t_7;
    t_7 = (t_6 == lm_e_geom_Quadrant_First);
    bool v_is_u5f_first = t_7;
    lm_t_geom_Quadrant t_8;
    t_8 = lm_geom_classify(v_origin);
    bool t_9;
    t_9 = (t_8 == lm_e_geom_Quadrant_Origin);
    bool v_is_u5f_origin = t_9;
    printf("%" PRId32 "\n", v_total);
    printf("%s\n", (v_is_u5f_first) ? "true" : "false");
    printf("%s\n", (v_is_u5f_origin) ? "true" : "false");
    return (int)(INT32_C(0));
}

