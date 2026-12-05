import { MazaValidationError } from "./errors.js";

export const SATS_PER_MAZA = 100_000_000n;

const MAZA_RE = /^(0|[1-9]\d*)(?:\.(\d{1,8}))?$/;
const USD_RE = /^(0|[1-9]\d*)(?:\.(\d{1,2}))?$/;

export function parseMazaToSats(amount: string): bigint {
  if (typeof amount !== "string") {
    throw new TypeError("MAZA amount must be a decimal string");
  }
  const match = MAZA_RE.exec(amount);
  if (!match) {
    throw new MazaValidationError(`invalid MAZA amount: ${JSON.stringify(amount)}`);
  }
  const whole = BigInt(match[1]!);
  const fraction = (match[2] ?? "").padEnd(8, "0");
  return whole * SATS_PER_MAZA + BigInt(fraction || "0");
}

export function formatSatsToMaza(sats: bigint): string {
  if (typeof sats !== "bigint") {
    throw new TypeError("satoshis must be a bigint");
  }
  if (sats < 0n) {
    throw new MazaValidationError("satoshis cannot be negative");
  }
  const whole = sats / SATS_PER_MAZA;
  const fraction = (sats % SATS_PER_MAZA).toString().padStart(8, "0");
  return `${whole}.${fraction}`;
}

export function normalizeUsd(amount: string): string {
  if (typeof amount !== "string") {
    throw new TypeError("USD amount must be a decimal string");
  }
  const match = USD_RE.exec(amount);
  if (!match) {
    throw new MazaValidationError(`invalid USD amount: ${JSON.stringify(amount)}`);
  }
  const whole = match[1]!;
  const fraction = (match[2] ?? "").padEnd(2, "0");
  if (BigInt(whole) === 0n && BigInt(fraction) === 0n) {
    throw new MazaValidationError("USD amount must be greater than zero");
  }
  return `${whole}.${fraction}`;
}

export function assertPositiveSats(sats: bigint, field = "amount"): bigint {
  if (sats <= 0n) {
    throw new MazaValidationError(`${field} must be greater than zero`);
  }
  return sats;
}
