import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { Wallet, buildMazaUri, parseMazaUri } from "../src/index.js";

const vectors = JSON.parse(
  readFileSync(new URL("../../spec/vectors.json", import.meta.url), "utf8"),
);

describe("maza: URIs", () => {
  it("builds a BIP21-shaped MAZA payment URI", () => {
    const uri = buildMazaUri(vectors.mainnet.addresses[0], {
      amountMaza: "1.25",
      message: "Hello MAZA",
    });
    expect(uri).toBe(`maza:${vectors.mainnet.addresses[0]}?amount=1.25000000&message=Hello%20MAZA`);
  });

  it("parses address, amount and message", () => {
    const parsed = parseMazaUri(
      `maza:${vectors.mainnet.addresses[0]}?amount=1.25000000&message=Hello%20MAZA`,
    );
    expect(parsed.address).toBe(vectors.mainnet.addresses[0]);
    expect(parsed.amountMaza).toBe("1.25000000");
    expect(parsed.message).toBe("Hello MAZA");
  });

  it("parses a bare address URI", () => {
    expect(parseMazaUri(`maza:${vectors.mainnet.addresses[0]}`).address)
      .toBe(vectors.mainnet.addresses[0]);
  });

  it("rejects signed, negative, malformed or foreign-address URIs", () => {
    expect(() => parseMazaUri(`maza:${vectors.mainnet.addresses[0]}?amount=-1`)).toThrow();
    expect(() => parseMazaUri(`maza:${vectors.mainnet.addresses[0]}?amount=1e2`)).toThrow();
    expect(() => parseMazaUri("maza:not-a-maza-address")).toThrow();
    expect(() => parseMazaUri(`bitcoin:${vectors.mainnet.addresses[0]}`)).toThrow();
  });

  it("round-trips a wallet address", () => {
    const wallet = Wallet.fromMnemonic(vectors.mnemonic);
    const uri = buildMazaUri(wallet.getAddress(0, 0), { amountMaza: "0.00000001" });
    expect(parseMazaUri(uri).amountMaza).toBe("0.00000001");
  });

  it("accepts the MAZA URI compatibility forms .5 and maza://", () => {
    const address = vectors.mainnet.addresses[0];
    expect(parseMazaUri(`maza://${address}?amount=.5`).amountMaza).toBe("0.50000000");
    expect(buildMazaUri(address, { amountMaza: ".5" }))
      .toBe(`maza:${address}?amount=0.50000000`);
  });
});
