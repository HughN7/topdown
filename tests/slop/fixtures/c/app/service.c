#include "util.h"

int quote_line(int a, int b, int c, int d, int e, int f) {
    return a + b + c + d + e + f;
}

int walk(int n) {
    if (n == 0) {
        return 0;
    }
    return 1 + walk(n - 1);
}

int cart_total(int id, int retries) {
    return cart_sum(id, retries);
}

int cart_sum(int id, int retries) {
    return id + retries;
}

int route(int *rows, int count, int action, int vip, int beta) {
    int score = 0;
    for (int i = 0; i < count; i++) {
        if (action == 1) {
            if (rows[i] > 3) {
                if (vip) {
                    if (beta) {
                        score += 2;
                    }
                }
            } else if (beta || action == 3) {
                score++;
            }
        } else if (action == 2 && rows[i] > 0) {
            score--;
        } else if (action == 4 || (beta && rows[i] == 0)) {
            score += 0;
        }
    }
    return score;
}

int grade(int a, int b) { return a > 0 ? (b > 0 ? 2 : 1) : (b > 0 ? 1 : 0); }

int pick_level(int a, int b, int c) {
    return a ? (b ? 3 : (c ? 2 : 1)) : 0;
}

int tally_lines(int count, int step) {
    int sum = 0;
    int next = count + step;
    sum += next;
    sum += next * 2;
    sum += next * 3;
    sum += next * 4;
    return sum;
}

int process_order(int x) { int y = x + 1; int z = y * 2; return z + y; }

int audit_order(int x) { int y = x - 1; int z = y * 3; return z - y; }

int describe_order(int qty) {
    if (qty == 0) {
        return -1;
    } else {
        return qty;
    }
}

void log_order(int qty) {
    if (qty > 0) {
        int doubled = qty * 2;
        doubled += 1;
    }
}
