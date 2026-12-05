# Examples

All examples are intentionally small and use environment variables for
endpoints and credentials. They are **integration examples**, not offline
tests: payment examples need a MazaPay server, and wallet examples need an
indexer. Run the TypeScript/Python test suites for the offline verification
path.

Wallet examples print only the first address by default. Set
`MAZA_SHOW_MNEMONIC=1` if you explicitly want the new test wallet's recovery
phrase printed for an offline backup.

## TypeScript

Build first:

```sh
cd typescript
npm install
npm run build
```

Payments:

```sh
MAZAPAY_URL=https://pay.example.org MAZAPAY_TOKEN=... \
  node examples/typescript-payments.mjs
```

Wallet (reads balance; sends only when `MAZA_SEND_TO` and `MAZA_SEND_AMOUNT`
are set):

```sh
MAZA_INDEXER_URL=https://indexer.example.org \
  node examples/typescript-wallet.mjs
```

## Python

Install the package into a virtual environment first:

```sh
cd python
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
```

Payments:

```sh
MAZAPAY_URL=https://pay.example.org MAZAPAY_TOKEN=... \
  python examples/python_payments.py
```

Wallet:

```sh
MAZA_INDEXER_URL=https://indexer.example.org \
  python examples/python_wallet.py
```

The wallet examples print only the first address by default. Set
`MAZA_SHOW_MNEMONIC=1` to print the new test wallet's recovery phrase once for
an offline backup. Real applications must show it once, require an offline
backup, and never log it.
