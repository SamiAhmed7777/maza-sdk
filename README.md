# MAZA SDK

[PHP merchant client and WooCommerce checkout](php/README.md) use hosted MazaPay invoices.

TypeScript/JavaScript and Python SDKs for integrating **MAZA payments** and
**self-custodial MAZA wallets** into other software.

Status: **v0.1.0, built and tested locally; not yet published to npm or PyPI.**

## What is included

- **Payments SDK** — wraps a MazaPay server: create and fetch orders, list
  payments, create/list/deactivate payment links, start hosted checkout, and
  verify MazaPay bearer-authenticated webhooks.
- **Wallet SDK** — BIP39/BIP44 keys, MAZA addresses and WIFs, `maza:` URIs,
  legacy P2PKH transaction construction and signing, indexer reads, UTXO
  selection, fee calculation, and one-shot broadcast.
- **Two implementations** — TypeScript (`typescript/`) and Python (`python/`),
  sharing the same vectors and behavior.
- **No custody service** — the wallet signs locally. The indexer only sees
  addresses, UTXOs, transactions, and signed bytes.

## Repository layout

```text
typescript/   TypeScript source, tests, and npm package
python/       Python source, tests, and pyproject package
scripts/      reproducible documentation/example syntax checks
spec/         shared test vectors and real transaction fixtures
examples/     runnable payment and wallet examples
```

The core deliverable is `typescript/src` and `python/src/maza_sdk`; the
`examples/`, `spec/`, and verification material support it.

## Build and test

TypeScript:

```sh
cd typescript
npm install
npm test
npm run typecheck
npm run build
```

Python:

```sh
cd python
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
PYTHONPATH=src python -m unittest discover -s tests -v
```

Check the README snippets and JavaScript examples:

```sh
python3 scripts/check_readme.py
```

Both suites run offline. The transaction tests pin a raw transaction generated
by the existing Java MAZA wallet implementation, so the TypeScript and Python
signers must match it byte-for-byte.

## Payments quick start

TypeScript:

```ts
import { MazaPay } from "maza-sdk";

const pay = new MazaPay({
  baseUrl: process.env.MAZAPAY_URL!,       // e.g. https://pay.example.org
  token: process.env.MAZAPAY_TOKEN!,       // server-side only
});

const payment = await pay.payments.create({
  usdAmount: "25.00",
  reference: "order-123",
});

console.log(payment.id, payment.address, payment.mazaAmount, payment.status);

const link = await pay.paymentLinks.create({
  usdAmount: "25.00",
  memo: "Order 123",
  idempotencyKey: "order-123-link",
});
console.log(link.link.payUrl);
```

Python:

```python
import os
from maza_sdk import MazaPay

pay = MazaPay(
    base_url="https://pay.example.org",
    token=os.environ["MAZAPAY_TOKEN"],
)
payment = pay.payments.create(usd_amount="25.00", reference="order-123")
print(payment.id, payment.address, payment.maza_amount, payment.status)

link = pay.payment_links.create(
    usd_amount="25.00",
    memo="Order 123",
    idempotency_key="order-123-link",
)
print(link.link.pay_url)
```

### Webhook verification

MazaPay's current alert webhook sends `Authorization: Bearer <token>` and a
JSON body with `event: deposit_detected` or `deposit_confirmed`. The SDK checks
the token in constant time and parses the event:

```ts
const event = pay.webhooks.verify({
  payload: rawBody,
  headers: request.headers,
  token: process.env.MAZAPAY_WEBHOOK_TOKEN!,
});
if (event.event === "deposit_confirmed") {
  // Fulfil event.orderId once. Keep your own processed-event record.
}
```

```python
event = pay.webhooks.verify(
    payload=raw_body,
    headers=headers,
    token=os.environ["MAZAPAY_WEBHOOK_TOKEN"],
)
```

### Idempotency, honestly stated

