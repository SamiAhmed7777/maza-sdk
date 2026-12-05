import { createBase58check } from "@scure/base";
import { sha256 } from "@noble/hashes/sha2.js";
import { ripemd160 } from "@noble/hashes/legacy.js";
import { MazaValidationError } from "./errors.js";
import { MAINNET, type MazaNetwork } from "./networks.js";

const base58check = createBase58check(sha256);

export function hash160(data: Uint8Array): Uint8Array {
  return ripemd160(sha256(data));
}

export function base58CheckEncode(payload: Uint8Array): string {
  return base58check.encode(payload);
}

export function base58CheckDecode(value: string): Uint8Array {
  try {
    return base58check.decode(value);
  } catch (error) {
    throw new MazaValidationError("invalid base58check value", { cause: error });
  }
}

export function addressFromPublicKey(publicKey: Uint8Array, network: MazaNetwork = MAINNET): string {
  if (publicKey.length !== 33 && publicKey.length !== 65) {
    throw new MazaValidationError("public key must be compressed or uncompressed");
  }
  return base58CheckEncode(Uint8Array.from([network.pubkeyVersion, ...hash160(publicKey)]));
}

export interface DecodedAddress {
  version: number;
  hash: Uint8Array;
}

export function decodeAddress(address: string, network: MazaNetwork = MAINNET): DecodedAddress {
  const payload = base58CheckDecode(address);
  if (payload.length !== 21) {
    throw new MazaValidationError("MAZA address payload must be 21 bytes");
  }
  if (payload[0] !== network.pubkeyVersion && payload[0] !== network.scriptVersion) {
    throw new MazaValidationError("address version does not match the selected network");
  }
  return { version: payload[0]!, hash: payload.slice(1) };
}

export function isValidAddress(address: string, network: MazaNetwork = MAINNET): boolean {
  try {
    decodeAddress(address, network);
    return true;
  } catch {
    return false;
  }
}

export function p2pkhScriptFromHash(hash: Uint8Array): Uint8Array {
  if (hash.length !== 20) {
    throw new MazaValidationError("hash160 must be 20 bytes");
  }
  return Uint8Array.from([0x76, 0xa9, 0x14, ...hash, 0x88, 0xac]);
}

export function p2pkhScriptFromAddress(address: string, network: MazaNetwork = MAINNET): Uint8Array {
  const decoded = decodeAddress(address, network);
  if (decoded.version !== network.pubkeyVersion) {
    throw new MazaValidationError("address is not a P2PKH address");
  }
  return p2pkhScriptFromHash(decoded.hash);
}

export function wifFromPrivateKey(
  privateKey: Uint8Array,
  network: MazaNetwork = MAINNET,
  compressed = true,
): string {
  if (privateKey.length !== 32) {
    throw new MazaValidationError("private key must be 32 bytes");
  }
  const suffix = compressed ? [1] : [];
  return base58CheckEncode(Uint8Array.from([network.wifVersion, ...privateKey, ...suffix]));
}

export interface DecodedWif {
  privateKey: Uint8Array;
  compressed: boolean;
}

export function privateKeyFromWif(wif: string, network: MazaNetwork = MAINNET): DecodedWif {
  const payload = base58CheckDecode(wif);
  if (payload.length !== 33 && payload.length !== 34) {
    throw new MazaValidationError("invalid WIF payload length");
  }
  if (payload[0] !== network.wifVersion) {
    throw new MazaValidationError("WIF version does not match the selected network");
  }
  const compressed = payload.length === 34;
  if (compressed && payload[33] !== 1) {
    throw new MazaValidationError("invalid WIF compression marker");
  }
  return { privateKey: payload.slice(1, 33), compressed };
}
