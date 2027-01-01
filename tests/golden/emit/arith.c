#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

static void lm_trap(const char *msg) {
    fprintf(stderr, "panic: %s\n", msg);
    abort();
}

int main(void);

int main(void) {
    int32_t t_1;
    if (__builtin_add_overflow(INT32_C(20), INT32_C(22), &t_1)) { lm_trap("integer overflow"); }
    int32_t v_total = t_1;
    int32_t t_2;
    if (__builtin_sub_overflow(v_total, INT32_C(2), &t_2)) { lm_trap("integer overflow"); }
    int32_t v_diff = t_2;
    int32_t t_3;
    if (__builtin_mul_overflow(v_diff, INT32_C(2), &t_3)) { lm_trap("integer overflow"); }
    int32_t v_scaled = t_3;
    int32_t t_4;
    if (__builtin_sub_overflow(INT32_C(0), v_scaled, &t_4)) { lm_trap("integer overflow"); }
    int32_t v_neg = t_4;
    printf("%" PRId32 "\n", v_total);
    printf("%" PRId32 "\n", v_diff);
    printf("%" PRId32 "\n", v_scaled);
    printf("%" PRId32 "\n", v_neg);
    return (int)(INT32_C(0));
}

