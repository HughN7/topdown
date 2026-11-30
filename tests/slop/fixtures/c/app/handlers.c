#include "util.h"

// TODO fix the gift-card rounding before launch

int handle_total(int x) {
    int y = x + 7;
    int i = y * 3;
    int j = i + y;
    return j;
}

int handle_ship(int id) {
    // now handles the express flow
    int n = id * 2;
    return n + ship_helper(id);
}

int ship_helper(int id) {
    return id * 3;
}

int safe_total(int total) {
    return total > 0 ? total : 0;
}

int fixed_total(int total) {
    return total;
}

int final_total(int total) {
    return total + 1;
}

int handle_flow(int a, int b, int c, int d) {
    int score = 0;
    if (a) {
        for (int i = 0; i < b; i++) {
            while (c > 0) {
                if (d) {
                    score++;
                }
                c--;
            }
        }
    }
    return score;
}

int handle_pack(int a, int b) { int s = a; if (b) { s += b; } else { s -= b; } return s; }

int build_report(int base, int rate) {
    int gross = base * rate;
    int fee = gross / 10;
    int net = gross - fee;
    int rounded = net / 100 * 100;
    int diff = net - rounded;
    int shown = rounded + diff;
    return shown;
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

int pack_lines(int count, int step) {
    int sum = 0;
    int next = count + step;
    sum += next;
    sum += next * 2;
    sum += next * 3;
    sum += next * 4;
    return sum;
}

int pack_rows(int count, int step) {
    int sum = 0;
    int next = count + step;
    sum += next;
    sum += next * 2;
    sum += next * 3;
    sum += next * 4;
    return sum;
}

int ship_cost(int a, int b, int c, int d, int e, int f) {
    return a + b + c + d + e + f;
}

int count_down(int n) {
    if (n <= 0) {
        return 0;
    }
    return n + count_down(n - 1);
}

int tier_bonus(int *lines, int count, int vip) {
    for (int i = 0; i < count; i++) {
        if (vip) {
            if (lines[i] > 3) {
                return 2;
            }
        }
    }
    return 0;
}

int tier_extra(int *lines, int count, int vip) {
    for (int i = 0; i < count; i++) {
        if (vip) {
            if (lines[i] > 3) {
                return 3;
            }
        }
    }
    return 0;
}

int ship_zone(int zone, int weight, int express, int fragile, int intl) {
    int cost = 0;
    if (zone == 1 && weight > 10) {
        cost += 5;
    } else if (zone == 2 || weight > 20) {
        cost += 8;
    }
    if (express && fragile) {
        cost += 4;
    } else if (express || intl) {
        cost += 3;
    }
    if (intl && weight > 5 && zone > 3) {
        cost += 9;
    }
    if (fragile || (weight > 50 && !express)) {
        cost += 2;
    }
    switch (zone) {
    case 1:
        cost++;
        break;
    case 2:
        cost += 2;
        break;
    case 3:
        cost += 3;
        break;
    default:
        break;
    }
    for (int i = 0; i < weight; i++) {
        if (i % 2 == 0 && express) {
            cost++;
        }
    }
    return cost;
}
