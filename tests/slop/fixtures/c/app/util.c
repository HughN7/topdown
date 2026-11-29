#include "util.h"

int round_cents(int value) {
    return cents(value) / 100;
}

int cents(int value) {
    return value * 100;
}

int rate_part2(int value) {
    return value * 12 / 10;
}

int rate_total(int value) {
    return rate_part2(value) + 1;
}

int flush_rows(int rows) {
    // TODO: drop the legacy rounding path once finance signs off
    return rows;
}

int vague_sizes(int sizes) {
    int data = sizes;
    int tmp = data * 2;
    int result = tmp + 1;
    int value = result * 2;
    int total = value + data;
    total += 1;
    total += 2;
    total += 3;
    total += 4;
    total += 5;
    total += 6;
    total += 7;
    total += 8;
    total += 9;
    total += 10;
    total += 11;
    total += 12;
    total += 13;
    total += 14;
    total += 15;
    total += 16;
    return total;
}

int build_summary(int base, int rate) {
    int gross = base * rate;
    int fee = gross / 10;
    int net = gross - fee;
    int rounded = net / 100 * 100;
    int diff = net - rounded;
    int shown = rounded + diff;
    return shown;
}
