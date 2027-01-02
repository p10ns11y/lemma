#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT
#include <unistd.h>
#endif

enum {
    lm_c_1009 = 1009,
    lm_c_24 = 24,
    lm_c_97 = 97,
    lm_c_89 = 89,
    lm_c_50 = 50,
    lm_c_1500000 = 1500000
};

typedef struct {
    int32_t f_x;
    int32_t f_y;
} lm_t_mix_u5f_points_Point;

static void lm_trap(const char *msg) {
    fprintf(stderr, "panic: %s\n", msg);
    fflush(stderr);
    #if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT && !defined(__wasi__)
    _exit(134);
    #else
    abort();
    #endif
}

static int32_t lm_mix_u5f_points_mix(int32_t v_i);
int main(void);

static int32_t lm_mix_u5f_points_mix(int32_t v_i) {
    int32_t t_1;
    t_1 = (v_i % lm_c_1009);
    int32_t t_2;
    t_2 = (v_i / lm_c_1009);
    int32_t t_3;
    t_3 = (t_2 % lm_c_1009);
    lm_t_mix_u5f_points_Point t_4;
    t_4 = (lm_t_mix_u5f_points_Point){ .f_x = t_1, .f_y = t_3 };
    lm_t_mix_u5f_points_Point v_p = t_4;
    int32_t t_5;
    {
        int32_t t_6;
        int32_t t_7;
        t_6 = INT32_C(0);
        t_7 = lm_c_24;
        int32_t v_k = t_6;
        t_5 = INT32_C(0);
        for (; v_k < t_7; ) {
            int32_t t_8;
            t_8 = ((v_p).f_x + v_k);
            int32_t t_9;
            t_9 = (t_8 % lm_c_97);
            int32_t t_10;
            t_10 = ((v_p).f_y + v_k);
            int32_t t_11;
            t_11 = (t_10 % lm_c_89);
            int32_t t_12;
            t_12 = (t_9 + t_11);
            if (__builtin_add_overflow(t_5, t_12, &t_5)) { lm_trap("integer overflow"); }
            v_k = (v_k + INT32_C(1));
        }
    }
    int32_t v_inner = t_5;
    int32_t t_13;
    t_13 = (v_inner % lm_c_50);
    return (int32_t)(t_13);
}

int main(void) {
    int32_t t_1;
    {
        int32_t t_2;
        int32_t t_3;
        t_2 = INT32_C(0);
        t_3 = lm_c_1500000;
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

