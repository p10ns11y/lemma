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
    printf("%s\n", "hello");
    return (int)(INT32_C(0));
}