- Payment **links** use MazaPay's server-side `idempotency_key`: repeating the
  key returns the same link. The SDK also binds keys to the request payload and
  rejects a replay that belongs to a different amount or memo.
- MazaPay's current `POST /orders` has no server idempotency key. The SDK's
  `idempotencyKey` for `payments.create` is **process-local only** and bound to
  the request payload. A failed request is also cached for that key because a
  timeout is ambiguous; use a new key after resolving the failure. For durable
  order dedupe, use your own database unique constraint on the order reference
  and add server-side idempotency to MazaPay.

## Wallet quick start

TypeScript:

```ts
import { MazaIndexer, Wallet, WalletAccount } from "maza-sdk";

const { wallet, mnemonic } = Wallet.create();
// Show the mnemonic once and make the user back it up offline.

const indexer = new MazaIndexer({ baseUrl: process.env.MAZA_INDEXER_URL! });
const account = new WalletAccount({ wallet, indexer });

console.log(wallet.getAddress(0, 0));
console.log(await account.getBalanceSats());

const signed = await account.send({
  toAddress: wallet.getAddress(1, 0), // example: your own second address
  amountMaza: "1.25",
  idempotencyKey: "example-payment-1",
});
console.log(signed.txid, signed.rawHex, signed.feeSats);
```

Python:

```python
import os
from maza_sdk import MazaIndexer, Wallet, WalletAccount

wallet, mnemonic = Wallet.create()
indexer = MazaIndexer(base_url=os.environ["MAZA_INDEXER_URL"])
account = WalletAccount(wallet=wallet, indexer=indexer)

print(wallet.get_address(0, 0))
print(account.get_balance_sats())

signed = account.send(
    to_address=wallet.get_address(1, 0),  # example: your own second address
    amount_maza="1.25",
    idempotency_key="example-payment-1",
)
print(signed.txid, signed.raw_hex, signed.fee_sats)
```

`WalletAccount.send(...)` combines create + broadcast and accepts a
process-local `idempotencyKey` / `idempotency_key`. A transport failure raises
`MazaBroadcastError` with the signed `txid` and `rawHex`; reconcile by txid
before doing anything else.

## Wallet details

- Default derivation: `m/44'/13'/<account>'/<chain>/<index>` (BIP44, SLIP-44
  coin type 13).
- Optional `derivation: "mazacore"` / `derivation="mazacore"` uses the legacy
  desktop-wallet path `m/0'/0'/<index>`.
- Account, chain and address index must be integers from 0 to 2,147,483,647
  (the BIP32 high bit is reserved for hardening). The legacy path continues
  to ignore valid account and chain values. Invalid components, including
  numeric strings and booleans, are rejected rather than coerced.
- Mainnet: P2PKH version 50, P2SH version 9, WIF version 224, bech32 HRP
  `maza`. Testnet: 88, 188, 239, `tmaza`.
- Transactions are legacy version-1 P2PKH with `SIGHASH_ALL`, RFC6979
  deterministic nonces, low-S signatures, and a final sequence/locktime.
- Fee policy mirrors MazaCore's cold-start fallback: 10,000 sat/kB, 1,000
  sat/kB floor, 0.1 MAZA cap. Change below 546 satoshis is folded into the fee.
  The fee may overpay by a few satoshis rather than oscillate on DER signature
  length.
- UTXO selection is largest-first. Spend only from addresses the wallet owns;
  the SDK verifies the address/key-path match and, by default, the UTXO's
  value and script against its raw transaction before signing. Verification
  needs the indexer's `/api/v0/tx/<txid>` route and one GET per selected UTXO
  (cached per account); an unconfirmed or unindexed funding transaction fails
  closed. Set `verifyUtxos: false` / `verify_utxos=False` only when the
  indexer is already trusted for that data.
- Creating a transaction reserves its input outpoints as pending spends, and
  sends are serialized per account, so a second transaction cannot reuse the
  same UTXO. Reservations are in-memory and per `WalletAccount` instance; a
  restart or a second instance over the same seed does not share them. Use
  `await clearPendingSpends()` (TypeScript) / `clear_pending_spends()` (Python)
  only after confirming a pending transaction was abandoned; it waits for
  in-flight operations.
