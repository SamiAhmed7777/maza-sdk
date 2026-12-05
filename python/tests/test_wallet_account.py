import unittest
from threading import Thread

from maza_sdk.errors import MazaBroadcastError, MazaTransportError
from maza_sdk.indexer import MazaIndexer
from maza_sdk.tx import txid_of
from maza_sdk.wallet import Wallet, WalletAccount

MNEMONIC = "abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon abandon about"


def utxo_for(wallet, value_sats):
    return {
        "txid": "ab" * 32,
        "vout": 0,
        "value_sats": value_sats,
        "address": wallet.get_address(0, 0),
        "key_index": 0,
        "key_chain": 0,
    }


class WalletAccountTests(unittest.TestCase):
    def test_utxo_mapping(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        address = wallet.get_address(0, 0)

        class Indexer:
            def get_wallet(self, addresses):
                return {
                    "height": 10,
                    "addresses": {
                        address: {
                            "balance_sats": 100000,
                            "utxos": [{"txid": "cd" * 32, "vout": 1, "value_sats": 100000}],
                            "txs": [],
                            "truncated": False,
                        }
                    },
                }

        account = WalletAccount(
            wallet=wallet,
            indexer=Indexer(),
            receiving_address_count=1,
            change_address_count=0,
        )
        utxos = account.get_utxos()
        self.assertEqual(len(utxos), 1)
        self.assertEqual(utxos[0].key_index, 0)
        self.assertEqual(utxos[0].key_chain, 0)
        self.assertEqual(account.get_balance_sats(), 100000)

    def test_create_transaction(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object())
        signed = account.create_transaction(
            to_address=wallet.get_address(1, 0),
            amount_maza="0.0004",
            utxos=[utxo_for(wallet, 100000)],
        )
        self.assertEqual(signed.fee_sats, len(bytes.fromhex(signed.raw_hex)) * 10)
        self.assertEqual(len(signed.outputs), 2)
        self.assertEqual(signed.outputs[1].value_sats, 100000 - 40000 - signed.fee_sats)

    def test_dust_change_folded(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object())
        signed = account.create_transaction(
            to_address=wallet.get_address(1, 0),
            amount_maza="0.000975",
            utxos=[utxo_for(wallet, 100000)],
        )
        self.assertEqual(len(signed.outputs), 1)
        self.assertEqual(signed.fee_sats, 2500)

    def test_send_idempotent(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        calls = []

        class Indexer:
            def broadcast(self, raw_hex):
                calls.append(raw_hex)
                return {"txid": txid_of(bytes.fromhex(raw_hex))}

        account = WalletAccount(wallet=wallet, indexer=Indexer())
        options = {
            "to_address": wallet.get_address(1, 0),
            "amount_maza": "0.0004",
            "utxos": [utxo_for(wallet, 100000)],
            "idempotency_key": "payment-1",
        }
        first = account.send(**options)
        second = account.send(**options)
        self.assertEqual(first.txid, second.txid)
        self.assertEqual(len(calls), 1)

    def test_failed_send_does_not_rebroadcast_same_key(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        calls = []

        class Indexer:
            def broadcast(self, raw_hex):
                calls.append(raw_hex)
                raise MazaTransportError("timeout")

        account = WalletAccount(wallet=wallet, indexer=Indexer())
        options = {
            "to_address": wallet.get_address(1, 0),
            "amount_maza": "0.0004",
            "utxos": [utxo_for(wallet, 100000)],
            "idempotency_key": "failed-send-1",
        }
        with self.assertRaises(MazaBroadcastError) as first:
            account.send(**options)
        with self.assertRaises(MazaBroadcastError) as second:
            account.send(**options)
        self.assertIs(first.exception, second.exception)
        self.assertEqual(len(calls), 1)

    def test_send_idempotency_payload_mismatch(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        calls = []

        class Indexer:
            def broadcast(self, raw_hex):
                calls.append(raw_hex)
                return {"txid": txid_of(bytes.fromhex(raw_hex))}

        account = WalletAccount(wallet=wallet, indexer=Indexer())
        options = {
            "to_address": wallet.get_address(1, 0),
            "amount_maza": "0.0004",
            "utxos": [utxo_for(wallet, 100000)],
            "idempotency_key": "same-payment",
        }
        account.send(**options)
        with self.assertRaisesRegex(ValueError, "different payment"):
            account.send(**{**options, "amount_maza": "0.0005"})
        self.assertEqual(len(calls), 1)

    def test_insufficient_funds(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object())
        with self.assertRaisesRegex(ValueError, "insufficient funds"):
            account.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza="2",
                utxos=[utxo_for(wallet, 100000)],
            )

    def test_concurrent_same_key_broadcasts_once(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        calls = []

        class Indexer:
            def broadcast(self, raw_hex):
                calls.append(raw_hex)
                return {"txid": txid_of(bytes.fromhex(raw_hex))}

        account = WalletAccount(wallet=wallet, indexer=Indexer())
        options = {
            "to_address": wallet.get_address(1, 0),
            "amount_maza": "0.0004",
            "utxos": [utxo_for(wallet, 100000)],
            "idempotency_key": "concurrent-key",
        }
        results = []

        def run():
            results.append(account.send(**options))

        threads = [Thread(target=run), Thread(target=run)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].txid, results[1].txid)
        self.assertEqual(len(calls), 1)

    def test_utxo_ownership_mismatch_refused(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object())
        bad = utxo_for(wallet, 100000)
        bad["key_index"] = 1
        with self.assertRaisesRegex(ValueError, "does not match"):
            account.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza="0.0004",
                utxos=[bad],
            )

    def test_indexer_shaped_utxo_missing_ownership_fields(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object())
        with self.assertRaisesRegex(ValueError, "ownership fields"):
            account.send(
                to_address=wallet.get_address(1, 0),
                amount_maza="0.0004",
                utxos=[{
                    "txid": "ab" * 32,
                    "vout": 0,
                    "value_sats": 100000,
                    "height": 1,
                }],
                idempotency_key="raw-utxo",
            )

    def test_dust_and_max_money_refused(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object())
        with self.assertRaisesRegex(ValueError, "dust"):
            account.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza="0.000005",
                utxos=[utxo_for(wallet, 100000)],
            )
        with self.assertRaisesRegex(ValueError, "MAX_MONEY"):
            account.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza="3000000000",
                utxos=[utxo_for(wallet, 100000)],
            )


if __name__ == "__main__":
    unittest.main()
