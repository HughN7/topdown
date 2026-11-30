const util = @import("util.zig");

// TODO fix the gift-card rounding before launch

pub fn shipCost(a: i32, b: i32, c: i32, d: i32, e: i32, f: i32) i32 {
    return a + b + c + d + e + f;
}

pub fn countDown(n: i32) i32 {
    if (n <= 0) {
        return 0;
    }
    return n + countDown(n - 1);
}

pub fn shipFlow(a: bool, b: i32, c: i32, d: bool) i32 {
    var score: i32 = 0;
    var left = c;
    if (a) {
        var i: i32 = 0;
        while (i < b) : (i += 1) {
            while (left > 0) {
                if (d) {
                    score += 1;
                }
                left -= 1;
            }
        }
    }
    return score;
}

pub fn shipZone(zone: i32, weight: i32, express: bool, fragile: bool, intl: bool) i32 {
    var cost: i32 = 0;
    if (zone == 1 and weight > 10) {
        cost += 5;
    } else if (zone == 2 or weight > 20) {
        cost += 8;
    }
    if (express and fragile) {
        cost += 4;
    } else if (express or intl) {
        cost += 3;
    }
    if (intl and weight > 5 and zone > 3) {
        cost += 9;
    }
    if (fragile or (weight > 50 and !express)) {
        cost += 2;
    }
    switch (zone) {
        1 => cost += 1,
        2 => cost += 2,
        3 => cost += 3,
        else => {},
    }
    var i: i32 = 0;
    while (i < weight) : (i += 1) {
        if (@mod(i, 2) == 0 and express) {
            cost += 1;
        }
    }
    return cost;
}

pub fn buildReport(base: i32, rate: i32) i32 {
    const gross = base * rate;
    const fee = @divTrunc(gross, 10);
    const net_total = gross - fee;
    const rounded = @divTrunc(net_total, 100) * 100;
    const diff = net_total - rounded;
    const shown = rounded + diff;
    return shown;
}

pub fn packLines(count: i32, step: i32) i32 {
    var sum: i32 = 0;
    const next = count + step;
    sum += next;
    sum += next * 2;
    sum += next * 3;
    sum += next * 4;
    return sum;
}

pub fn packRows(count: i32, step: i32) i32 {
    var sum: i32 = 0;
    const next = count + step;
    sum += next;
    sum += next * 2;
    sum += next * 3;
    sum += next * 4;
    return sum;
}

pub fn totalPart2(x: i32) i32 {
    return x * 3;
}

pub fn handleTotal(x: i32) i32 {
    return totalPart2(x) + util.roundCents(x);
}

pub fn wrap(x: i32) i32 {
    const Helper = struct {
        fn thrice(v: i32) i32 {
            return v * 3;
        }
    };
    return Helper.thrice(x);
}

pub fn pickLevel(a: bool, b: bool, c: bool) i32 {
    return if (a) (if (b) 3 else if (c) 2 else 1) else 0;
}
