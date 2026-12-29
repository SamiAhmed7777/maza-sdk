import { HDKey } from "@scure/bip32";
import {
  generateMnemonic,
  mnemonicToSeedSync,
  validateMnemonic,
} from "@scure/bip39";
import { wordlist } from "@scure/bip39/wordlists/english.js";
import { MazaBroadcastError, MazaValidationError } from "./errors.js";
import { addressFromPublicKey, p2pkhScriptFromAddress, wifFromPrivateKey } from "./address.js";
import { MAINNET, type MazaNetwork } from "./networks.js";
import {
  DUST_THRESHOLD_SATS,
  MAX_FEE_SATS,
  MAX_MONEY_SATS,
  MIN_FEE_RATE_PER_K,
  bytesToHex,
  estimateFeeSats,
  estimateTransactionSize,
  parseTransaction,
  signTransaction as signRawTransaction,
  type SignedTransaction,
  type TxInput,
  type TxOutput,
} from "./tx.js";
import type { MazaIndexer, Utxo } from "./indexer.js";
import { parseMazaToSats } from "./money.js";

const MAX_BIP32_INDEX = 0x7fffffff;

function validatePathIndex(value: number, name: string): void {
  // BIP32 reserves the high bit for hardening.
  if (!Number.isInteger(value) || value < 0 || value > MAX_BIP32_INDEX) {
    throw new MazaValidationError(`${name} must be an integer from 0 to ${MAX_BIP32_INDEX}`);
  }
}

export type DerivationScheme = "bip44" | "mazacore";

export interface WalletOptions {
  network?: MazaNetwork;
  account?: number;
  derivation?: DerivationScheme;
  passphrase?: string;
}

export interface WalletAccountOptions {
  wallet: Wallet;
  indexer: MazaIndexer;
  receivingAddressCount?: number;
  changeAddressCount?: number;
  /** Verify each spent UTXO against its raw transaction before signing. */
  verifyUtxos?: boolean;
}

export interface WalletUtxo extends Utxo {
  address: string;
  keyIndex: number;
  keyChain: number;
}

export interface CreateTransactionOptions {
  toAddress: string;
  amountMaza: string;
  feeRatePerK?: bigint;
  utxos?: WalletUtxo[];
  changeKeyIndex?: number;
}

export interface SendOptions extends CreateTransactionOptions {
  idempotencyKey?: string;
}

export class Wallet {
  readonly network: MazaNetwork;
  readonly account: number;
  readonly derivation: DerivationScheme;
  private readonly root: HDKey;

  private constructor(root: HDKey, network: MazaNetwork, account: number, derivation: DerivationScheme) {
    this.root = root;
    this.network = network;
    this.account = account;
    this.derivation = derivation;
  }

  static create(options: WalletOptions = {}): { wallet: Wallet; mnemonic: string } {
    const mnemonic = generateMnemonic(wordlist, 128);
    return { wallet: Wallet.fromMnemonic(mnemonic, options), mnemonic };
  }

  static fromMnemonic(mnemonic: string, options: WalletOptions = {}): Wallet {
    if (!validateMnemonic(mnemonic, wordlist)) {
      throw new MazaValidationError("invalid BIP39 mnemonic");
    }
    const seed = mnemonicToSeedSync(mnemonic, options.passphrase ?? "");
    return Wallet.fromSeed(seed, options);
  }

  static fromSeed(seed: Uint8Array, options: WalletOptions = {}): Wallet {
    if (!(seed instanceof Uint8Array) || seed.length < 16 || seed.length > 64) {
      throw new MazaValidationError("seed must be 16..64 bytes");
    }
    const network = options.network ?? MAINNET;
    const account = options.account === undefined ? 0 : options.account;
    validatePathIndex(account, "account");
    const derivation = options.derivation === undefined ? "bip44" : options.derivation;
    if (derivation !== "bip44" && derivation !== "mazacore") {
      throw new MazaValidationError("unknown derivation scheme");
    }
    return new Wallet(HDKey.fromMasterSeed(seed), network, account, derivation);
  }

  private nodeAt(keyChain: number, keyIndex: number): HDKey {
    validatePathIndex(this.account, "account");
    validatePathIndex(keyIndex, "key index");
    validatePathIndex(keyChain, "key chain");
    if (this.derivation === "mazacore") {
      return this.root.derive(`m/0'/0'/${keyIndex}`);
    }
    if (this.derivation !== "bip44") {
      throw new MazaValidationError("unknown derivation scheme");
    }
    validatePathIndex(this.network.coinType, "coin type");
    return this.root.derive(
      `m/44'/${this.network.coinType}'/${this.account}'/${keyChain}/${keyIndex}`,
    );
  }

