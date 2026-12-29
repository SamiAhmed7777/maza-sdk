import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { MAINNET, TESTNET, Wallet, WalletAccount, MazaValidationError, isValidAddress, p2pkhScriptFromAddress, type MazaIndexer, type WalletUtxo } from "../src/index.js";

const vectors = JSON.parse(
  readFileSync(new URL("../../spec/vectors.json", import.meta.url), "utf8"),
);

const derivationVectors = JSON.parse(
  readFileSync(new URL("../../spec/derivation-vectors.json", import.meta.url), "utf8"),
);
const seed = Uint8Array.from(Buffer.from(vectors.seedHex, "hex"));
const invalidIndexes = [
  -1, 2147483648, 4294967296, 2 ** 53, true, false, null,
  1.5, NaN, Infinity, "0", "0'", "m////0", "m/m/0",
] as unknown as number[];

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


describe("Derivation path validation", () => {
  it.each(derivationVectors)("preserves recovery address $network $derivation $account/$keyChain/$keyIndex", (v) => {
    const wallet = Wallet.fromSeed(seed, {
      network: v.network === "mainnet" ? MAINNET : TESTNET,
      account: v.account,
      derivation: v.derivation,
    });
    expect(wallet.getAddress(v.keyIndex, v.keyChain)).toBe(v.address);
  });

  for (const derivation of ["bip44", "mazacore"] as const) {
    it.each(invalidIndexes)(`rejects invalid ${derivation} path components: %s`, (invalid) => {
      const wallet = Wallet.fromSeed(seed, { derivation });
      expect(() => Wallet.fromSeed(seed, { account: invalid, derivation }))
        .toThrow(MazaValidationError);
      for (const accessor of [wallet.getAddress, wallet.getPublicKey, wallet.getPrivateKey, wallet.getWif]) {
        expect(() => accessor.call(wallet, invalid, 0)).toThrow(MazaValidationError);
        expect(() => accessor.call(wallet, 0, invalid)).toThrow(MazaValidationError);
      }
    });
  }

  it.each(invalidIndexes)("rejects invalid custom coin type: %s", (coinType) => {
    const wallet = Wallet.fromSeed(seed, { network: { ...MAINNET, coinType } });
    expect(() => wallet.getAddress()).toThrow(MazaValidationError);
  });

  it("preserves default parameters but rejects explicit null derivation", () => {
    expect(Wallet.fromSeed(seed).getAddress(undefined, undefined))
      .toBe(vectors.mainnet.addresses[0]);
    expect(() => Wallet.fromSeed(seed, { derivation: null as unknown as "bip44" }))
      .toThrow(MazaValidationError);
  });

  it("rejects invalid and impossible receiving ranges", () => {
    const wallet = Wallet.fromSeed(seed);
    expect(wallet.getReceivingAddresses(0)).toEqual([]);
    for (const count of [-1, true, false, null, 1.5, "1", 2147483649, 4294967296]) {
      expect(() => wallet.getReceivingAddresses(count as unknown as number)).toThrow(MazaValidationError);
    }
  });

  it("rejects invalid direct signing paths", () => {
    const wallet = Wallet.fromSeed(seed);
    const base = {
      txid: "ab".repeat(32), vout: 0, valueSats: 100000n,
      scriptPubKey: p2pkhScriptFromAddress(wallet.getAddress()),
      keyIndex: 0, keyChain: 0,
    };
    const outputs = [{ valueSats: 90000n, scriptPubKey: p2pkhScriptFromAddress(wallet.getAddress(1)) }];
    for (const field of ["keyIndex", "keyChain"]) {
      for (const invalid of invalidIndexes) {
        // null is the existing optional signing-input default.
        if (invalid === null) continue;
        expect(() => wallet.signTransaction([{ ...base, [field]: invalid }], outputs))
          .toThrow(MazaValidationError);
      }
    }
  });

  it("rejects explicit null change index", async () => {
    const wallet = Wallet.fromSeed(seed);
    const account = new WalletAccount({ wallet, indexer: {} as MazaIndexer, verifyUtxos: false });
    await expect(account.createTransaction({
      toAddress: wallet.getAddress(1), amountMaza: "0.0004",
      changeKeyIndex: null as unknown as number,
    })).rejects.toThrow(MazaValidationError);
  });

  it("rejects malformed or missing UTXO path fields before signing", async () => {
    const wallet = Wallet.fromSeed(seed);
    const account = new WalletAccount({ wallet, indexer: {} as MazaIndexer, verifyUtxos: false });
    const base = {
      txid: "ab".repeat(32), vout: 0, valueSats: 100000n,
      address: wallet.getAddress(), keyIndex: 0, keyChain: 0,
    };
    for (const field of ["keyIndex", "keyChain"]) {
      for (const invalid of [...invalidIndexes, undefined]) {
        const utxo = { ...base, [field]: invalid } as WalletUtxo;
        await expect(account.createTransaction({
          toAddress: wallet.getAddress(1), amountMaza: "0.0004", utxos: [utxo],
        })).rejects.toThrow(MazaValidationError);
      }
    }
  });
});
