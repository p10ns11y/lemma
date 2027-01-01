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

static int32_t lm_math_add(int32_t v_a, int32_t v_b);
static int32_t lm_math_sub(int32_t v_a, int32_t v_b);
static bool lm_math_both_u5f_positive(int32_t v_a, int32_t v_b);
static bool lm_math_is_u5f_positive(int32_t v_n);
int main(void);

static int32_t lm_math_add(int32_t v_a, int32_t v_b) {
    int32_t t_1;
    t_1 = lm_add_i32(v_a, v_b);
    return (int32_t)(t_1);
}

static int32_t lm_math_sub(int32_t v_a, int32_t v_b) {
    int32_t t_1;
    t_1 = lm_sub_i32(v_a, v_b);
    return (int32_t)(t_1);
}

static bool lm_math_both_u5f_positive(int32_t v_a, int32_t v_b) {
    bool t_1;
    t_1 = lm_math_is_u5f_positive(v_a);
    bool t_2;
    t_2 = t_1;
    if (t_2) {
        bool t_3;
        t_3 = lm_math_is_u5f_positive(v_b);
        t_2 = t_3;
    } else {
        t_2 = false;
    }
    return (bool)(t_2);
}

static bool lm_math_is_u5f_positive(int32_t v_n) {
    bool t_1;
    t_1 = (v_n > INT32_C(0));
    return (bool)(t_1);
}

int main(void) {
    int32_t t_1;
    t_1 = lm_math_add(INT32_C(40), INT32_C(2));
    int32_t v_total = t_1;
    int32_t t_2;
    t_2 = lm_math_sub(v_total, INT32_C(2));
    int32_t v_diff = t_2;
    bool t_3;
    t_3 = lm_math_both_u5f_positive(v_total, v_diff);
    bool v_ok = t_3;
    printf("%" PRId32 "\n", v_total);
    printf("%" PRId32 "\n", v_diff);
    printf("%s\n", (v_ok) ? "true" : "false");
    return (int)(INT32_C(0));
}

