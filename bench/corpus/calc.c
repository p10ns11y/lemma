#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>

static int32_t add(int32_t a, int32_t b) {
    return a + b;
}

static int32_t sub(int32_t a, int32_t b) {
    return a - b;
}

static bool is_positive(int32_t n) {
    return n > 0;
}

static bool both_positive(int32_t a, int32_t b) {
    return is_positive(a) && is_positive(b);
}

int main(void) {
    int32_t total = add(40, 2);
    int32_t diff = sub(total, 2);
    bool ok = both_positive(total, diff);
    printf("%" PRId32 "\n", total);
    printf("%" PRId32 "\n", diff);
    printf("%s\n", ok ? "true" : "false");
    return 0;
}
