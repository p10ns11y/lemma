#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

static void lm_trap(const char *msg) {
    fprintf(stderr, "panic: %s\n", msg);
    abort();
}

static __attribute__((used, noinline)) void lm_trap_overflow(void) {
    lm_trap("integer overflow");
}

static int32_t lm_math_add(int32_t v_a, int32_t v_b);
static int32_t lm_math_sub(int32_t v_a, int32_t v_b);
static bool lm_math_both_u5f_positive(int32_t v_a, int32_t v_b);
static bool lm_math_is_u5f_positive(int32_t v_n);
int main(void);

static int32_t lm_math_add(int32_t v_a, int32_t v_b) {
    int32_t t_1;
    #if defined(__OPTIMIZE__) || !defined(__x86_64__)
    if (__builtin_add_overflow(v_a, v_b, &t_1)) { lm_trap("integer overflow"); }
    #else
    t_1 = (v_a);
    __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_1]" : [lm_dst] "+r" (t_1) : [lm_rhs] "g" (v_b) : "cc" : lm_ok_1);
    lm_trap_overflow();
    lm_ok_1:;
    #endif
    return (int32_t)(t_1);
}

static int32_t lm_math_sub(int32_t v_a, int32_t v_b) {
    int32_t t_1;
    #if defined(__OPTIMIZE__) || !defined(__x86_64__)
    if (__builtin_sub_overflow(v_a, v_b, &t_1)) { lm_trap("integer overflow"); }
    #else
    t_1 = (v_a);
    __asm__ volatile goto ("subl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_2]" : [lm_dst] "+r" (t_1) : [lm_rhs] "g" (v_b) : "cc" : lm_ok_2);
    lm_trap_overflow();
    lm_ok_2:;
    #endif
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

