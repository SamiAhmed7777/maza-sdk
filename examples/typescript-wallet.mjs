// Run after `cd typescript && npm run build`.
// Set MAZA_INDEXER_URL. Sends only when MAZA_SEND_TO and MAZA_SEND_AMOUNT are set.
import { MazaIndexer, Wallet, WalletAccount } from "../typescript/dist/index.js";

const { wallet, mnemonic } = Wallet.create();
console.log("first address", wallet.getAddress(0, 0));
if (process.env.MAZA_SHOW_MNEMONIC === "1") {
  console.log("Back up this mnemonic offline before funding the wallet:");
  console.log(mnemonic);
}

const indexer = new MazaIndexer({
  baseUrl: process.env.MAZA_INDEXER_URL ?? "http://127.0.0.1:18711",
});
const account = new WalletAccount({ wallet, indexer });
console.log("balance (sats)", (await account.getBalanceSats()).toString());

const to = process.env.MAZA_SEND_TO;
const amountMaza = process.env.MAZA_SEND_AMOUNT;
if (to && amountMaza) {
  const signed = await account.createTransaction({ toAddress: to, amountMaza });
  console.log("signed", { txid: signed.txid, feeSats: signed.feeSats.toString() });
  const result = await indexer.broadcast(signed.rawHex);
  console.log("broadcast", result.txid);
}
