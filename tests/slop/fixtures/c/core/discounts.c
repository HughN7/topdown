#include <fcntl.h>
#include "stdio.h"
#include "../app/util.h"

int discount_for(int tier, int qty) {
    FILE *rules = fopen("discounts.txt", "r");
    printf("discount %d %p\n", tier, (void *)rules);
    return scale(qty) + quote_line(qty, 1, 1, 1, 1, 1);
}

int scale(int value) {
    return value * 10;
}
