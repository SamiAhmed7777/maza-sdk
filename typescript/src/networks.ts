import { MazaValidationError } from "./errors.js";

export interface MazaNetwork {
  readonly id: "main" | "test";
  readonly pubkeyVersion: number;
  readonly scriptVersion: number;
  readonly wifVersion: number;
  readonly bech32Hrp: string;
  readonly coinType: number;
}

export const MAINNET: MazaNetwork = Object.freeze({
  id: "main",
  pubkeyVersion: 50,
  scriptVersion: 9,
  wifVersion: 224,
  bech32Hrp: "maza",
  coinType: 13,
});

export const TESTNET: MazaNetwork = Object.freeze({
  id: "test",
  pubkeyVersion: 88,
  scriptVersion: 188,
  wifVersion: 239,
  bech32Hrp: "tmaza",
  coinType: 13,
});

export function networkById(id: string): MazaNetwork {
  if (id === MAINNET.id) return MAINNET;
  if (id === TESTNET.id) return TESTNET;
  throw new MazaValidationError(`unknown MAZA network: ${id}`);
}
