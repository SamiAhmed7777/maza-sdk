# MazaPay merchant checkout

Use PHP 8.1+ with cURL and a MazaPay server with merchant invoice support (mazapay PR #7).
The server requires separate merchant and operator credentials. Give the store only the
merchant credential. Keep it in server environment variables outside WordPress settings.
Use a separate server and database for each test environment. The memo is public.

## PHP without WordPress

```php
require 'maza-pay/Client.php';
$client = new MazaPay\Merchant\Client(getenv('MAZAPAY_URL'), getenv('MAZAPAY_MERCHANT_TOKEN'), 'mock');
$invoice = $client->create('250.00', 'Plumbing services', 'service-1042');
$url = $invoice['pay_url'];
$receipt = $client->get($invoice['link_id']);
```

Use a different stable key per sale and persist the link ID with the original terms.
Repeat the same request after a timeout. A 409 needs review. Never count mock receipts
as payment. Check invoice identity and terms before using Client::confirmed on RPC receipts.

## WooCommerce staging

1. Install the maza-pay folder under wp-content/plugins, or upload the zipped folder from
   the successful CI artifact. Activate WooCommerce and MazaPay on a disposable USD store.
2. Set MAZAPAY_URL to the MazaPay origin without a trailing slash and MAZAPAY_MERCHANT_TOKEN
   to the invoice credential for both PHP and cron workers. HTTPS is required except for
   HTTP on 127.0.0.1 in mock mode. The customer browser must also reach this origin.
3. Set MAZAPAY_MODE to mock (default) and WP_ENVIRONMENT_TYPE to local, development or staging.
   Enable MazaCoin under WooCommerce payment settings. Test classic checkout and Checkout Blocks.
4. Run the bridge watcher and WP-Cron. A check is scheduled after one minute, then repeated
   while pending for up to 48 hours. Low traffic can delay WP-Cron. Simulations, expired or late
   invoices and mismatches require review. Check order notes and reconcile outstanding holds
   before releasing inventory. Checkout and verification share a five-minute per-order
   lease in the options table. A later attempt can reclaim an expired lease, including
   a legacy timestamp. Drain old workers before upgrading because they release locks
   unconditionally. Keep the database clock accurate and route lock queries to the same
   writable database. Malformed values require operator review. After a crash, check
   for a missing mazapay_check event on held orders and reschedule it if needed.
   Lease expiry does not itself start another job or cancel a remote invoice.

Explicit rpc mode can complete orders with matching confirmed receipts. This relies on the
configured bridge and its chain selection. It does not independently validate the chain,
reverse completed orders after reorgs, handle refunds or send funds. No live store testing.
Keep disabled until the intended isolated RPC setup and browser checkout have been verified.

## Tests

Use a fresh local WordPress install only. Tests change settings and create orders.
See [CI](../.github/workflows/merchant.yml) for setup. The bridge fixture uses mock funds.
The TLS fixture emulates RPC receipts on loopback with an ephemeral certificate.

For concurrent checkout tests, use two fresh local stores as described in
`tests/order-race.py`. Run from the repository root with the plugin inactive.
The second script kills only its own fixture process and ages synthetic leases.

```sh
python3 php/tests/order-race.py /path/to/legacy /path/to/hpos
python3 php/tests/checkout-lock.py /path/to/legacy /path/to/hpos
```

The Hosted MAZA checkout workflow runs both scripts on pull requests and pushes
to main. It uses separate disposable WordPress tables for legacy storage and
cached HPOS. Either script failing stops the job before packaging.
