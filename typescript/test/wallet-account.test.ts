import { describe, expect, it } from "vitest";
import {
  MazaBroadcastError,
  MazaTransportError,
  Wallet,
  WalletAccount,
  hexToBytes,
  p2pkhScriptFromAddress,
  txidOf,
  type MazaIndexer,
  type WalletUtxo,
} from "../src/index.js";

const mnemonic = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about";

function makeAccount(utxos: WalletUtxo[], onBroadcast?: (rawHex: string) => void) {
  const wallet = Wallet.fromMnemonic(mnemonic);
  const indexer = {
    getWallet: async (addresses: string[]) => ({
      height: 1,
      addresses: Object.fromEntries(addresses.map((address) => [address, {
        balanceSats: 0n,
        utxos: [],
        txs: [],
        truncated: false,
      }])),
    }),
    broadcast: async (rawHex: string) => {
      onBroadcast?.(rawHex);
      return { txid: txidOf(hexToBytes(rawHex)) };
    },
  } as unknown as MazaIndexer;
  const account = new WalletAccount({
    wallet,
    indexer,
    verifyUtxos: false,
    receivingAddressCount: 1,
    changeAddressCount: 1,
  });
  return { wallet, account, utxos };
}

function utxoFor(wallet: Wallet, valueSats: bigint): WalletUtxo {
  return {
    txid: "ab".repeat(32),
    vout: 0,
    valueSats,
    address: wallet.getAddress(0, 0),
    keyIndex: 0,
    keyChain: 0,
  };
}

