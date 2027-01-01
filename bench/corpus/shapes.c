#include <stdbool.h>
#include <stdint.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>

typedef enum {
    QUADRANT_ORIGIN,
    QUADRANT_FIRST,
    QUADRANT_OTHER
} Quadrant;

typedef struct {
    int32_t x;
    int32_t y;
} Point;

static int32_t abs_i32(int32_t n) {
    if (n < 0) {
        return -n;
    }
    return n;
}

static int32_t manhattan(Point p) {
    return abs_i32(p.x) + abs_i32(p.y);
}

static Quadrant classify(Point p) {
    if (p.x == 0 && p.y == 0) {
        return QUADRANT_ORIGIN;
    }
    if (p.x > 0 && p.y > 0) {
        return QUADRANT_FIRST;
    }
    return QUADRANT_OTHER;
}

static int32_t sum_manhattan(const Point *pts, int32_t len) {
    int32_t total = 0;
    for (int32_t i = 0; i < len; i++) {
        int32_t next;
        if (__builtin_add_overflow(total, manhattan(pts[i]), &next)) {
            fprintf(stderr, "panic: integer overflow\n");
            abort();
        }
        total = next;
    }
    return total;
}

int main(void) {
    Point p1 = { .x = 3, .y = 4 };
    Point p2 = { .x = -2, .y = 5 };
    Point origin = { .x = 0, .y = 0 };
    Point pts[] = { p1, p2, origin };
    int32_t total = sum_manhattan(pts, 3);
    bool is_first = classify(p1) == QUADRANT_FIRST;
    bool is_origin = classify(origin) == QUADRANT_ORIGIN;
    printf("%" PRId32 "\n", total);
    printf("%s\n", is_first ? "true" : "false");
    printf("%s\n", is_origin ? "true" : "false");
    return 0;
}
