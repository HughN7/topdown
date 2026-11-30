const util = @import("util.zig");

pub fn walk(n: i32) i32 {
    if (n == 0) {
        return 0;
    }
    return 1 + walk(n - 1);
}

pub fn cartTotal(id: i32, retries: i32) i32 {
    return cartSum(id, retries);
}

fn cartSum(id: i32, retries: i32) i32 {
    return id + retries;
}

pub fn route(rows: []i32, action: i32, vip: bool, beta: bool) i32 {
    var score: i32 = 0;
    for (rows) |row| {
        if (action == 1) {
            if (row > 3) {
                if (vip) {
                    if (beta) {
                        score += 2;
                    }
                }
            } else if (beta or action == 3) {
                score += 1;
            }
        } else if (action == 2 and row > 0) {
            score -= 1;
        } else if (action == 4 or (beta and row == 0)) {
            score += 0;
        }
    }
    return score;
}

pub fn process(x: i32) i32 { const y = x + 1; const z = y * 2; return z + y; }

pub fn audit(x: i32) i32 { const y = x - 1; const z = y * 3; return z - y; }

pub fn buildReport(base: i32, rate: i32) i32 {
    const gross = base * rate;
    const fee = @divTrunc(gross, 10);
    const net = gross - fee;
    const rounded = @divTrunc(net, 100) * 100;
    const diff = net - rounded;
    const shown = rounded + diff;
    return shown;
}

pub fn outer(x: i32) i32 {
    const Inner = struct {
        fn twice(v: i32) i32 {
            return v * 2;
        }
    };
    return Inner.twice(x) + util.roundCents(x);
}

fn describeOrder(qty: i32) i32 {
    if (qty == 0) {
        return -1;
    } else {
        return qty;
    }
}

fn logOrder(qty: i32) void {
    if (qty > 0) {
        var doubled = qty * 2;
        doubled += 1;
        _ = doubled;
    }
}
