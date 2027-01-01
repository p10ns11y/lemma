#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

static void lm_trap(const char *msg) {
    fprintf(stderr, "panic: %s\n", msg);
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

int main(void);

int main(void) {
    printf("%s\n", "hello");
    return (int)(INT32_C(0));
}

