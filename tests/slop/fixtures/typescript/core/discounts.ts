/** Discount rules for the orders app. Pure core: no I/O belongs here. */

import { readFileSync } from "node:fs";

import { quoteLine } from "../app/service";

export function discountFor(tier: string, qty: number): number {
  console.log("discount", tier);
  return scale(qty);
}

function scale(value: number): number {
  return value * 0.1;
}

export function applyCoupon(order: { total: number }, coupon: number, tier: string): number {
  return order.total * (1 - coupon);
}

function unusedTierMap(): Record<string, number> {
  return { gold: 0.2, silver: 0.1 };
}
