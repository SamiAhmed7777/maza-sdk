import { describe, expect, it } from "vitest";
import { formatSatsToMaza, normalizeUsd, parseMazaToSats } from "../src/index.js";

describe("money", () => {
  it("parses decimal MAZA strings to integer satoshis", () => {
    expect(parseMazaToSats("1.25")).toBe(125_000_000n);
    expect(parseMazaToSats("0.00000001")).toBe(1n);
    expect(parseMazaToSats("0")).toBe(0n);
  });

  it("formats satoshis with exactly eight decimals", () => {
    expect(formatSatsToMaza(125_000_000n)).toBe("1.25000000");
    expect(formatSatsToMaza(1n)).toBe("0.00000001");
    expect(formatSatsToMaza(0n)).toBe("0.00000000");
  });

  it("rejects floats, exponents, negative values and excess precision", () => {
    for (const bad of ["-1", "1e-8", "1.234567891", "", "NaN", "Infinity", " 1.0"]) {
      expect(() => parseMazaToSats(bad)).toThrow();
    }
    expect(() => parseMazaToSats(1.25 as unknown as string)).toThrow(TypeError);
  });

  it("normalizes USD amounts without binary floating point", () => {
    expect(normalizeUsd("25")).toBe("25.00");
    expect(normalizeUsd("25.5")).toBe("25.50");
    expect(normalizeUsd("0.01")).toBe("0.01");
    for (const bad of ["0", "-1", "1.234", "NaN", "Infinity", "1e2"]) {
      expect(() => normalizeUsd(bad)).toThrow();
    }
  });
});
