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

typedef struct {
    int32_t f_x;
    int32_t f_y;
} lm_t_mix_u5f_points_Point;

static int32_t lm_mix_u5f_points_mix(int32_t v_i);
int main(void);

static int32_t lm_mix_u5f_points_mix(int32_t v_i) {
    int32_t t_1;
    t_1 = lm_mod_i32(v_i, INT32_C(1009));
    int32_t t_2;
    t_2 = lm_div_i32(v_i, INT32_C(1009));
    int32_t t_3;
    t_3 = lm_mod_i32(t_2, INT32_C(1009));
    lm_t_mix_u5f_points_Point t_4;
    t_4 = (lm_t_mix_u5f_points_Point){ .f_x = t_1, .f_y = t_3 };
    lm_t_mix_u5f_points_Point v_p = t_4;
    int32_t t_5;
    {
        int32_t t_6;
        int32_t t_7;
        t_6 = INT32_C(0);
        t_7 = INT32_C(24);
        int32_t v_k = t_6;
        t_5 = INT32_C(0);
        for (; v_k < t_7; ) {
            int32_t t_8;
            t_8 = ((v_p).f_x + v_k);
            int32_t t_9;
            t_9 = lm_mod_i32(t_8, INT32_C(97));
            int32_t t_10;
            t_10 = ((v_p).f_y + v_k);
            int32_t t_11;
            t_11 = lm_mod_i32(t_10, INT32_C(89));
            int32_t t_12;
            t_12 = (t_9 + t_11);
            if (__builtin_add_overflow(t_5, t_12, &t_5)) { lm_trap("integer overflow"); }
            v_k = (v_k + INT32_C(1));
        }
    }
    int32_t v_inner = t_5;
    int32_t t_13;
    t_13 = lm_mod_i32(v_inner, INT32_C(50));
    return (int32_t)(t_13);
}

int main(void) {
    int32_t t_1;
    {
        int32_t t_2;
        int32_t t_3;
        t_2 = INT32_C(0);
        t_3 = INT32_C(1500000);
        int32_t v_i = t_2;
        t_1 = INT32_C(0);
        for (; v_i < t_3; ) {
            int32_t t_4;
            t_4 = lm_mix_u5f_points_mix(v_i);
            if (__builtin_add_overflow(t_1, t_4, &t_1)) { lm_trap("integer overflow"); }
            v_i = (v_i + INT32_C(1));
        }
    }
    int32_t v_checksum = t_1;
    printf("%" PRId32 "\n", v_checksum);
    return (int)(INT32_C(0));
}

