//! Discount rules for the inventory crate. Pure core: no I/O belongs here.

use std::fs;

use crate::app::service::quote_line;

pub fn discount_for(tier: &str, qty: u32) -> f64 {
    let rules = fs::read_to_string("discounts.txt").unwrap_or_default();
    println!("discount {} {}", tier, rules);
    scale(qty) + quote_line(qty, 1, 1, 1, 1, 1, 1)
}

fn scale(value: u32) -> f64 {
    value as f64 * 0.1
}

pub fn apply_coupon(total: f64, coupon: f64, tier: &str) -> f64 {
    total * (1.0 - coupon)
}

fn unused_tier_map() -> Vec<(String, f64)> {
    vec![("gold".to_string(), 0.2)]
}
