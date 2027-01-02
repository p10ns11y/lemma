#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT
#include <unistd.h>
#endif

enum {
    lm_c_20 = 20,
    lm_c_22 = 22,
    lm_c_2 = 2
};

int main(void);

int main(void) {
    int32_t t_1;
    t_1 = (lm_c_20 + lm_c_22);
    int32_t v_total = t_1;
    int32_t t_2;
    t_2 = (v_total - lm_c_2);
    int32_t v_diff = t_2;
    int32_t t_3;
    t_3 = (v_diff * lm_c_2);
    int32_t v_scaled = t_3;
    int32_t t_4;
    t_4 = (-v_scaled);
    int32_t v_neg = t_4;
    printf("%" PRId32 "\n", v_total);
    printf("%" PRId32 "\n", v_diff);
    printf("%" PRId32 "\n", v_scaled);
    printf("%" PRId32 "\n", v_neg);
    return (int)(INT32_C(0));
}

