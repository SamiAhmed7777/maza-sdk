import { MazaValidationError } from "./errors.js";
import { formatSatsToMaza, parseMazaToSats } from "./money.js";
import { MAINNET, type MazaNetwork } from "./networks.js";
import { isValidAddress } from "./address.js";

export interface MazaUriOptions {
  amountMaza?: string;
  label?: string;
  message?: string;
}

export interface ParsedMazaUri {
  address: string;
  amountMaza?: string;
  label?: string;
  message?: string;
}

function normalizeUriAmount(value: string): string {
  let normalized = value;
  if (normalized.startsWith(".")) normalized = `0${normalized}`;
  if (normalized.endsWith(".")) normalized = `${normalized}0`;
  if (!/^(0|[1-9]\d*)(?:\.\d{1,8})?$/.test(normalized)) {
    throw new MazaValidationError("URI amount must be unsigned decimal MAZA");
  }
  return normalized;
}

export function buildMazaUri(
  address: string,
  options: MazaUriOptions = {},
  network: MazaNetwork = MAINNET,
): string {
  if (!isValidAddress(address, network)) {
    throw new MazaValidationError("invalid MAZA address");
  }
  const params: string[] = [];
  if (options.amountMaza !== undefined) {
    const sats = parseMazaToSats(normalizeUriAmount(options.amountMaza));
    if (sats <= 0n) throw new MazaValidationError("URI amount must be greater than zero");
    params.push(`amount=${encodeURIComponent(formatSatsToMaza(sats))}`);
  }
  if (options.label !== undefined) {
    params.push(`label=${encodeURIComponent(options.label)}`);
  }
  if (options.message !== undefined) {
    params.push(`message=${encodeURIComponent(options.message)}`);
  }
  return `maza:${address}${params.length ? `?${params.join("&")}` : ""}`;
}

export function parseMazaUri(uri: string, network: MazaNetwork = MAINNET): ParsedMazaUri {
  if (typeof uri !== "string" || !uri.startsWith("maza:")) {
    throw new MazaValidationError("URI must start with maza:");
  }
  let withoutScheme = uri.slice("maza:".length);
  if (withoutScheme.startsWith("//")) withoutScheme = withoutScheme.slice(2);
  const question = withoutScheme.indexOf("?");
  const address = question === -1 ? withoutScheme : withoutScheme.slice(0, question);
  if (!isValidAddress(address, network)) {
    throw new MazaValidationError("URI contains an invalid MAZA address");
  }
  const result: ParsedMazaUri = { address };
  if (question === -1) return result;

  const query = withoutScheme.slice(question + 1);
  const seen = new Set<string>();
  for (const pair of query.split("&")) {
    if (!pair) continue;
    const equals = pair.indexOf("=");
    const rawKey = equals === -1 ? pair : pair.slice(0, equals);
    const rawValue = equals === -1 ? "" : pair.slice(equals + 1);
    let key: string;
    let value: string;
    try {
      key = decodeURIComponent(rawKey);
      value = decodeURIComponent(rawValue);
    } catch (error) {
      throw new MazaValidationError("URI contains malformed percent encoding", { cause: error });
    }
    if (seen.has(key)) {
      throw new MazaValidationError(`URI repeats the ${key} parameter`);
    }
    seen.add(key);
    if (key === "amount") {
      const sats = parseMazaToSats(normalizeUriAmount(value));
      if (sats <= 0n) throw new MazaValidationError("URI amount must be greater than zero");
      result.amountMaza = formatSatsToMaza(sats);
    } else if (key === "label") {
      result.label = value;
    } else if (key === "message") {
      result.message = value;
    }
  }
  return result;
}