describe("WalletAccount", () => {
  it("maps indexer UTXOs back to their derivation paths", async () => {
    const wallet = Wallet.fromMnemonic(mnemonic);
    const address = wallet.getAddress(0, 0);
    const indexer = {
      getWallet: async () => ({
        height: 10,
        addresses: {
          [address]: {
            balanceSats: 100000n,
            utxos: [{ txid: "cd".repeat(32), vout: 1, valueSats: 100000n }],
            txs: [],
            truncated: false,
          },
        },
      }),
    } as unknown as MazaIndexer;
    const account = new WalletAccount({
      wallet,
      indexer,
      verifyUtxos: false,
      receivingAddressCount: 1,
      changeAddressCount: 0,
    });
    const utxos = await account.getUtxos();
    expect(utxos).toHaveLength(1);
    expect(utxos[0]).toMatchObject({ keyIndex: 0, keyChain: 0, valueSats: 100000n });
    expect(await account.getBalanceSats()).toBe(100000n);
  });

  it("builds a signed payment with exact fee and change", async () => {
    const { wallet, account, utxos } = makeAccount([]);
    const signed = await account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
    });
    const requiredFee = BigInt(signed.rawHex.length / 2) * 10n;
    expect(signed.feeSats).toBeGreaterThanOrEqual(requiredFee);
    expect(signed.feeSats - requiredFee).toBeLessThan(100n);
    expect(signed.outputs).toHaveLength(2);
    expect(signed.outputs[1]!.valueSats).toBe(100000n - 40000n - signed.feeSats);
  });

  it("folds dust change into the fee instead of creating a dust output", async () => {
    const { wallet, account } = makeAccount([]);
    const signed = await account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.000975",
      utxos: [utxoFor(wallet, 100000n)],
    });
    expect(signed.outputs).toHaveLength(1);
    expect(signed.feeSats).toBe(2500n);
  });

  it("broadcasts once for a repeated idempotency key", async () => {
    let broadcasts = 0;
    const { wallet, account } = makeAccount([], () => { broadcasts++; });
    const options = {
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
      idempotencyKey: "payment-1",
    };
    const first = await account.send(options);
    const second = await account.send(options);
    expect(first.txid).toBe(second.txid);
    expect(broadcasts).toBe(1);
  });

  it("refuses to spend more than the supplied UTXOs", async () => {
    const { wallet, account } = makeAccount([]);
    await expect(account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "2",
      utxos: [utxoFor(wallet, 100000n)],
    })).rejects.toThrow(/insufficient funds/);
  });

  it("refuses dust payment amounts and amounts above MAX_MONEY", async () => {
    const { wallet, account } = makeAccount([]);
    await expect(account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.000005",
      utxos: [utxoFor(wallet, 100000n)],
    })).rejects.toThrow(/dust/);
    await expect(account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "3000000000",
      utxos: [utxoFor(wallet, 100000n)],
    })).rejects.toThrow(/MAX_MONEY/);
  });

  it("does not rebroadcast a failed send with the same idempotency key", async () => {
    let broadcasts = 0;
    const wallet = Wallet.fromMnemonic(mnemonic);
    const indexer = {
      getWallet: async () => ({ height: 1, addresses: {} }),
      broadcast: async () => {
        broadcasts++;
        throw new MazaTransportError("timeout");
      },
    } as unknown as MazaIndexer;
    const account = new WalletAccount({
      wallet,
      indexer,
      verifyUtxos: false,
      receivingAddressCount: 1,
      changeAddressCount: 1,
    });
    const options = {
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
      idempotencyKey: "failed-send-1",
    };
    const first = await account.send(options).catch((error) => error);
    const second = await account.send(options).catch((error) => error);
    expect(first).toBeInstanceOf(MazaBroadcastError);
    expect(second).toBe(first);
    expect(broadcasts).toBe(1);
  });

  it("rejects idempotency-key reuse with a different payment", async () => {
    let broadcasts = 0;
    const wallet = Wallet.fromMnemonic(mnemonic);
    const indexer = {
      getWallet: async () => ({ height: 1, addresses: {} }),
      broadcast: async (rawHex: string) => {
        broadcasts++;
        return { txid: txidOf(hexToBytes(rawHex)) };
      },
    } as unknown as MazaIndexer;
    const account = new WalletAccount({
      wallet,
      indexer,
      verifyUtxos: false,
      receivingAddressCount: 1,
      changeAddressCount: 1,
    });
    const base = {
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
      idempotencyKey: "same-payment",
    };
    await account.send(base);
    await expect(account.send({ ...base, amountMaza: "0.0005" }))
      .rejects.toThrow(/different payment/);
    expect(broadcasts).toBe(1);
  });

  it("broadcasts once for concurrent sends with the same key", async () => {
    let broadcasts = 0;
    const wallet = Wallet.fromMnemonic(mnemonic);
    const indexer = {
      getWallet: async () => ({ height: 1, addresses: {} }),
      broadcast: async (rawHex: string) => {
        broadcasts++;
        await new Promise((resolve) => setTimeout(resolve, 10));
        return { txid: txidOf(hexToBytes(rawHex)) };
      },
    } as unknown as MazaIndexer;
    const account = new WalletAccount({
      wallet,
      indexer,
      verifyUtxos: false,
      receivingAddressCount: 1,
      changeAddressCount: 1,
    });
    const options = {
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
      idempotencyKey: "concurrent-key",
    };
    const [first, second] = await Promise.all([
      account.send(options),
      account.send(options),
    ]);
    expect(first.txid).toBe(second.txid);
    expect(broadcasts).toBe(1);
  });

  it("refuses UTXOs whose address does not match the key path", async () => {
    const { wallet, account } = makeAccount([]);
    const foreign = Wallet.fromMnemonic(
      "legal winner thank year wave sausage worth useful legal winner thank yellow",
    );
    const badUtxo = { ...utxoFor(wallet, 100000n), address: foreign.getAddress(0, 0) };
    await expect(account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [badUtxo],
    })).rejects.toThrow(/does not match/);
  });

  it("converges for amounts whose DER signature length changes", async () => {
    for (const amountMaza of ["0.0005", "0.0006"]) {
      const { wallet, account } = makeAccount([]);
      const signed = await account.createTransaction({
        toAddress: wallet.getAddress(1, 0),
        amountMaza,
        utxos: [utxoFor(wallet, 100000n)],
      });
      expect(signed.feeSats).toBeGreaterThan(0n);
    }
  });

  it("does not reuse a pending UTXO for a different send", async () => {
    let broadcasts = 0;
    const { wallet, account } = makeAccount([], () => { broadcasts++; });
    const options = {
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
    };
    await account.send({ ...options, idempotencyKey: "first" });
    await expect(account.send({ ...options, idempotencyKey: "second" }))
      .rejects.toThrow(/no spendable/);
    expect(broadcasts).toBe(1);
  });

  it("verifies UTXO value and script against the raw transaction", async () => {
    const wallet = Wallet.fromMnemonic(mnemonic);
    const funding = wallet.signTransaction(
      [{
        txid: "ab".repeat(32),
        vout: 0,
        scriptPubKey: p2pkhScriptFromAddress(wallet.getAddress(1, 0)),
        valueSats: 100000n,
        keyIndex: 1,
        keyChain: 0,
      }],
      [{
        valueSats: 90000n,
        scriptPubKey: p2pkhScriptFromAddress(wallet.getAddress(0, 0)),
      }],
    );
    const indexer = {
      getWallet: async () => ({ height: 1, addresses: {} }),
      getTransaction: async () => ({ txid: funding.txid, hex: funding.rawHex }),
      broadcast: async (rawHex: string) => ({ txid: txidOf(hexToBytes(rawHex)) }),
    } as unknown as MazaIndexer;
    const utxo: WalletUtxo = {
      txid: funding.txid,
      vout: 0,
      valueSats: 90000n,
      address: wallet.getAddress(0, 0),
      keyIndex: 0,
      keyChain: 0,
    };
    const account = new WalletAccount({
      wallet,
      indexer,
      receivingAddressCount: 1,
      changeAddressCount: 1,
      verifyUtxos: true,
    });
    const signed = await account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxo],
    });
    expect(signed.txid).toBeDefined();

    const other = new WalletAccount({
      wallet,
      indexer,
      receivingAddressCount: 1,
      changeAddressCount: 1,
      verifyUtxos: true,
    });
    await expect(other.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [{ ...utxo, valueSats: 80000n }],
    })).rejects.toThrow(/does not match/);
  });

  it("rejects a change index outside the configured window", async () => {
    const { wallet, account } = makeAccount([]);
    await expect(account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
      changeKeyIndex: 20,
    })).rejects.toThrow(/change window/);
  });

  it("rejects fee rates below the network minimum", async () => {
    const { wallet, account } = makeAccount([]);
    await expect(account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
      feeRatePerK: 0n,
    })).rejects.toThrow(/minimum/);
    await expect(account.createTransaction({
      toAddress: wallet.getAddress(1, 0),
      amountMaza: "0.0004",
      utxos: [utxoFor(wallet, 100000n)],
      feeRatePerK: 1.5 as unknown as bigint,
    })).rejects.toThrow(/minimum/);
  });

  it("rejects truncated UTXO snapshots", async () => {
    const wallet = Wallet.fromMnemonic(mnemonic);
    const address = wallet.getAddress(0, 0);
    const indexer = {
      getWallet: async () => ({
        height: 1,
        addresses: {
          [address]: { balanceSats: 0n, utxos: [], txs: [], truncated: true },
        },
      }),
    } as unknown as MazaIndexer;
    const account = new WalletAccount({
      wallet,
      indexer,
      receivingAddressCount: 1,
      changeAddressCount: 0,
      verifyUtxos: false,
    });
    await expect(account.getUtxos()).rejects.toThrow(/truncated/);
  });
});
