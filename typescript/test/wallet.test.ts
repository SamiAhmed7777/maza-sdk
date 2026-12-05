import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { TESTNET, Wallet, isValidAddress } from "../src/index.js";

const vectors = JSON.parse(
  readFileSync(new URL("../../spec/vectors.json", import.meta.url), "utf8"),
);

describe("Wallet keys and addresses", () => {
  it("derives the MAZA BIP44 addresses and WIF from the canonical mnemonic", () => {
    const wallet = Wallet.fromMnemonic(vectors.mnemonic);
    expect(wallet.getAddress(0, 0)).toBe(vectors.mainnet.addresses[0]);
    expect(wallet.getAddress(1, 0)).toBe(vectors.mainnet.addresses[1]);
    expect(wallet.getAddress(2, 0)).toBe(vectors.mainnet.addresses[2]);
    expect(wallet.getWif(0, 0)).toBe(vectors.mainnet.wif0);
  });

  it("derives the same keys from the raw seed", () => {
    const wallet = Wallet.fromSeed(Uint8Array.from(Buffer.from(vectors.seedHex, "hex")));
    expect(wallet.getAddress(0, 0)).toBe(vectors.mainnet.addresses[0]);
  });

  it("uses testnet version bytes only when explicitly selected", () => {
    const wallet = Wallet.fromMnemonic(vectors.mnemonic, { network: TESTNET });
    expect(wallet.getAddress(0, 0)).toBe(vectors.testnet.addresses[0]);
    expect(wallet.getAddress(1, 0)).toBe(vectors.testnet.addresses[1]);
    expect(wallet.getWif(0, 0)).toBe(vectors.testnet.wif0);
    expect(isValidAddress(vectors.mainnet.addresses[0], TESTNET)).toBe(false);
  });

  it("creates a fresh 12-word wallet", () => {
    const { wallet, mnemonic } = Wallet.create();
    expect(mnemonic.trim().split(/\s+/)).toHaveLength(12);
    expect(isValidAddress(wallet.getAddress(0, 0))).toBe(true);
  });

  it("returns a receive set and a distinct change address", () => {
    const wallet = Wallet.fromMnemonic(vectors.mnemonic);
    expect(wallet.getReceivingAddresses(3)).toEqual(vectors.mainnet.addresses);
    expect(wallet.getAddress(0, 1)).not.toBe(wallet.getAddress(0, 0));
    expect(isValidAddress(wallet.getAddress(0, 1))).toBe(true);
  });

  it("rejects an invalid mnemonic", () => {
    expect(() => Wallet.fromMnemonic("abandon abandon abandon")).toThrow();
  });

  it("rejects an unknown derivation scheme instead of silently using BIP44", () => {
    const seed = Uint8Array.from(Buffer.from(vectors.seedHex, "hex"));
    expect(() => Wallet.fromSeed(seed, { derivation: "mazacore " as "bip44" }))
      .toThrow(/unknown derivation/);
  });

  it("rejects truncated seeds", () => {
    expect(() => Wallet.fromSeed(new Uint8Array(15))).toThrow(/16\.\.64/);
  });
});
