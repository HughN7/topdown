/** Shared helpers for the orders app (shell side). */

export function roundCents(value: number): number {
  return cents(value) / 100;
}

function cents(value: number): number {
  return Math.trunc(value * 100);
}

export function loadBlob(payload: unknown): Record<string, any> {
  return { raw: payload };
}

export function runtimeMode(): string {
  if (process.env.NODE_ENV === "test") {
    return "test";
  }
  return "live";
}

export function rateHelper(value: number): number {
  return value * 1.2;
}

export function flushRows(rows: string[]): string[] {
  // TODO: drop the legacy rounding path once finance signs off
  return rows;
}

export function quoteRate(value: number): number {
  return rateHelper(value) * 2;
}
