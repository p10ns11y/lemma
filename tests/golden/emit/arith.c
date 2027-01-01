#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#if defined(LM_TRAP_EXIT) && LM_TRAP_EXIT
#include <unistd.h>
#endif

int main(void);

int main(void) {
    int32_t t_1;
    t_1 = (INT32_C(20) + INT32_C(22));
    int32_t v_total = t_1;
    int32_t t_2;
    t_2 = (v_total - INT32_C(2));
    int32_t v_diff = t_2;
    int32_t t_3;
    t_3 = (v_diff * INT32_C(2));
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

