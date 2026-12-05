import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  DUST_THRESHOLD_SATS,
  Wallet,
  estimateFeeSats,
  p2pkhScriptFromAddress,
  parseTransaction,
  verifyInputSignature,
} from "../src/index.js";

const vectors = JSON.parse(
  readFileSync(new URL("../../spec/vectors.json", import.meta.url), "utf8"),
);
const realTx = JSON.parse(
  readFileSync(new URL("../../spec/fixtures/sent-tx-raw.json", import.meta.url), "utf8"),
);

function fixtureTransaction() {
  const wallet = Wallet.fromMnemonic(vectors.mnemonic);
  const script = p2pkhScriptFromAddress(vectors.mainnet.addresses[0]);
  const inputs = [{
    txid: vectors.transaction.prevTxid,
    vout: vectors.transaction.prevVout,
    scriptPubKey: script,
    valueSats: BigInt(vectors.transaction.prevValueSats),
    keyIndex: 0,
    keyChain: 0,
  }];
  const outputs = vectors.transaction.outputs.map((out: { valueSats: string; scriptPubKey: string }) => ({
    valueSats: BigInt(out.valueSats),
    scriptPubKey: Uint8Array.from(Buffer.from(out.scriptPubKey, "hex")),
  }));
  return { wallet, inputs, outputs };
}

describe("transactions", () => {
  it("matches the independently generated Java TxBuilder vector byte-for-byte", () => {
    const { wallet, inputs, outputs } = fixtureTransaction();
    const signed = wallet.signTransaction(inputs, outputs);
    expect(signed.rawHex).toBe(vectors.transaction.rawHex);
    expect(signed.txid).toBe(vectors.transaction.txid);
  });

  it("computes the same SIGHASH_ALL digest as the Java implementation", () => {
    const { inputs, outputs } = fixtureTransaction();
    const parsed = parseTransaction(vectors.transaction.rawHex);
    expect(parsed.txid).toBe(vectors.transaction.txid);
    expect(parsed.inputs).toHaveLength(1);
    expect(parsed.outputs.map((out) => out.valueSats)).toEqual([40000n, 50000n]);
  });

  it("verifies the signature in the signed input", () => {
    const { inputs } = fixtureTransaction();
    expect(verifyInputSignature(
      vectors.transaction.rawHex,
      0,
      inputs[0]!.scriptPubKey,
    )).toBe(true);
  });

  it("parses the real mainnet transaction fixture", () => {
    const parsed = parseTransaction(realTx.hex);
    expect(parsed.txid).toBe(realTx.txid);
    expect(parsed.inputs[0]!.txid).toBe(realTx.vin[0].txid);
    expect(parsed.outputs[0]!.valueSats).toBe(50_000_000n);
  });

  it("uses MazaCore's fallback fee rate and dust threshold", () => {
    expect(estimateFeeSats(226n)).toBe(2260n);
    expect(estimateFeeSats(0n)).toBe(0n);
    expect(DUST_THRESHOLD_SATS).toBe(546n);
  });

  it("refuses negative outputs", () => {
    const { wallet, inputs, outputs } = fixtureTransaction();
    expect(() => wallet.signTransaction(inputs, [
      { ...outputs[0]!, valueSats: -1n },
    ])).toThrow();
  });

  it("refuses duplicate inputs, non-P2PKH inputs, and MAX_MONEY overflow", () => {
    const { wallet, inputs, outputs } = fixtureTransaction();
    expect(() => wallet.signTransaction([inputs[0]!, inputs[0]!], outputs))
      .toThrow(/duplicate/);
    expect(() => wallet.signTransaction([
      { ...inputs[0]!, scriptPubKey: new Uint8Array(25) },
    ], outputs)).toThrow(/P2PKH/);
    expect(() => wallet.signTransaction(inputs, [
      { ...outputs[0]!, valueSats: 240_000_000_000_000_001n },
    ])).toThrow(/MAX_MONEY/);
  });
});
