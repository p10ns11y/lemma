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

typedef struct {
    int32_t f_x;
    int32_t f_y;
} lm_t_mix_u5f_points_Point;

static int32_t lm_mix_u5f_points_mix(int32_t v_i);
int main(void);

static int32_t lm_mix_u5f_points_mix(int32_t v_i) {
    int32_t t_1;
    t_1 = (v_i % INT32_C(1009));
    int32_t t_2;
    t_2 = (v_i / INT32_C(1009));
    int32_t t_3;
    t_3 = (t_2 % INT32_C(1009));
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
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow((v_p).f_x, v_k, &t_8)) { lm_trap("integer overflow"); }
            #else
            t_8 = ((v_p).f_x);
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_2]" : [lm_dst] "+r" (t_8) : [lm_rhs] "g" (v_k) : "cc" : lm_ok_2);
            lm_trap_overflow();
            lm_ok_2:;
            #endif
            int32_t t_9;
            t_9 = (t_8 % INT32_C(97));
            int32_t t_10;
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow((v_p).f_y, v_k, &t_10)) { lm_trap("integer overflow"); }
            #else
            t_10 = ((v_p).f_y);
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_3]" : [lm_dst] "+r" (t_10) : [lm_rhs] "g" (v_k) : "cc" : lm_ok_3);
            lm_trap_overflow();
            lm_ok_3:;
            #endif
            int32_t t_11;
            t_11 = (t_10 % INT32_C(89));
            int32_t t_12;
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow(t_9, t_11, &t_12)) { lm_trap("integer overflow"); }
            #else
            t_12 = (t_9);
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_4]" : [lm_dst] "+r" (t_12) : [lm_rhs] "g" (t_11) : "cc" : lm_ok_4);
            lm_trap_overflow();
            lm_ok_4:;
            #endif
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow(t_5, t_12, &t_5)) { lm_trap("integer overflow"); }
            #else
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_5]" : [lm_dst] "+r" (t_5) : [lm_rhs] "g" (t_12) : "cc" : lm_ok_5);
            lm_trap_overflow();
            lm_ok_5:;
            #endif
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow(v_k, INT32_C(1), &v_k)) { lm_trap("integer overflow"); }
            #else
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_1]" : [lm_dst] "+r" (v_k) : [lm_rhs] "g" (INT32_C(1)) : "cc" : lm_ok_1);
            lm_trap_overflow();
            lm_ok_1:;
            #endif
        }
    }
    int32_t v_inner = t_5;
    int32_t t_13;
    t_13 = (v_inner % INT32_C(50));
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
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow(t_1, t_4, &t_1)) { lm_trap("integer overflow"); }
            #else
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_7]" : [lm_dst] "+r" (t_1) : [lm_rhs] "g" (t_4) : "cc" : lm_ok_7);
            lm_trap_overflow();
            lm_ok_7:;
            #endif
            #if defined(__OPTIMIZE__) || !defined(__x86_64__)
            if (__builtin_add_overflow(v_i, INT32_C(1), &v_i)) { lm_trap("integer overflow"); }
            #else
            __asm__ volatile goto ("addl %[lm_rhs], %[lm_dst]\n\t" "jno %l[lm_ok_6]" : [lm_dst] "+r" (v_i) : [lm_rhs] "g" (INT32_C(1)) : "cc" : lm_ok_6);
            lm_trap_overflow();
            lm_ok_6:;
            #endif
        }
    }
    int32_t v_checksum = t_1;
    printf("%" PRId32 "\n", v_checksum);
    return (int)(INT32_C(0));
}