  getPrivateKey(keyIndex = 0, keyChain = 0): Uint8Array {
    const key = this.nodeAt(keyChain, keyIndex).privateKey;
    if (!key) throw new MazaValidationError("private key unavailable");
    return key;
  }

  getPublicKey(keyIndex = 0, keyChain = 0): Uint8Array {
    const key = this.nodeAt(keyChain, keyIndex).publicKey;
    if (!key) throw new MazaValidationError("public key unavailable");
    return key;
  }

  getAddress(keyIndex = 0, keyChain = 0): string {
    return addressFromPublicKey(this.getPublicKey(keyIndex, keyChain), this.network);
  }

  getWif(keyIndex = 0, keyChain = 0): string {
    return wifFromPrivateKey(this.getPrivateKey(keyIndex, keyChain), this.network, true);
  }

  getReceivingAddresses(count = 20): string[] {
    if (!Number.isInteger(count) || count < 0 || count > MAX_BIP32_INDEX + 1) {
      throw new MazaValidationError(`count must be an integer from 0 to ${MAX_BIP32_INDEX + 1}`);
    }
    return Array.from({ length: count }, (_, index) => this.getAddress(index, 0));
  }

  signTransaction(inputs: TxInput[], outputs: TxOutput[]): SignedTransaction {
    return signRawTransaction({ inputs, outputs }, (input, index) => {
      const keyIndex = input.keyIndex ?? index;
      const keyChain = input.keyChain ?? 0;
      return {
        privateKey: this.getPrivateKey(keyIndex, keyChain),
        publicKey: this.getPublicKey(keyIndex, keyChain),
      };
    });
  }
}

export class WalletAccount {
  readonly wallet: Wallet;
  readonly indexer: MazaIndexer;
  readonly receivingAddressCount: number;
  readonly changeAddressCount: number;
  readonly verifyUtxos: boolean;
  private readonly sendCache = new Map<
    string,
    { fingerprint: string; promise: Promise<SignedTransaction> }
  >();
  private sendQueue: Promise<unknown> = Promise.resolve();
  private createQueue: Promise<unknown> = Promise.resolve();
  private readonly pendingOutpoints = new Set<string>();
  private readonly verifiedOutpoints = new Set<string>();

  constructor(options: WalletAccountOptions) {
    this.wallet = options.wallet;
    this.indexer = options.indexer;
    this.receivingAddressCount = options.receivingAddressCount ?? 20;
    this.changeAddressCount = options.changeAddressCount ?? 20;
    for (const [name, count] of [
      ["receivingAddressCount", this.receivingAddressCount],
      ["changeAddressCount", this.changeAddressCount],
    ] as const) {
      if (!Number.isInteger(count) || count < 0 || count > 10_000) {
        throw new MazaValidationError(`${name} must be an integer from 0 to 10000`);
      }
    }
    this.verifyUtxos = options.verifyUtxos ?? true;
  }

  private outpointKey(txid: string, vout: number): string {
    return `${txid.toLowerCase()}:${vout}`;
  }

  clearPendingSpends(): Promise<void> {
    const request = (async () => {
      await this.createQueue;
      await this.sendQueue;
      this.pendingOutpoints.clear();
      this.verifiedOutpoints.clear();
    })();
    return request;
  }

  private addressMap(): Map<string, { keyIndex: number; keyChain: number }> {
    const map = new Map<string, { keyIndex: number; keyChain: number }>();
    for (let index = 0; index < this.receivingAddressCount; index++) {
      map.set(this.wallet.getAddress(index, 0), { keyIndex: index, keyChain: 0 });
    }
    for (let index = 0; index < this.changeAddressCount; index++) {
      map.set(this.wallet.getAddress(index, 1), { keyIndex: index, keyChain: 1 });
    }
    return map;
  }

