import { HttpClient, type HttpClientOptions } from "./http.js";
import { MazaValidationError } from "./errors.js";
import { encodePathSegment } from "./paths.js";

export interface IndexerOptions extends Omit<HttpClientOptions, "token"> {}

export interface Health {
  ok: boolean;
  height: number;
  chain: string;
  txsIndexed: number;
  crawlerProgressAgeS: number | null;
}

export interface AddressHistoryEntry {
  txid: string;
  height: number;
  time: number;
  valueSats: bigint;
  direction: "in" | "out";
}

export interface AddressSummary {
  address: string;
  balanceSats: bigint;
  txCount: number;
  truncated: boolean;
  txs: AddressHistoryEntry[];
}

export interface Utxo {
  txid: string;
  vout: number;
  valueSats: bigint;
  height?: number;
}

export interface WalletAddressSnapshot {
  balanceSats: bigint;
  utxos: Utxo[];
  txs: AddressHistoryEntry[];
  truncated: boolean;
}

export interface WalletSnapshot {
  height: number;
  addresses: Record<string, WalletAddressSnapshot>;
}

export interface TransactionInfo {
  txid: string;
  height: number;
  confirmations: number;
  blockhash: string | null;
  size: number;
  hex: string;
  vin: unknown[];
  vout: unknown[];
}

export interface BlockInfo {
  height: number;
  hash: string;
  merkleroot: string;
  ntx: number;
  time: number;
  difficulty: number;
  txidsTruncated: boolean;
  txids: string[];
}

export interface MerkleProof {
  height: number;
  blockhash: string;
  txid: string;
  merkleroot: string;
  merkle: string[];
  pos: number;
}

export interface SearchResult {
  type: "address" | "tx" | "block" | "unknown";
  query: string;
}

export interface IndexerStats {
  height: number;
  totalTxs: number;
  addressCount: number;
}

function mapUtxo(raw: { txid: string; vout: number; value_sats: number; height?: number }): Utxo {
  const utxo: Utxo = {
    txid: String(raw.txid),
    vout: Number(raw.vout),
    valueSats: BigInt(raw.value_sats),
  };
  if (raw.height !== undefined) utxo.height = Number(raw.height);
  return utxo;
}

function mapHistory(raw: {
  txid: string;
  height: number;
  time: number;
  value_sats: number;
  direction: "in" | "out";
}): AddressHistoryEntry {
  return {
    txid: String(raw.txid),
    height: Number(raw.height),
    time: Number(raw.time),
    valueSats: BigInt(raw.value_sats),
    direction: raw.direction,
  };
}

export class MazaIndexer {
  private readonly http: HttpClient;

  constructor(options: IndexerOptions) {
    this.http = new HttpClient(options);
  }

  async health(): Promise<Health> {
    const raw = await this.http.request<{
      ok: boolean;
      height: number;
      chain: string;
      txs_indexed: number;
      crawler_progress_age_s: number | null;
    }>("/health");
    return {
      ok: Boolean(raw.ok),
      height: Number(raw.height),
      chain: String(raw.chain),
      txsIndexed: Number(raw.txs_indexed),
      crawlerProgressAgeS: raw.crawler_progress_age_s === null
        ? null
        : Number(raw.crawler_progress_age_s),
    };
  }

  async getAddress(address: string): Promise<AddressSummary> {
    const raw = await this.http.request<{
      address: string;
      balance_sats: number;
      tx_count: number;
      truncated: boolean;
      txs: Array<{
        txid: string;
        height: number;
        time: number;
        value_sats: number;
        direction: "in" | "out";
      }>;
    }>(`/api/v0/address/${encodePathSegment(address)}`);
    return {
      address: String(raw.address),
      balanceSats: BigInt(raw.balance_sats),
      txCount: Number(raw.tx_count),
      truncated: Boolean(raw.truncated),
      txs: (raw.txs ?? []).map(mapHistory),
    };
  }

