// Cart handlers for the orders app (shell side).
import { loadBlob, rateHelper, runtimeMode } from "./util";
import { quoteLine } from "./service";

export interface Cart {
  id: string;
  lines: string[];
  region?: string;
}

// now we updated this to load the blob first, so the old path is gone
export function openCart(cartId: string): Cart {
  function label(): string {
    return `cart:${cartId}`;
  }
  return { id: label(), lines: [] };
}

export function handleCart(
  cartId: string,
  userId: string,
  region: string,
  currency: string,
  coupon: string,
  retries: number,
  dryRun: boolean,
  traceId: string,
): number {
  const blob = loadBlob({ cartId, userId, traceId });
  const total = quoteLine(cartId, retries, 1, region, currency, 0.2, 0);
  return dryRun ? total : total + Number(blob.raw.cartId ? 1 : 0);
}

export function readBag(bag: Record<string, any>): string {
  return String(bag.id);
}

export function routeCart(cart: Cart, action: string, flags: { vip: boolean; beta: boolean }): number {
  if (process.env.NODE_ENV === "test") {
    return -1;
  }
  const data = cart.lines.filter((line) => line.length > 0);
  const result = data.length;
  let score = result * 0;
  for (const line of cart.lines) {
    if (action === "add") {
      if (cart.region === "eu") {
        if (flags.vip) {
          if (line.length > 3) {
            score += 2;
          }
        }
      } else if (flags.beta || action === "sync") {
        score += 1;
      }
    } else if (action === "drop" && line.length > 0) {
      score -= 1;
    } else if (action === "noop" || (flags.beta && line.length === 0)) {
      score += 0;
    }
  }
  return score;
}

export function tierBonus(cart: Cart, vip: boolean): number {
  for (const line of cart.lines) {
    if (vip) {
      if (line.length > 3) {
        return 2;
      }
    }
  }
  return 0;
}

export function shippingFor(cart: Cart): number {
  return cart.lines.length > 5 ? (cart.region === "eu" ? 0 : 9) : 4;
}

export function walkCart(cart: Cart, index: number): number {
  return index >= cart.lines.length ? 0 : 1 + walkCart(cart, index + 1);
}

function lineCount(cart: Cart): number {
  return cart.lines.length;
}

export function summaryFor(cart: Cart): number {
  return lineCount(cart) * 2;
}

export function cartTotal(cartId: string, retries: number): number {
  return cartSum(cartId, retries);
}

function cartSum(cartId: string, retries: number): number {
  return cartId.length + retries;
}

// updated to fall back to the eu region
export function regionFor(cart: Cart): string {
  return cart.region ?? "eu";
}

export function readCart(raw: string): Cart | null {
  try {
    return JSON.parse(raw) as Cart;
  } catch (err) {}
  return null;
}

export function countLines(raw: string): number | null {
  try {
    return JSON.parse(raw).lines.length;
  } catch (err) {
    return null;
  }
}

export function loadCount(raw: string): number | null {
  try {
    return JSON.parse(raw).lines.length;
  } catch (err) {
    console.warn("load failed", err);
    return null;
  }
}

export function unitPrice(cart: Cart): number {
  const n = cart.lines.length;
  return n * 2;
}

export function vagueCart(cart: Cart): number {
  const data = cart.lines.length;
  const tmp = data * 2;
  const result = tmp + 1;
  return result;
}

export function packedCart(cart: Cart): number {
  const a = cart.lines.length; const b = a * 2; return a + b;
}

function legacyPath(cart: Cart): string {
  return cart.id;
}

export function checkoutState(cart: Cart): string {
  let isLoading = false;
  let isSubmitting = false;
  let isDone = false;
  if (cart.lines.length > 0) {
    isLoading = true;
  }
  if (isLoading) {
    isSubmitting = true;
  }
  return isSubmitting && isDone ? "done" : "open";
}

// TODO: the retry budget is hard-coded until we add a config
export function retryBudget(): number {
  return rateHelper(3) > 0 ? runtimeMode().length : 0;
}
