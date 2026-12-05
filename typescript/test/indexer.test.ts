import { describe, expect, it } from "vitest";
import { MazaIndexer } from "../src/index.js";

function fakeFetch(responses: Array<{ status: number; body: unknown }>) {
  const calls: Array<{ url: string; method: string; body: unknown }> = [];
  const fetchImpl = async (url: string | URL | Request, init?: RequestInit): Promise<Response> => {
    calls.push({
      url: String(url),
      method: init?.method ?? "GET",
      body: init?.body ? JSON.parse(String(init.body)) : undefined,
    });
    const next = responses.shift();
    if (!next) throw new Error("no fake response left");
    return new Response(JSON.stringify(next.body), {
      status: next.status,
      headers: { "Content-Type": "application/json" },
    });
  };
  return { calls, fetchImpl: fetchImpl as typeof fetch };
}

describe("MazaIndexer", () => {
  it("reads health and address data", async () => {
    const { calls, fetchImpl } = fakeFetch([
      { status: 200, body: { ok: true, height: 123, chain: "main", txs_indexed: 9, crawler_progress_age_s: 0.1 } },
      {
        status: 200,
        body: {
          address: "MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE",
          balance_sats: 50000,
          tx_count: 1,
          truncated: false,
          txs: [],
        },
      },
    ]);
    const indexer = new MazaIndexer({ baseUrl: "https://idx.example/", fetch: fetchImpl });
    expect((await indexer.health()).height).toBe(123);
    const address = await indexer.getAddress("MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE");
    expect(calls[1]!.url).toBe("https://idx.example/api/v0/address/MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE");
    expect(address.balanceSats).toBe(50000n);
  });

  it("maps v1 UTXOs to bigint satoshis", async () => {
    const { fetchImpl } = fakeFetch([{
      status: 200,
      body: {
        address: "MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE",
        balance_sats: 100000,
        truncated: false,
        utxos: [{ txid: "ab".repeat(32), vout: 1, value_sats: 100000 }],
      },
    }]);
    const indexer = new MazaIndexer({ baseUrl: "https://idx.example", fetch: fetchImpl });
    const utxos = await indexer.getUtxos("MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE");
    expect(utxos[0]).toEqual({ txid: "ab".repeat(32), vout: 1, valueSats: 100000n });
  });

  it("preserves satoshi integers above JavaScript's safe-integer range", async () => {
    const raw = '{"address":"MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE","balance_sats":240000000000000000,"tx_count":0,"truncated":false,"txs":[]}';
    const fetchImpl = async () => new Response(raw, {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
    const indexer = new MazaIndexer({ baseUrl: "https://idx.example", fetch: fetchImpl as typeof fetch });
    const address = await indexer.getAddress("MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE");
    expect(address.balanceSats).toBe(240000000000000000n);
  });

  it("broadcasts once and never retries a spend", async () => {
    const { calls, fetchImpl } = fakeFetch([
      { status: 500, body: { error: "temporary" } },
    ]);
    const indexer = new MazaIndexer({ baseUrl: "https://idx.example", fetch: fetchImpl, retries: 3 });
    await expect(indexer.broadcast("01000000")).rejects.toThrow();
    expect(calls).toHaveLength(1);
    expect(calls[0]!.method).toBe("POST");
  });

  it("encodes path segments for address, tx, block, and proof routes", async () => {
    const { calls, fetchImpl } = fakeFetch([
      { status: 200, body: { address: "a", balance_sats: 0, tx_count: 0, truncated: false, txs: [] } },
      { status: 200, body: { txid: "t", height: 1, confirmations: 1, blockhash: null, size: 1, hex: "00", vin: [], vout: [] } },
      { status: 200, body: { height: 1, hash: "h", merkleroot: "m", ntx: 0, time: 1, difficulty: 1, txids_truncated: false, txids: [] } },
      { status: 200, body: { height: 1, blockhash: "h", txid: "t", merkleroot: "m", merkle: [], pos: 0 } },
    ]);
    const indexer = new MazaIndexer({ baseUrl: "https://idx.example", fetch: fetchImpl });
    await indexer.getAddress("a/b?c#d");
    await indexer.getTransaction("..");
    await indexer.getBlock("x/y");
    await indexer.getProof(1, "x/y");
    expect(calls[0]!.url).toBe("https://idx.example/api/v0/address/a%2Fb%3Fc%23d");
    expect(calls[1]!.url).toBe("https://idx.example/api/v0/tx/%2E%2E");
    expect(calls[2]!.url).toBe("https://idx.example/api/v0/block/x%2Fy");
    expect(calls[3]!.url).toBe("https://idx.example/api/v0/proof/1/x%2Fy");
  });
});