  async getUtxos(address: string): Promise<Utxo[]> {
    const raw = await this.http.request<{
      address: string;
      balance_sats: number;
      truncated: boolean;
      utxos: Array<{ txid: string; vout: number; value_sats: number }>;
    }>(`/api/v1/utxos/${encodePathSegment(address)}`);
    return (raw.utxos ?? []).map(mapUtxo);
  }

  async getWallet(addresses: string[]): Promise<WalletSnapshot> {
    if (!addresses.length || addresses.length > 100) {
      throw new MazaValidationError("getWallet requires 1..100 addresses");
    }
    const raw = await this.http.request<{
      height: number;
      addresses: Record<string, {
        balance_sats: number;
        utxos: Array<{ txid: string; vout: number; value_sats: number; height?: number }>;
        txs: Array<{
          txid: string;
          height: number;
          time: number;
          value_sats: number;
          direction: "in" | "out";
        }>;
        truncated: boolean;
      }>;
    }>("/api/v1/wallet", { method: "POST", body: { addresses } });
    const mapped: Record<string, WalletAddressSnapshot> = {};
    for (const [address, snapshot] of Object.entries(raw.addresses ?? {})) {
      mapped[address] = {
        balanceSats: BigInt(snapshot.balance_sats),
        utxos: (snapshot.utxos ?? []).map(mapUtxo),
        txs: (snapshot.txs ?? []).map(mapHistory),
        truncated: Boolean(snapshot.truncated),
      };
    }
    return { height: Number(raw.height), addresses: mapped };
  }

  async getTransaction(txid: string): Promise<TransactionInfo> {
    return this.http.request<TransactionInfo>(`/api/v0/tx/${encodePathSegment(txid)}`);
  }

  async getBlock(heightOrHash: number | string): Promise<BlockInfo> {
    const raw = await this.http.request<{
      height: number;
      hash: string;
      merkleroot: string;
      ntx: number;
      time: number;
      difficulty: number;
      txids_truncated: boolean;
      txids: string[];
    }>(`/api/v0/block/${encodePathSegment(String(heightOrHash))}`);
    return {
      height: Number(raw.height),
      hash: String(raw.hash),
      merkleroot: String(raw.merkleroot),
      ntx: Number(raw.ntx),
      time: Number(raw.time),
      difficulty: Number(raw.difficulty),
      txidsTruncated: Boolean(raw.txids_truncated),
      txids: raw.txids ?? [],
    };
  }

  async getProof(height: number, txid: string): Promise<MerkleProof> {
    return this.http.request<MerkleProof>(
      `/api/v0/proof/${encodePathSegment(String(height))}/${encodePathSegment(txid)}`,
    );
  }

  async search(query: string): Promise<SearchResult> {
    return this.http.request<SearchResult>(`/api/v0/search?q=${encodeURIComponent(query)}`);
  }

  async getStats(): Promise<IndexerStats> {
    const raw = await this.http.request<{
      height: number;
      total_txs: number;
      address_count: number;
    }>("/api/v0/stats");
    return {
      height: Number(raw.height),
      totalTxs: Number(raw.total_txs),
      addressCount: Number(raw.address_count),
    };
  }

  async broadcast(rawHex: string): Promise<{ txid: string }> {
    if (!/^[0-9a-fA-F]+$/.test(rawHex) || rawHex.length % 2 !== 0) {
      throw new MazaValidationError("raw transaction must be hex");
    }
    const raw = await this.http.request<{ txid: string }>("/api/v1/broadcast", {
      method: "POST",
      body: { hex: rawHex },
    });
    return { txid: String(raw.txid) };
  }

  qrUrl(address: string, amountMaza?: string): string {
    const base = `${this.http.baseUrl}/api/v1/qr/${encodePathSegment(address)}`;
    return amountMaza === undefined ? base : `${base}?amount=${encodeURIComponent(amountMaza)}`;
  }
}
