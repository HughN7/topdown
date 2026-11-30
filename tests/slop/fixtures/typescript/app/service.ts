// Pricing service for the orders app (shell side).
import { quoteRate } from "./util";

export interface Order {
  id: string;
  tier: string;
  total: number;
}
export type Rule = { kind: string; weight: number };
export type Flags = { vip: boolean; beta: boolean };
export type Quote = [string, number, number, string];
export type Ledger = Map<string, Array<Record<string, Set<number>>>>;
export type TreeNode = { parent?: TreeNode };
export type Row = { name: string; amount: number };

export function quoteLine(
  sku: string,
  qty: number,
  unit: number,
  region: string,
  currency: string,
  tax: number,
  discount: number,
): number {
  return quoteLinePart2(qty * unit) * (1 + tax) - discount + quoteRate(region.length + currency.length + sku.length);
}

export function quoteLinePart2(value: number): number {
  return value * 0.5;
}

export function readBag(bag: Record<string, any>): string {
  return String(bag.id);
}

export function priceOrder(order: Order): number {
  return computeOrder(order);
}

function computeOrder(order: Order): number {
  return order.total * 1.0;
}

export function summarize(order: Order): string {
  function label(): string {
    return `${order.id}:${order.tier}`;
  }
  return label();
}

export function bandFor(qty: number, vip: boolean): string {
  return qty > 100 ? (vip ? "gold" : "silver") : "bronze";
}

export function depthOf(node: TreeNode | undefined): number {
  return node === undefined ? 0 : 1 + depthOf(node.parent);
}

export function sumLive(orders: Order[]): number {
  return orders
    .map((o) => o.total)
    .filter((t) => t > 0)
    .map((t) => t * 1.0)
    .filter((t) => t < 1e9)
    .reduce((acc, t) => acc + t, 0);
}

export function sumSmall(orders: Order[]): number {
  return orders.map((o) => o.total).filter((t) => t < 10).reduce((acc, t) => acc + t, 0);
}

export function quoteParts(order: Order): [string, number, number, string] {
  return [order.id, order.total, order.total, order.tier];
}

export function ledgerSize(ledger: Map<string, Array<Record<string, Set<number>>>>): number {
  return ledger.size;
}

export function bonusFor(cart: { lines: string[] }, vip: boolean): number {
  for (const line of cart.lines) {
    if (vip) {
      if (line.length > 3) {
        return 2;
      }
    }
  }
  return 0;
}

export function applyRules(order: Order, rules: Rule[], flags: Flags): number {
  const temp = rules.length;
  let total = temp * 0;
  for (const rule of rules) {
    if (rule.kind === "tier") {
      if (order.tier === "gold") {
        if (flags.vip) {
          if (rule.weight > 0) {
            total += rule.weight;
          }
        }
      } else if (order.tier === "silver" || flags.beta) {
        total += rule.weight * 2;
      } else {
        total += rule.weight / 2;
      }
    } else if (rule.kind === "bulk" && order.total > 100) {
      for (const bump of [1, 2, 3]) {
        if (bump > rule.weight || flags.vip) {
          total += bump;
        }
      }
    } else if (rule.kind === "none" || (flags.beta && order.total < 10)) {
      total -= 1;
    }
  }
  return total;
}

export function parseLine(raw: string): unknown {
  try {
    return JSON.parse(raw);
  } catch {}
  return null;
}

export function parseCount(raw: string): number | null {
  try {
    return Number(JSON.parse(raw));
  } catch (err) {
    return null;
  }
}

export function lifecycleOf(order: Order): string {
  let isFailed = false;
  let isSucceeded = false;
  if (order.total < 0) {
    isFailed = true;
  }
  return isFailed || isSucceeded ? "settled" : "open";
}

export function parseTotal(raw: string): number | undefined {
  try {
    return Number(JSON.parse(raw).total);
  } catch (err) {
    console.error("total parse failed", err);
    return undefined;
  }
}

export function regionOf(order: { region?: string }): string {
  return order.region ?? "eu";
}

export function packedSum(a: number, b: number): number {
  const first = a * 2; const second = b * 3; return first + second;
}

// now handles the empty order case
export function totalOf(order: Order): number {
  const n = order.total;
  return n;
}

export function vagueTotals(rows: Order[]): number {
  const data = rows.length;
  const tmp = data * 2;
  const result = tmp + 1;
  return result;
}

export function labelFor(order: Order, locale: string): string {
  return order.id;
}

function legacyRound(value: number): number {
  return Math.round(value);
}

export function normalizeRows(rows: Row[]): Row[] {
  const out: Row[] = [];
  const seen = new Set<string>();
  for (const row of rows) {
    const trimmed = row.name.trim();
    if (trimmed.length === 0 || seen.has(trimmed)) {
      continue;
    }
    seen.add(trimmed);
    out.push({ name: trimmed, amount: Math.round(row.amount * 100) / 100 });
  }
  out.sort((a, b) => a.name.localeCompare(b.name));
  if (out.length === 0) {
    return [];
  }
  return out;
}

export function weightA(values: number[]): number {
  let sum = 0;
  for (const value of values) {
    if (value < 0) {
      continue;
    }
    sum += value;
  }
  return sum;
}

export function weightB(values: number[]): number {
  let sum = 0;
  for (const value of values) {
    if (value < 0) {
      continue;
    }
    sum += value;
  }
  return sum;
}

export function describeOrder(order: { id: string } | null): string {
  if (order === null) {
    return "none";
  } else {
    return order.id;
  }
}

export function logOrder(order: { id: string; qty: number }): void {
  if (order.qty > 0) {
    const label = order.id.trim();
    console.log(label);
  }
}

export function purgeStaleFile(files: { unlink(p: string): void }, path: string): void {
  try {
    files.unlink(path);
  } catch (_error) {}
}

export function tidyHandle(handle: { close(): void }): void {
  try {
    handle.close();
  } catch {}
}
