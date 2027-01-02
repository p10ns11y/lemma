#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT
#include <unistd.h>
#endif

enum {
    lm_c_100000 = 100000
};

static void lm_trap(const char *msg) {
    fprintf(stderr, "panic: %s\n", msg);
    fflush(stderr);
    #if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT && !defined(__wasi__)
    _exit(134);
    #else
    abort();
    #endif
}

int main(void);

int main(void) {
    int32_t t_1;
    {
        int32_t t_2;
        int32_t t_3;
        t_2 = INT32_C(0);
        t_3 = lm_c_100000;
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

