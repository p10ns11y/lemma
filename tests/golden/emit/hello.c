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
    printf("%s\n", "hello");
    return (int)(INT32_C(0));
}

