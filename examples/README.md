# Examples

All examples are intentionally small and use environment variables for
endpoints and credentials. They are **integration examples**, not offline
tests: payment examples need a MazaPay server, and wallet examples need an
indexer. Run the TypeScript/Python test suites for the offline verification
path.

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

The wallet examples print a new mnemonic so the flow is visible. Real
applications must show it once, require an offline backup, and never log it.
