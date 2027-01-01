#include <stdlib.h>

int main(void) {
    return getenv("LEMMA_CHECK_BIN") != 0;
}
