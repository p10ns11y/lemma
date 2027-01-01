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
    {
        int32_t t_2;
        int32_t t_3;
        t_2 = INT32_C(0);
        t_3 = INT32_C(100000);
        int32_t v_i = t_2;
        t_1 = INT32_C(0);
        for (; v_i < t_3; ) {
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow(t_1, INT32_C(1), &t_1)) { lm_trap("integer overflow"); }
            #else
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_2]" : [lm_dst] "+r" (t_1) : [lm_rhs] "g" (INT32_C(1)) : "cc" : lm_ok_2);
            lm_trap_overflow();
            lm_ok_2:;
            #endif
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow(v_i, INT32_C(1), &v_i)) { lm_trap("integer overflow"); }
            #else
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_1]" : [lm_dst] "+r" (v_i) : [lm_rhs] "g" (INT32_C(1)) : "cc" : lm_ok_1);
            lm_trap_overflow();
            lm_ok_1:;
            #endif
        }
    }
    int32_t v_total = t_1;
    printf("%" PRId32 "\n", v_total);
    return (int)(INT32_C(0));
}

