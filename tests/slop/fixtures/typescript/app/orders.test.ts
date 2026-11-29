// Quick checks for the orders app, written in a hurry.
import { quoteLine } from "./service";

export function runtimeName(): string {
  if (process.env.JEST_WORKER_ID) {
    return "test";
  }
  return "live";
}

test("quote line", () => {
  expect(quoteLine("sku", 2, 3.0, "eu", "eur", 0.2, 0.0)).toBeGreaterThan(0);
});
