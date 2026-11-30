//! Shared helpers for the inventory crate (shell side).

use std::any::Any;
use std::collections::HashMap;
use std::fs;

pub fn round_cents(value: f64) -> f64 {
    cents(value) / 100.0
}

fn cents(value: f64) -> f64 {
    (value * 100.0).trunc()
}

pub fn load_blob(payload: Box<dyn Any>) -> Box<dyn Any> {
    payload
}

pub fn runtime_mode() -> &'static str {
    if cfg!(test) {
        return "test";
    }
    "live"
}

pub fn rate_helper(value: f64) -> f64 {
    value * 1.2
}

pub fn flush_rows(rows: Vec<String>) -> Vec<String> {
    // TODO: drop the legacy rounding path once finance signs off
    rows
}

pub fn save_all(rows: &[String]) {
    let _ = fs::write("rows.txt", rows.join("\n"));
    let _ = fs::write("rows.bak", rows.join("\n"));
}

pub fn read_all() -> String {
    fs::read_to_string("rows.txt").unwrap()
}

pub fn read_bak() -> String {
    fs::read_to_string("rows.bak").unwrap()
}

pub fn first_row(rows: &[String]) -> HashMap<String, usize> {
    let mut out = HashMap::new();
    out.insert(rows[0].clone(), 0);
    out
}

pub fn vague_sizes(sizes: &[u32]) -> u32 {
    let data = sizes.len() as u32;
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
