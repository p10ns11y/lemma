#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>

int main(void) {
    int32_t total = 20 + 22;
    int32_t diff = total - 2;
    int32_t scaled = diff * 2;
    int32_t neg = -scaled;
    printf("%" PRId32 "\n", total);
    printf("%" PRId32 "\n", diff);
    printf("%" PRId32 "\n", scaled);
    printf("%" PRId32 "\n", neg);
    return 0;
}
