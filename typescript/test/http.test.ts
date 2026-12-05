import { describe, expect, it } from "vitest";
import { MazaIndexer, MazaPay } from "../src/index.js";

describe("HttpClient base URL policy", () => {
  it("rejects non-loopback plaintext HTTP unless explicitly allowed", () => {
    expect(() => new MazaPay({ baseUrl: "http://pay.example" })).toThrow(/https/);
    expect(() => new MazaIndexer({ baseUrl: "http://indexer.example" })).toThrow(/https/);
    expect(() => new MazaPay({
      baseUrl: "http://pay.example",
      allowInsecureHttp: true,
    })).not.toThrow();
  });

  it("allows loopback HTTP for local development", () => {
    expect(() => new MazaPay({ baseUrl: "http://127.0.0.1:8443" })).not.toThrow();
  });
});
