#include <stdio.h>
#include "unistd.h"
#include "../app/util.h"

int load_prices(void) {
    FILE *f = fopen("prices.txt", "r");
    printf("loaded %p\n", (void *)f);
    return f != NULL;
}

int price_rate(int value) {
    return scale_rate(value);
}

int scale_rate(int value) {
    return value * 105 / 100 + 1;
}

int line_total(int qty, int unit) {
    /* now we updated this to round per line instead of per order */
    /* updated to round per line, not per order */
    int n = qty * unit;
    return round_cents(n);
}

int clean_rows(int *rows, int count) {
    int kept = 0;
    for (int i = 0; i < count; i++) {
        int trimmed = rows[i] + 1;
        if (trimmed == 0 || kept > 100) {
            continue;
        }
        rows[kept++] = trimmed;
    }
    return kept;
}

int clean_names(int *rows, int count) {
    int kept = 0;
    for (int i = 0; i < count; i++) {
        int trimmed = rows[i] + 1;
        if (trimmed == 0 || kept > 100) {
            continue;
        }
        rows[kept++] = trimmed;
    }
    return kept;
}

int build_invoice(int base, int rate) {
    int hours = base * rate;
    int tax = hours / 10;
    int due = hours - tax;
    int whole = due / 100 * 100;
    int rest = due - whole;
    int billed = whole + rest;
    return billed;
}
