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

int main(void);

int main(void) {
    int32_t t_1;
    #if defined(__OPTIMIZE__) || !defined(__x86_64__)
    if (__builtin_add_overflow(INT32_C(20), INT32_C(22), &t_1)) { lm_trap("integer overflow"); }
    #else
    t_1 = (INT32_C(20));
    __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_1]" : [lm_dst] "+r" (t_1) : [lm_rhs] "g" (INT32_C(22)) : "cc" : lm_ok_1);
    lm_trap_overflow();
    lm_ok_1:;
    #endif
    int32_t v_total = t_1;
    int32_t t_2;
    #if defined(__OPTIMIZE__) || !defined(__x86_64__)
    if (__builtin_sub_overflow(v_total, INT32_C(2), &t_2)) { lm_trap("integer overflow"); }
    #else
    t_2 = (v_total);
    __asm__ volatile goto ("subl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_2]" : [lm_dst] "+r" (t_2) : [lm_rhs] "g" (INT32_C(2)) : "cc" : lm_ok_2);
    lm_trap_overflow();
    lm_ok_2:;
    #endif
    int32_t v_diff = t_2;
    int32_t t_3;
    #if defined(__OPTIMIZE__) || !defined(__x86_64__)
    if (__builtin_mul_overflow(v_diff, INT32_C(2), &t_3)) { lm_trap("integer overflow"); }
    #else
    t_3 = (v_diff);
    __asm__ volatile goto ("imull %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_3]" : [lm_dst] "+r" (t_3) : [lm_rhs] "g" (INT32_C(2)) : "cc" : lm_ok_3);
    lm_trap_overflow();
    lm_ok_3:;
    #endif
    int32_t v_scaled = t_3;
    int32_t t_4;
    #if defined(__OPTIMIZE__) || !defined(__x86_64__)
    if (__builtin_sub_overflow(INT32_C(0), v_scaled, &t_4)) { lm_trap("integer overflow"); }
    #else
    t_4 = (v_scaled);
    __asm__ volatile goto ("negl %[lm_dst]\n\t" "jno %l[lm_ok_4]" : [lm_dst] "+r" (t_4) : : "cc" : lm_ok_4);
    lm_trap_overflow();
    lm_ok_4:;
    #endif
    int32_t v_neg = t_4;
    printf("%" PRId32 "\n", v_total);
    printf("%" PRId32 "\n", v_diff);
    printf("%" PRId32 "\n", v_scaled);
    printf("%" PRId32 "\n", v_neg);
    return (int)(INT32_C(0));
}

