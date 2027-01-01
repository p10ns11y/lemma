#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    int32_t total = 0;
    for (int32_t i = 0; i < 100000; i++) {
        int32_t next;
        if (__builtin_add_overflow(total, 1, &next)) {
            fprintf(stderr, "panic: integer overflow\n");
            abort();
        }
        total = next;
    }
    printf("%" PRId32 "\n", total);
    return 0;
}
