// Run after `cd typescript && npm run build`.
// MAZAPAY_URL and MAZAPAY_TOKEN must point at a MazaPay server.
import { MazaPay } from "../typescript/dist/index.js";

const baseUrl = process.env.MAZAPAY_URL ?? "http://127.0.0.1:8443";
const token = process.env.MAZAPAY_TOKEN;

const pay = new MazaPay({ baseUrl, token });
const payment = await pay.payments.create({
  usdAmount: "25.00",
  reference: `example-${Date.now()}`,
});
console.log("payment", {
  id: payment.id,
  status: payment.status,
  usdAmount: payment.usdAmount,
  mazaAmount: payment.mazaAmount,
  address: payment.address,
});

const link = await pay.paymentLinks.create({
  usdAmount: "25.00",
  memo: "SDK example",
  idempotencyKey: `example-link-${Date.now()}`,
});
console.log("payment link", link.link.payUrl);
