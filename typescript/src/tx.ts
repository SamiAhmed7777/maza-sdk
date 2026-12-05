import { secp256k1 } from "@noble/curves/secp256k1.js";
import { sha256 } from "@noble/hashes/sha2.js";
import { hash160, p2pkhScriptFromHash } from "./address.js";
import { MazaValidationError } from "./errors.js";

export const DUST_THRESHOLD_SATS = 546n;
export const MAX_FEE_SATS = 10_000_000n;
export const FALLBACK_FEE_RATE_PER_K = 10_000n;
export const MIN_FEE_RATE_PER_K = 1_000n;
export const MAX_STANDARD_TX_SIZE = 100_000;
export const MAX_MONEY_SATS = 240_000_000_000_000_000n;

export interface TxInput {
  txid: string;
  vout: number;
  scriptPubKey: Uint8Array;
  valueSats: bigint;
  sequence?: number;
  keyIndex?: number;
  keyChain?: number;
}

export interface TxOutput {
  valueSats: bigint;
  scriptPubKey: Uint8Array;
}

export interface UnsignedTransaction {
  version?: number;
  inputs: TxInput[];
  outputs: TxOutput[];
  locktime?: number;
}

export interface SignedTransaction {
  rawHex: string;
  txid: string;
  inputs: TxInput[];
  outputs: TxOutput[];
  feeSats: bigint;
}

export interface ParsedInput {
  txid: string;
  vout: number;
  scriptSig: Uint8Array;
  sequence: number;
}

export interface ParsedOutput {
  valueSats: bigint;
  scriptPubKey: Uint8Array;
}

export interface ParsedTransaction {
  txid: string;
  version: number;
  inputs: ParsedInput[];
  outputs: ParsedOutput[];
  locktime: number;
  size: number;
}

export interface SigningKey {
  privateKey: Uint8Array;
  publicKey: Uint8Array;
}

export type KeyProvider = (input: TxInput, index: number) => SigningKey;

export function bytesToHex(bytes: Uint8Array): string {
  let hex = "";
  for (const byte of bytes) hex += byte.toString(16).padStart(2, "0");
  return hex;
}

export function hexToBytes(hex: string): Uint8Array {
  if (typeof hex !== "string" || hex.length % 2 !== 0 || !/^[0-9a-fA-F]*$/.test(hex)) {
    throw new MazaValidationError("invalid hex");
  }
  const out = new Uint8Array(hex.length / 2);
  for (let index = 0; index < out.length; index++) {
    out[index] = Number.parseInt(hex.slice(index * 2, index * 2 + 2), 16);
  }
  return out;
}

function reverse(bytes: Uint8Array): Uint8Array {
  return Uint8Array.from(bytes).reverse();
}

