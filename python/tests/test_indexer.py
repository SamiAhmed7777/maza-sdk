import json
import unittest

from maza_sdk.http import HttpResponse
from maza_sdk.indexer import MazaIndexer


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body, timeout):
        self.calls.append({"method": method, "url": url, "body": json.loads(body) if body else None})
        status, payload = self.responses.pop(0)
        return HttpResponse(status=status, headers={}, body=json.dumps(payload).encode())


class IndexerTests(unittest.TestCase):
    def test_health_and_address(self):
        transport = FakeTransport([
            (200, {"ok": True, "height": 123, "chain": "main", "txs_indexed": 9, "crawler_progress_age_s": 0.1}),
            (200, {
                "address": "MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE",
                "balance_sats": 50000,
                "tx_count": 1,
                "truncated": False,
                "txs": [],
            }),
        ])
        indexer = MazaIndexer(base_url="https://idx.example/", transport=transport)
        self.assertEqual(indexer.health().height, 123)
        address = indexer.get_address("MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE")
        self.assertEqual(
            transport.calls[1]["url"],
            "https://idx.example/api/v0/address/MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE",
        )
        self.assertEqual(address.balance_sats, 50000)

    def test_utxos(self):
        transport = FakeTransport([(200, {
            "address": "MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE",
            "balance_sats": 100000,
            "truncated": False,
            "utxos": [{"txid": "ab" * 32, "vout": 1, "value_sats": 100000}],
        })])
        indexer = MazaIndexer(base_url="https://idx.example", transport=transport)
        utxos = indexer.get_utxos("MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE")
        self.assertEqual(utxos[0].txid, "ab" * 32)
        self.assertEqual(utxos[0].vout, 1)
        self.assertEqual(utxos[0].value_sats, 100000)

    def test_large_satoshi_values_stay_exact(self):
        transport = FakeTransport([(200, {
            "address": "MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE",
            "balance_sats": 240_000_000_000_000_000,
            "tx_count": 0,
            "truncated": False,
            "txs": [],
        })])
        indexer = MazaIndexer(base_url="https://idx.example", transport=transport)
        address = indexer.get_address("MLhJ8cs5sG8YY6YcMs5rmqCV6hZjqF7LEE")
        self.assertEqual(address.balance_sats, 240_000_000_000_000_000)

    def test_broadcast_no_retry(self):
        transport = FakeTransport([(500, {"error": "temporary"})])
        indexer = MazaIndexer(base_url="https://idx.example", transport=transport, retries=3)
        with self.assertRaises(Exception):
            indexer.broadcast("01000000")
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(transport.calls[0]["method"], "POST")

    def test_path_segments_are_encoded(self):
        transport = FakeTransport([
            (200, {"address": "a", "balance_sats": 0, "tx_count": 0, "truncated": False, "txs": []}),
            (200, {"txid": "t"}),
            (200, {"height": 1}),
            (200, {"height": 1}),
        ])
        indexer = MazaIndexer(base_url="https://idx.example", transport=transport)
        indexer.get_address("a/b?c#d")
        indexer.get_transaction("..")
        indexer.get_block("x/y")
        indexer.get_proof(1, "x/y")
        self.assertEqual(
            transport.calls[0]["url"],
            "https://idx.example/api/v0/address/a%2Fb%3Fc%23d",
        )
        self.assertEqual(
            transport.calls[1]["url"],
            "https://idx.example/api/v0/tx/%2E%2E",
        )
        self.assertEqual(
            transport.calls[2]["url"],
            "https://idx.example/api/v0/block/x%2Fy",
        )
        self.assertEqual(
            transport.calls[3]["url"],
            "https://idx.example/api/v0/proof/1/x%2Fy",
        )


if __name__ == "__main__":
    unittest.main()
