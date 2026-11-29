const std = @import("std");
const net = @import("std").net;
const util = @import("../app/util.zig");

pub fn discountFor(tier: i32, qty: i32) i32 {
    std.debug.print("discount {}\n", .{tier});
    const dir = std.fs.cwd();
    _ = dir;
    return scale(qty) + util.quoteLine(qty, 1, 1, 1, 1, 1);
}

fn scale(value: i32) i32 {
    return value * 10;
}