function concat(...parts: Uint8Array[]): Uint8Array {
  const length = parts.reduce((sum, part) => sum + part.length, 0);
  const out = new Uint8Array(length);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

function u32(value: number): Uint8Array {
  if (!Number.isInteger(value) || value < 0 || value > 0xffffffff) {
    throw new MazaValidationError("u32 out of range");
  }
  const out = new Uint8Array(4);
  new DataView(out.buffer).setUint32(0, value, true);
  return out;
}

function u64(value: bigint): Uint8Array {
  if (value < 0n || value > 0xffffffffffffffffn) {
    throw new MazaValidationError("u64 out of range");
  }
  const out = new Uint8Array(8);
  new DataView(out.buffer).setBigUint64(0, value, true);
  return out;
}

function encodeVarInt(value: number): Uint8Array {
  if (!Number.isSafeInteger(value) || value < 0) {
    throw new MazaValidationError("varint out of range");
  }
  if (value < 0xfd) return Uint8Array.of(value);
  if (value <= 0xffff) {
    const out = new Uint8Array(3);
    out[0] = 0xfd;
    new DataView(out.buffer).setUint16(1, value, true);
    return out;
  }
  if (value <= 0xffffffff) {
    const out = new Uint8Array(5);
    out[0] = 0xfe;
    new DataView(out.buffer).setUint32(1, value, true);
    return out;
  }
  const out = new Uint8Array(9);
  out[0] = 0xff;
  new DataView(out.buffer).setBigUint64(1, BigInt(value), true);
  return out;
}

function readVarInt(data: Uint8Array, offset: number): [number, number] {
  if (offset >= data.length) throw new MazaValidationError("truncated varint");
  const prefix = data[offset]!;
  if (prefix < 0xfd) return [prefix, offset + 1];
  if (prefix === 0xfd) {
    if (offset + 3 > data.length) throw new MazaValidationError("truncated varint");
    return [new DataView(data.buffer, data.byteOffset + offset + 1, 2).getUint16(0, true), offset + 3];
  }
  if (prefix === 0xfe) {
    if (offset + 5 > data.length) throw new MazaValidationError("truncated varint");
    return [new DataView(data.buffer, data.byteOffset + offset + 1, 4).getUint32(0, true), offset + 5];
  }
  if (offset + 9 > data.length) throw new MazaValidationError("truncated varint");
  const value = new DataView(data.buffer, data.byteOffset + offset + 1, 8).getBigUint64(0, true);
  if (value > BigInt(Number.MAX_SAFE_INTEGER)) throw new MazaValidationError("varint too large");
  return [Number(value), offset + 9];
}

function varBytes(bytes: Uint8Array): Uint8Array {
  return concat(encodeVarInt(bytes.length), bytes);
}

function validateTxid(txid: string): Uint8Array {
  const bytes = hexToBytes(txid);
  if (bytes.length !== 32) throw new MazaValidationError("txid must be 32 bytes");
  return bytes;
}

function validateTransaction(tx: UnsignedTransaction): void {
  if (!tx.inputs.length) throw new MazaValidationError("transaction needs at least one input");
  if (!tx.outputs.length) throw new MazaValidationError("transaction needs at least one output");
  let outputTotal = 0n;
  for (const output of tx.outputs) {
    if (output.valueSats < 0n) throw new MazaValidationError("negative output value");
    if (output.valueSats > MAX_MONEY_SATS) {
      throw new MazaValidationError("output value exceeds MAX_MONEY");
    }
    outputTotal += output.valueSats;
  }
  if (outputTotal > MAX_MONEY_SATS) {
    throw new MazaValidationError("output total exceeds MAX_MONEY");
  }
  let inputTotal = 0n;
  const seenOutpoints = new Set<string>();
  for (const input of tx.inputs) {
    if (input.valueSats < 0n) throw new MazaValidationError("negative input value");
    if (input.valueSats > MAX_MONEY_SATS) {
      throw new MazaValidationError("input value exceeds MAX_MONEY");
    }
    inputTotal += input.valueSats;
    validateTxid(input.txid);
    const outpoint = `${input.txid.toLowerCase()}:${input.vout}`;
    if (seenOutpoints.has(outpoint)) {
      throw new MazaValidationError("duplicate transaction input");
    }
    seenOutpoints.add(outpoint);
  }
  if (inputTotal > MAX_MONEY_SATS) {
    throw new MazaValidationError("input total exceeds MAX_MONEY");
  }
  if (outputTotal > inputTotal) throw new MazaValidationError("negative fee");
}

export function sighashAll(tx: UnsignedTransaction, inputIndex: number): Uint8Array {
  if (inputIndex < 0 || inputIndex >= tx.inputs.length) {
    throw new MazaValidationError("input index out of range");
  }
  const chunks: Uint8Array[] = [u32(tx.version ?? 1), encodeVarInt(tx.inputs.length)];
  tx.inputs.forEach((input, index) => {
    chunks.push(reverse(validateTxid(input.txid)));
    chunks.push(u32(input.vout));
    chunks.push(varBytes(index === inputIndex ? input.scriptPubKey : new Uint8Array()));
    chunks.push(u32(input.sequence ?? 0xffffffff));
  });
  chunks.push(encodeVarInt(tx.outputs.length));
  for (const output of tx.outputs) {
    chunks.push(u64(output.valueSats));
    chunks.push(varBytes(output.scriptPubKey));
  }
  chunks.push(u32(tx.locktime ?? 0));
  chunks.push(u32(1));
  return sha256(sha256(concat(...chunks)));
}

export function pushData(data: Uint8Array): Uint8Array {
  if (data.length <= 75) return concat(Uint8Array.of(data.length), data);
  if (data.length <= 0xff) return concat(Uint8Array.of(0x4c, data.length), data);
  if (data.length <= 0xffff) {
    const out = new Uint8Array(3);
    out[0] = 0x4d;
    new DataView(out.buffer).setUint16(1, data.length, true);
    return concat(out, data);
  }
  throw new MazaValidationError("pushData too large");
}

export function serializeTransaction(tx: UnsignedTransaction, scriptSigs: Uint8Array[]): Uint8Array {
  if (scriptSigs.length !== tx.inputs.length) {
    throw new MazaValidationError("one scriptSig per input required");
  }
  const chunks: Uint8Array[] = [u32(tx.version ?? 1), encodeVarInt(tx.inputs.length)];
  tx.inputs.forEach((input, index) => {
    chunks.push(reverse(validateTxid(input.txid)));
    chunks.push(u32(input.vout));
    chunks.push(varBytes(scriptSigs[index]!));
    chunks.push(u32(input.sequence ?? 0xffffffff));
  });
  chunks.push(encodeVarInt(tx.outputs.length));
  for (const output of tx.outputs) {
    chunks.push(u64(output.valueSats));
    chunks.push(varBytes(output.scriptPubKey));
  }
  chunks.push(u32(tx.locktime ?? 0));
  return concat(...chunks);
}

export function txidOf(raw: Uint8Array): string {
  return bytesToHex(reverse(sha256(sha256(raw))));
}

export function signTransaction(tx: UnsignedTransaction, keyProvider: KeyProvider): SignedTransaction {
  validateTransaction(tx);
  for (const input of tx.inputs) {
    const script = input.scriptPubKey;
    const isP2pkh =
      script.length === 25 &&
      script[0] === 0x76 &&
      script[1] === 0xa9 &&
      script[2] === 0x14 &&
      script[23] === 0x88 &&
      script[24] === 0xac;
    if (!isP2pkh) {
      throw new MazaValidationError("only P2PKH inputs can be signed");
    }
  }
  const scriptSigs = tx.inputs.map((input, index) => {
    const { privateKey, publicKey } = keyProvider(input, index);
    if (privateKey.length !== 32) throw new MazaValidationError("private key must be 32 bytes");
    if (publicKey.length !== 33 && publicKey.length !== 65) {
      throw new MazaValidationError("public key must be compressed or uncompressed");
    }
    const digest = sighashAll(tx, index);
    const der = secp256k1.sign(digest, privateKey, {
      prehash: false,
      lowS: true,
      format: "der",
    });
    return concat(pushData(concat(der, Uint8Array.of(1))), pushData(publicKey));
  });
  const raw = serializeTransaction(tx, scriptSigs);
  if (raw.length > MAX_STANDARD_TX_SIZE) {
    throw new MazaValidationError("transaction exceeds MAX_STANDARD_TX_SIZE");
  }
  const inputTotal = tx.inputs.reduce((sum, input) => sum + input.valueSats, 0n);
  const outputTotal = tx.outputs.reduce((sum, output) => sum + output.valueSats, 0n);
  return {
    rawHex: bytesToHex(raw),
    txid: txidOf(raw),
    inputs: tx.inputs,
    outputs: tx.outputs,
    feeSats: inputTotal - outputTotal,
  };
}

export function parseTransaction(rawHex: string): ParsedTransaction {
  const raw = hexToBytes(rawHex);
  let offset = 0;
  const need = (count: number) => {
    if (offset + count > raw.length) throw new MazaValidationError("truncated transaction");
  };
  need(4);
  const version = new DataView(raw.buffer, raw.byteOffset, 4).getUint32(0, true);
  offset += 4;
  const [inputCount, afterInputs] = readVarInt(raw, offset);
  offset = afterInputs;
  const inputs: ParsedInput[] = [];
  for (let i = 0; i < inputCount; i++) {
    need(32 + 4);
    const txid = bytesToHex(reverse(raw.slice(offset, offset + 32)));
    offset += 32;
    const vout = new DataView(raw.buffer, raw.byteOffset + offset, 4).getUint32(0, true);
    offset += 4;
    const [scriptLength, afterScriptLength] = readVarInt(raw, offset);
    offset = afterScriptLength;
    need(scriptLength + 4);
    const scriptSig = raw.slice(offset, offset + scriptLength);
    offset += scriptLength;
    const sequence = new DataView(raw.buffer, raw.byteOffset + offset, 4).getUint32(0, true);
    offset += 4;
    inputs.push({ txid, vout, scriptSig, sequence });
  }
  const [outputCount, afterOutputs] = readVarInt(raw, offset);
  offset = afterOutputs;
  const outputs: ParsedOutput[] = [];
  for (let i = 0; i < outputCount; i++) {
    need(8);
    const valueSats = new DataView(raw.buffer, raw.byteOffset + offset, 8).getBigUint64(0, true);
    offset += 8;
    const [scriptLength, afterScriptLength] = readVarInt(raw, offset);
    offset = afterScriptLength;
    need(scriptLength);
    const scriptPubKey = raw.slice(offset, offset + scriptLength);
    offset += scriptLength;
    outputs.push({ valueSats, scriptPubKey });
  }
  need(4);
  const locktime = new DataView(raw.buffer, raw.byteOffset + offset, 4).getUint32(0, true);
  offset += 4;
  if (offset !== raw.length) throw new MazaValidationError("trailing bytes after transaction");
  return { txid: txidOf(raw), version, inputs, outputs, locktime, size: raw.length };
}

function readPushes(script: Uint8Array): Uint8Array[] {
  const pushes: Uint8Array[] = [];
  let offset = 0;
  while (offset < script.length) {
    const opcode = script[offset]!;
    offset += 1;
    let length: number;
    if (opcode >= 1 && opcode <= 75) {
      length = opcode;
    } else if (opcode === 0x4c) {
      if (offset + 1 > script.length) throw new MazaValidationError("truncated pushdata1");
      length = script[offset]!;
      offset += 1;
    } else if (opcode === 0x4d) {
      if (offset + 2 > script.length) throw new MazaValidationError("truncated pushdata2");
      length = new DataView(script.buffer, script.byteOffset + offset, 2).getUint16(0, true);
      offset += 2;
    } else {
      throw new MazaValidationError("non-push opcode in scriptSig");
    }
    if (offset + length > script.length) throw new MazaValidationError("truncated push data");
    pushes.push(script.slice(offset, offset + length));
    offset += length;
  }
  return pushes;
}

export function verifyInputSignature(
  rawHex: string,
  inputIndex: number,
  previousScriptPubKey: Uint8Array,
): boolean {
  try {
    const parsed = parseTransaction(rawHex);
    const input = parsed.inputs[inputIndex];
    if (!input) return false;
    const pushes = readPushes(input.scriptSig);
    if (pushes.length !== 2) return false;
    const signatureWithType = pushes[0]!;
    const publicKey = pushes[1]!;
    if (signatureWithType.length < 2 || signatureWithType[signatureWithType.length - 1] !== 1) {
      return false;
    }
    if (previousScriptPubKey.length !== 25
      || previousScriptPubKey[0] !== 0x76
      || previousScriptPubKey[1] !== 0xa9
      || previousScriptPubKey[2] !== 0x14
      || previousScriptPubKey[23] !== 0x88
      || previousScriptPubKey[24] !== 0xac) {
      return false;
    }
    const expectedHash = previousScriptPubKey.slice(3, 23);
    const actualHash = hash160(publicKey);
    if (bytesToHex(expectedHash) !== bytesToHex(actualHash)) return false;
    const tx: UnsignedTransaction = {
      version: parsed.version,
      inputs: parsed.inputs.map((parsedInput, index) => ({
        txid: parsedInput.txid,
        vout: parsedInput.vout,
        scriptPubKey: index === inputIndex ? previousScriptPubKey : new Uint8Array(),
        valueSats: 0n,
        sequence: parsedInput.sequence,
      })),
      outputs: parsed.outputs.map((output) => ({
        valueSats: output.valueSats,
        scriptPubKey: output.scriptPubKey,
      })),
      locktime: parsed.locktime,
    };
    const digest = sighashAll(tx, inputIndex);
    const der = signatureWithType.slice(0, -1);
    return secp256k1.verify(der, digest, publicKey, {
      prehash: false,
      lowS: true,
      format: "der",
    });
  } catch {
    return false;
  }
}

export function estimateFeeSats(
  sizeBytes: bigint,
  ratePerK: bigint = FALLBACK_FEE_RATE_PER_K,
): bigint {
  if (typeof sizeBytes !== "bigint" || typeof ratePerK !== "bigint") {
    throw new MazaValidationError("fee size and rate must be integers");
  }
  if (sizeBytes < 0n || sizeBytes > BigInt(MAX_STANDARD_TX_SIZE)) {
    throw new MazaValidationError("transaction size outside standard range");
  }
  if (ratePerK < MIN_FEE_RATE_PER_K) {
    throw new MazaValidationError("fee rate is below the network minimum");
  }
  return (sizeBytes * ratePerK + 999n) / 1000n;
}

export function estimateTransactionSize(inputCount: number, outputCount: number): bigint {
  if (inputCount < 0 || outputCount < 0) throw new MazaValidationError("negative count");
  return BigInt(10 + 148 * inputCount + 34 * outputCount);
}

export { p2pkhScriptFromHash };
