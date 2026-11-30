/** Pricing rules for the orders app. Pure core: no I/O belongs here. */

import axios from "axios";

import { roundCents } from "../app/util";

export type Split = [number, number, number, number];
export type Ledger = Map<string, Array<Record<string, Set<number>>>>;
export type Row = { name: string; amount: number };

export function castOrder(raw: unknown): { total: number } {
  return raw as unknown as { total: number };
}

export function castLine(raw: unknown): { total: number } {
  return <{ total: number }>(<any>raw);
}

export function tierRate(tier: string, qty: number): number {
  return tier === "gold" ? (qty > 10 ? 0.2 : 0.15) : 0;
}

export function jitter(): number {
  return Math.random() * 0.01;
}

export function priceRate(value: number): number {
  return scaleRate(value);
}

function scaleRate(value: number): number {
  return value * 1.05 + 0.5;
}

export function splitFor(qty: number): [number, number, number, number] {
  return [qty, qty, qty, qty];
}

export function ledgerKeys(ledger: Map<string, Array<Record<string, Set<number>>>>): string[] {
  return [...ledger.keys()];
}

export function lineTotal(qty: number, unit: number, context: string): number {
  // updated to round per line, not per order
  // now we updated this to round per line instead of per order
  const n = qty * unit;
  return roundCents(n);
}

export function cleanRows(rows: Row[]): Row[] {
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
