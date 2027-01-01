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

int main(void);

int main(void) {
    int32_t t_1;
    {
        int32_t t_2;
        int32_t t_3;
        t_2 = INT32_C(0);
        t_3 = INT32_C(100000);
        int32_t v_i = t_2;
        t_1 = INT32_C(0);
        for (; v_i < t_3; ) {
            if (__builtin_add_overflow(t_1, INT32_C(1), &t_1)) { lm_trap("integer overflow"); }
            v_i = (v_i + INT32_C(1));
        }
    }
    int32_t v_total = t_1;
    printf("%" PRId32 "\n", v_total);
    return (int)(INT32_C(0));
}

