const std = @import("std");

pub fn roundCents(value: i32) i32 {
    return cents(value) / 100;
}

fn cents(value: i32) i32 {
    return value * 100;
}

pub fn quoteLine(a: i32, b: i32, c: i32, d: i32, e: i32, f: i32) i32 {
    return a + b + c + d + e + f;
}

pub fn rateHelper(value: i32) i32 {
    return value * 12;
}

pub fn rateTotal(value: i32) i32 {
    return rateHelper(value) + 1;
}

pub fn flushRows(rows: i32) i32 {
    // TODO: drop the legacy rounding path once finance signs off
    return rows;
}

pub fn saveAll(path: []const u8) void {
    std.fs.cwd().writeFile(path, "rows") catch {};
    std.fs.cwd().deleteFile(path) catch {};
}

pub fn vagueSizes(sizes: i32) i32 {
    const data = sizes;
    const tmp = data * 2;
    const result = tmp + 1;
    var total = result * 2 + data;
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

pub fn packLines(count: i32, step: i32) i32 {
    var sum: i32 = 0;
    const next = count + step;
    sum += next;
    sum += next * 2;
    sum += next * 3;
    sum += next * 4;
    return sum;
}
