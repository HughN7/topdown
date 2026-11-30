//! Cart handlers for the inventory crate (shell side).

use std::collections::HashMap;
use std::fs;

// now we updated this to load the blob first, so the old path is gone
pub fn open_cart(cart_id: &str) -> String {
    fn label(cart_id: &str) -> String {
        format!("cart:{}", cart_id)
    }
    label(cart_id)
}

pub fn handle_cart(cart_id: &str, user_id: &str, region: &str, currency: &str, coupon: u32, retries: u32, dry_run: bool) -> u32 {
    cart_id.len() as u32 + retries
}

pub fn sum_rows(rows: &[u32]) -> u32 {
    rows.iter().map(|r| r + 1).filter(|r| r % 2 == 0).map(|r| r * 3).filter(|r| *r > 4).map(|r| r - 1).sum()
}

pub fn shape(qty: u32) -> (u32, u32, u32, u32, u32) {
    (qty, qty, qty, qty, qty)
}

pub fn index_rows(rows: &HashMap<String, Vec<HashMap<String, Vec<Option<u32>>>>>) -> usize {
    rows.len()
}

pub fn walk_cart(index: usize, len: usize) -> usize {
    if index >= len { 0 } else { 1 + walk_cart(index + 1, len) }
}

pub fn tier_bonus(lines: &[u32], vip: bool) -> u32 {
    for line in lines {
        if vip {
            if *line > 3 {
                return 2;
            }
        }
    }
    0
}

pub fn tier_extra(lines: &[u32], vip: bool) -> u32 {
    for line in lines {
        if vip {
            if *line > 3 {
                return 3;
            }
        }
    }
    0
}

pub fn deep_sync(lines: &[u32], vip: bool, beta: bool) -> u32 {
    let mut score = 0;
    for line in lines {
        if vip {
            if *line > 3 {
                if beta {
                    if *line > 9 {
                        score += 1;
                    }
                }
            }
        }
    }
    score
}

pub fn deep_drop(lines: &[u32], vip: bool, beta: bool) -> u32 {
    let mut score = 0;
    for line in lines {
        if vip {
            if *line > 3 {
                if beta {
                    if *line > 9 {
                        score -= 1;
                    }
                }
            }
        }
    }
    score
}

pub fn busy(lines: &[u32], action: &str, vip: bool, beta: bool) -> u32 {
    let mut score = 0;
    for line in lines {
        if action == "add" && *line > 0 {
            score += 1;
        } else if action == "drop" || (vip && *line > 1) {
            score -= 1;
        } else if action == "noop" && (beta || *line == 0) {
            score += 0;
        } else if action == "sync" && vip && beta {
            score += 2;
        } else if action == "skip" || *line == 7 {
            score += 3;
        } else if *line > 100 && (vip || beta) {
            score += 4;
        } else if action == "edit" && *line > 50 {
            score += 5;
        }
    }
    score
}

pub fn vague_totals(lines: &[u32]) -> u32 {
    let data = lines.len() as u32;
    let tmp = data * 2;
    let result = tmp + 1;
    let value = result * 2;
    let info = value + data;
    let item = info + 1;
    let obj = item + 1;
    let thing = obj + 1;
    let stuff = thing + 1;
    let output = stuff + 1;
    let res = output + 1;
    let ret = res + 1;
    let temp = ret + 1;
    let final_total = temp + 1;
    final_total
}

pub fn packed_cart(lines: usize) -> usize {
    let a = lines; let b = a * 2; a + b
}

pub fn checkout_flags(lines: usize) -> &'static str {
    let mut is_loading = false;
    let mut is_submitting = false;
    let is_done = false;
    if lines > 0 {
        is_loading = true;
    }
    if is_loading {
        is_submitting = true;
    }
    if is_submitting && is_done { "done" } else { "open" }
}

// updated to fall back to the eu region
pub fn region_for(region: Option<&str>) -> String {
    region.unwrap_or("eu").to_string()
}

pub fn count_lines(path: &str) -> usize {
    fs::read_to_string(path).unwrap_or_default().len()
}

pub fn mode_for(flag: bool) -> &'static str {
    if cfg!(test) && flag {
        return "test";
    }
    "live"
}

pub fn price_part2(value: u32) -> u32 {
    value + 1
}

pub fn price_total(value: u32) -> u32 {
    price_part2(value) * 2
}

pub fn scan_helper(value: u32) -> u32 {
    value * 3
}

pub fn scan_total(value: u32) -> u32 {
    scan_helper(value) + 1
}

fn legacy_path(id: &str) -> &str {
    id
}

// TODO: wire the retry budget to config
pub fn retry_budget() -> u32 {
    3
}