  async getUtxos(): Promise<WalletUtxo[]> {
    const addresses = [...this.addressMap().keys()];
    const keyByAddress = this.addressMap();
    const utxos: WalletUtxo[] = [];
    for (let offset = 0; offset < addresses.length; offset += 100) {
      const batch = addresses.slice(offset, offset + 100);
      const snapshot = await this.indexer.getWallet(batch);
      for (const address of batch) {
        const key = keyByAddress.get(address)!;
        const snapshotForAddress = snapshot.addresses[address];
        if (snapshotForAddress?.truncated) {
          throw new MazaValidationError(
            "indexer returned a truncated UTXO set; narrow the address window",
          );
        }
        for (const utxo of snapshotForAddress?.utxos ?? []) {
          utxos.push({ ...utxo, address, keyIndex: key.keyIndex, keyChain: key.keyChain });
        }
      }
    }
    return utxos.filter(
      (utxo) => !this.pendingOutpoints.has(this.outpointKey(utxo.txid, utxo.vout)),
    );
  }

  async getBalanceSats(): Promise<bigint> {
    const utxos = await this.getUtxos();
    return utxos.reduce((sum, utxo) => sum + utxo.valueSats, 0n);
  }

  private selectUtxos(utxos: WalletUtxo[], target: bigint): WalletUtxo[] {
    const sorted = [...utxos].sort((a, b) => {
      if (a.valueSats === b.valueSats) return 0;
      return a.valueSats > b.valueSats ? -1 : 1;
    });
    const selected: WalletUtxo[] = [];
    let total = 0n;
    for (const utxo of sorted) {
      selected.push(utxo);
      total += utxo.valueSats;
      if (total >= target) return selected;
    }
    throw new MazaValidationError("insufficient funds");
  }

  async createTransaction(options: CreateTransactionOptions): Promise<SignedTransaction> {
    const request = this.createQueue.then(() => this.createTransactionLocked(options));
    this.createQueue = request.catch(() => undefined);
    return request;
  }

  private async createTransactionLocked(
    options: CreateTransactionOptions,
  ): Promise<SignedTransaction> {
    const amountSats = parseMazaToSats(options.amountMaza);
    if (amountSats <= 0n) throw new MazaValidationError("amount must be greater than zero");
    if (amountSats < DUST_THRESHOLD_SATS) {
      throw new MazaValidationError("amount is below the P2PKH dust threshold");
    }
    if (amountSats > MAX_MONEY_SATS) {
      throw new MazaValidationError("amount exceeds MAX_MONEY");
    }
    const feeRate = options.feeRatePerK ?? 10_000n;
    if (typeof feeRate !== "bigint" || feeRate < MIN_FEE_RATE_PER_K) {
      throw new MazaValidationError("fee rate is below the network minimum");
    }
    const changeKeyIndex = options.changeKeyIndex === undefined ? 0 : options.changeKeyIndex;
    if (
      !Number.isInteger(changeKeyIndex) ||
      changeKeyIndex < 0 ||
      changeKeyIndex >= this.changeAddressCount
    ) {
      throw new MazaValidationError("change key index is outside the change window");
    }
    const available = (options.utxos ?? await this.getUtxos()).filter((utxo) => {
      validatePathIndex(utxo.keyIndex, "key index");
      validatePathIndex(utxo.keyChain, "key chain");
      return !this.pendingOutpoints.has(this.outpointKey(utxo.txid, utxo.vout));
    });
    if (!available.length) throw new MazaValidationError("no spendable UTXOs");

    let feeGuess = estimateFeeSats(estimateTransactionSize(1, 2), feeRate);
    for (let attempt = 0; attempt < 10; attempt++) {
      const selected = this.selectUtxos(available, amountSats + feeGuess);
      const total = selected.reduce((sum, utxo) => sum + utxo.valueSats, 0n);
      for (const utxo of selected) {
        if (this.wallet.getAddress(utxo.keyIndex, utxo.keyChain) !== utxo.address) {
          throw new MazaValidationError("UTXO address does not match its key path");
        }
        if (this.verifyUtxos) await this.verifyUtxo(utxo);
      }
      const changeAddress = this.wallet.getAddress(changeKeyIndex, 1);
      const paymentScript = p2pkhScriptFromAddress(options.toAddress, this.wallet.network);
      const changeScript = p2pkhScriptFromAddress(changeAddress, this.wallet.network);
      let change = total - amountSats - feeGuess;
      const outputs: TxOutput[] = [{ valueSats: amountSats, scriptPubKey: paymentScript }];
      if (change >= DUST_THRESHOLD_SATS) {
        outputs.push({ valueSats: change, scriptPubKey: changeScript });
      } else {
        change = 0n;
      }
      const inputs: TxInput[] = selected.map((utxo) => ({
        txid: utxo.txid,
        vout: utxo.vout,
        scriptPubKey: p2pkhScriptFromAddress(utxo.address, this.wallet.network),
        valueSats: utxo.valueSats,
        keyIndex: utxo.keyIndex,
        keyChain: utxo.keyChain,
      }));
      const signed = this.wallet.signTransaction(inputs, outputs);
      const requiredFee = estimateFeeSats(BigInt(signed.rawHex.length / 2), feeRate);
      const effectiveFee = total - amountSats - change;
      if (effectiveFee > MAX_FEE_SATS) {
        throw new MazaValidationError("fee exceeds MazaCore maximum");
      }
      if (effectiveFee >= requiredFee) {
        for (const input of signed.inputs) {
          this.pendingOutpoints.add(this.outpointKey(input.txid, input.vout));
        }
        return signed;
      }
      feeGuess = requiredFee;
    }
    throw new MazaValidationError("fee calculation did not converge");
  }

