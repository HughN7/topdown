//! Order service for the inventory crate (shell side).

use std::any::Any;
use std::collections::HashMap;
use std::fs;

pub fn quote_line(a: u32, b: u32, c: u32, d: u32, e: u32, f: u32, g: u32) -> f64 {
    (a + b + c + d + e + f + g) as f64
}

pub fn read_bag(bag: HashMap<String, Box<dyn Any>>) -> usize {
    bag.len()
}

pub fn walk(n: u32) -> u32 {
    if n == 0 {
        0
    } else {
        1 + walk(n - 1)
    }
}

pub fn open_cart(id: &str) -> String {
    fn label(id: &str) -> String {
        format!("cart:{}", id)
    }
    label(id)
}

pub fn cart_total(id: &str, retries: usize) -> usize {
    cart_sum(id, retries)
}

fn cart_sum(id: &str, retries: usize) -> usize {
    id.len() + retries
}

pub fn digest(rows: &[u32]) -> Vec<u32> {
    rows.iter().map(|r| r + 1).filter(|r| r % 2 == 0).map(|r| r * 3).filter(|r| *r > 4).map(|r| r - 1).collect()
}

pub fn route(rows: &[u32], action: &str, vip: bool, beta: bool) -> u32 {
    let mut score = 0;
    for row in rows {
        if action == "add" {
            if *row > 3 {
                if vip {
                    if beta {
                        score += 2;
                    }
                }
            } else if beta || action == "sync" {
                score += 1;
            }
        } else if action == "drop" && *row > 0 {
            score -= 1;
        } else if action == "noop" || (beta && *row == 0) {
            score += 0;
        }
    }
    score
}

pub fn load_count(path: &str) -> usize {
    match fs::read_to_string(path) {
        Ok(text) => text.len(),
        Err(_) => Default::default(),
    }
}

pub fn save_cart(path: &str) {
    if let Err(_) = fs::write(path, "cart") {}
}

pub struct Cart {
    pub id: String,
    pub extra: HashMap<String, Box<dyn Any>>,
}

type Bag = HashMap<String, Box<dyn Any>>;

pub fn count_bag(bag: Bag) -> usize {
    bag.len()
}

pub fn pyramid(rows: &[Vec<i32>]) -> i32 {
    let mut total = 0;
    rows.iter().for_each(|row| {
        row.iter().for_each(|cell| {
            if *cell > 0 {
                if *cell > 1 {
                    total += *cell;
                }
            }
        })
    });
    total
}

pub fn checkout_state(lines: usize) -> &'static str {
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

pub fn unit_price(lines: usize) -> usize {
    let n = lines;
    n * 2
}

pub fn vague_cart(lines: usize) -> usize {
    let data = lines;
    let tmp = data * 2;
    let result = tmp + 1;
    result
}

pub fn packed_cart(lines: usize) -> usize {
    let a = lines; let b = a * 2; a + b
}

fn legacy_path(id: &str) -> &str {
    id
}

// TODO: the retry budget is hard-coded until we add a config
pub fn retry_budget() -> usize {
    3
}

pub fn dedupe(rows: &[String]) -> Vec<String> {
    let mut out: Vec<String> = Vec::new();
    for row in rows {
        let trimmed = row.trim().to_string();
        if trimmed.is_empty() || out.contains(&trimmed) {
            continue;
        }
        out.push(trimmed);
    }
    out.sort();
    out.dedup();
    if out.is_empty() {
        return Vec::new();
    }
    out
}

pub fn weight_a(qty: u32) -> u32 {
    let base = qty * 3;
    base + 7
}

pub fn weight_b(qty: u32) -> u32 {
    let base = qty * 3;
    base + 7
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn walks() {
        if cfg!(test) {
            assert_eq!(walk(2), 2);
        }
    }
}

pub fn describe_order(order: Option<&str>) -> String {
    if order.is_none() {
        return String::from("none");
    } else {
        return order.unwrap_or("").to_string();
    }
}

pub fn log_order(id: &str, qty: u32) -> usize {
    if qty > 0 {
        let label = id.trim();
        return label.len();
    }
    0
}

pub fn wrap_order(id: &str, qty: u32) {
    if qty > 0 {
        let label = id.trim();
        let size = label.len() + 1;
        drop(size);
    }
}
