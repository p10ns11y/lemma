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
    {
        int32_t t_2;
        int32_t t_3;
        t_2 = INT32_C(0);
        t_3 = INT32_C(100000);
        int32_t v_i = t_2;
        t_1 = INT32_C(0);
        for (; v_i < t_3; ) {
            if (__builtin_add_overflow(t_1, INT32_C(1), &t_1)) { lm_trap("integer overflow"); }
            if (__builtin_add_overflow(v_i, INT32_C(1), &v_i)) { lm_trap("integer overflow"); }
        }
    }
    int32_t v_total = t_1;
    printf("%" PRId32 "\n", v_total);
    return (int)(INT32_C(0));
}