- `send` never retries a broadcast. Repeating the same idempotency key returns
  the same signed transaction in this process.
- UTXO discovery scans the configured address window (20 receive + 20 change
  addresses by default). Increase `receivingAddressCount` /
  `changeAddressCount` (Python: `receiving_address_count` /
  `change_address_count`) if the wallet has used more addresses.

## API surface

TypeScript exports:

- `MazaPay`, `MazaIndexer`
- `Wallet`, `WalletAccount`
- `MAINNET`, `TESTNET`, `networkById`
- `parseMazaToSats`, `formatSatsToMaza`, `normalizeUsd`
- `buildMazaUri`, `parseMazaUri`
- address helpers, `signTransaction`, `parseTransaction`,
  `verifyInputSignature`, `txidOf`, `estimateFeeSats`
- typed errors: `MazaValidationError`, `MazaApiError`, `MazaAuthError`,
  `MazaRateLimitError`, `MazaTransportError`, `MazaBroadcastError`,
  `MazaWebhookVerificationError`

Python exports the same concepts with snake_case names:

- `MazaPay`, `MazaIndexer`, `Wallet`, `WalletAccount`
- `MAINNET`, `TESTNET`, `network_by_id`
- `parse_maza_to_sats`, `format_sats_to_maza`, `normalize_usd`
- `build_maza_uri`, `parse_maza_uri`
- `sign_transaction`, `parse_transaction`, `verify_input_signature`,
  `txid_of`, `estimate_fee_sats`
- the same error classes

## Security notes

- Keep the MazaPay API token on your server. Never ship it in browser or
  mobile code. The SDK only attaches it to endpoints that require
  authentication; public order/checkout and indexer reads do not carry it.
  Python refuses redirects by default; when redirects are enabled, the
  Authorization header is stripped on cross-origin redirects.
- Non-loopback `http://` base URLs are rejected by default. Use HTTPS, or pass
  `allowInsecureHttp` / `allow_insecure_http` only for a trusted private
  network.
- MazaPay's order create/status routes are intentionally public. Anyone who
  knows an order id can read its status, amount, address, and txid, so do not
  put secrets in order references and keep ids unguessable.
- The wallet verifies that each UTXO's address matches its derivation path and,
  by default, that its value and script match the raw transaction before
  signing. Sends are serialized per account and pending outpoints are reserved,
  so concurrent calls cannot double-spend the same UTXOs. Idempotency keys are
  bound to the request payload; a failed broadcast is cached as the same error,
  while a pre-broadcast validation failure can be retried after fixing the
  request.
- Values cross SDK boundaries as integer satoshis or eight-decimal strings;
  binary floats are not used for money. TypeScript's JSON parser preserves
  oversized numeric fields exactly and converts them to `bigint` at the money
  boundary, because MazaCore's MAX_MONEY is larger than JavaScript's
  safe-integer range.
- The wallet refuses non-P2PKH inputs, duplicate inputs, output totals above
  MAX_MONEY, and payment outputs below the 546-sat P2PKH dust threshold.
- Idempotency keys are bound to the request payload. Reusing a key for a
  different payment raises instead of returning an unrelated result. A failed
  broadcast is cached as the same error, so retrying that key cannot submit a
  second transaction.
- Keep mnemonics and private keys out of logs. `Wallet.getPrivateKey` and
  `getWif` are explicit escape hatches; prefer `signTransaction`.
- The indexer is untrusted for balances unless you also verify proofs. The
  SDK exposes `getProof`; a future release should verify Merkle proofs against
  independently sourced headers.
- A broadcast timeout is **not** proof of failure. Reconcile by txid before
  resubmitting.
- These SDKs have not had a third-party security audit. Start with small
  amounts and test against testnet or a mock MazaPay server.

## License

MIT.