  private async verifyUtxo(utxo: WalletUtxo): Promise<void> {
    const key = this.outpointKey(utxo.txid, utxo.vout);
    if (this.verifiedOutpoints.has(key)) return;
    let transaction;
    try {
      transaction = await this.indexer.getTransaction(utxo.txid);
    } catch (error) {
      throw new MazaValidationError(
        `could not verify UTXO ${utxo.txid}:${utxo.vout}`,
        { cause: error },
      );
    }
    const parsed = parseTransaction(transaction.hex);
    if (parsed.txid.toLowerCase() !== utxo.txid.toLowerCase()) {
      throw new MazaValidationError("UTXO txid does not match its raw transaction");
    }
    const output = parsed.outputs[utxo.vout];
    if (!output) throw new MazaValidationError("UTXO vout is out of range");
    const expectedScript = p2pkhScriptFromAddress(utxo.address, this.wallet.network);
    if (
      output.valueSats !== utxo.valueSats ||
      bytesToHex(output.scriptPubKey) !== bytesToHex(expectedScript)
    ) {
      throw new MazaValidationError("UTXO value or script does not match its raw transaction");
    }
    this.verifiedOutpoints.add(key);
  }

  private sendFingerprint(options: SendOptions): string {
      return JSON.stringify({
        toAddress: options.toAddress,
        amountMaza: options.amountMaza,
        feeRatePerK: (options.feeRatePerK ?? 10_000n).toString(),
        changeKeyIndex: options.changeKeyIndex === undefined ? 0 : options.changeKeyIndex,
        utxos: options.utxos?.map((utxo) => ({
          txid: utxo.txid,
          vout: utxo.vout,
          valueSats: utxo.valueSats.toString(),
          address: utxo.address,
          keyIndex: utxo.keyIndex,
          keyChain: utxo.keyChain,
        })) ?? null,
      });
    }

    private async performSend(options: SendOptions): Promise<SignedTransaction> {
    const signed = await this.createTransaction(options);
    try {
      const result = await this.indexer.broadcast(signed.rawHex);
      if (result.txid !== signed.txid) {
        throw new MazaBroadcastError(signed.txid, signed.rawHex, {
          cause: new Error(`indexer returned ${result.txid}`),
        });
      }
      return signed;
    } catch (error) {
      if (error instanceof MazaBroadcastError) throw error;
      throw new MazaBroadcastError(signed.txid, signed.rawHex, { cause: error });
    }
  }

  async send(options: SendOptions): Promise<SignedTransaction> {
    const fingerprint = this.sendFingerprint(options);
    if (options.idempotencyKey) {
      const cached = this.sendCache.get(options.idempotencyKey);
      if (cached) {
        if (cached.fingerprint !== fingerprint) {
          throw new MazaValidationError(
            "idempotency key was already used for a different payment",
          );
        }
        return cached.promise;
      }
    }
    const request = this.sendQueue.then(() => this.performSend(options));
    this.sendQueue = request.catch(() => undefined);
    if (options.idempotencyKey) {
      const key = options.idempotencyKey;
      this.sendCache.set(key, { fingerprint, promise: request });
      request.catch((error) => {
        if (!(error instanceof MazaBroadcastError)) {
          const cached = this.sendCache.get(key);
          if (cached?.promise === request) this.sendCache.delete(key);
        }
      });
    }
    return request;
  }
}
