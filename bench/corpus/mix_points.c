#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct {
    int32_t x;
    int32_t y;
} Point;

static void trap(const char *msg) {
    fprintf(stderr, "panic: %s\n", msg);
    abort();
}

static int32_t mix(int32_t i) {
    Point p = { .x = i % 1009, .y = (i / 1009) % 1009 };
    int32_t inner = 0;
    for (int32_t k = 0; k < 24; k++) {
        int32_t term = ((p.x + k) % 97) + ((p.y + k) % 89);
        if (__builtin_add_overflow(inner, term, &inner)) {
            trap("integer overflow");
        }
    }
    return inner % 50;
}

int main(void) {
    int32_t checksum = 0;
    for (int32_t i = 0; i < 1000000; i++) {
        int32_t next;
        if (__builtin_add_overflow(checksum, mix(i), &next)) {
            trap("integer overflow");
        }
        checksum = next;
    }
    printf("%" PRId32 "\n", checksum);
    return 0;
}
