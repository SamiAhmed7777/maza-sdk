import unittest
from threading import Thread

from maza_sdk.address import p2pkh_script_from_address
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
            verify_utxos=False,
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
        account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
        signed = account.create_transaction(
            to_address=wallet.get_address(1, 0),
            amount_maza="0.0004",
            utxos=[utxo_for(wallet, 100000)],
        )
        required_fee = len(bytes.fromhex(signed.raw_hex)) * 10
        self.assertGreaterEqual(signed.fee_sats, required_fee)
        self.assertLess(signed.fee_sats - required_fee, 100)
        self.assertEqual(len(signed.outputs), 2)
        self.assertEqual(signed.outputs[1].value_sats, 100000 - 40000 - signed.fee_sats)
    def test_dust_change_folded(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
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

        account = WalletAccount(wallet=wallet, indexer=Indexer(), verify_utxos=False)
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

        account = WalletAccount(wallet=wallet, indexer=Indexer(), verify_utxos=False)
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

        account = WalletAccount(wallet=wallet, indexer=Indexer(), verify_utxos=False)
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
        account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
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

        account = WalletAccount(wallet=wallet, indexer=Indexer(), verify_utxos=False)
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
        account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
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
        account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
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
        account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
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

    def test_fee_loop_converges_for_variable_signature_sizes(self):
        for amount in ("0.0005", "0.0006"):
            wallet = Wallet.from_mnemonic(MNEMONIC)
            account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
            signed = account.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza=amount,
                utxos=[utxo_for(wallet, 100000)],
            )
            self.assertGreater(signed.fee_sats, 0)

    def test_pending_utxo_not_reused_for_different_send(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        calls = []

        class Indexer:
            def broadcast(self, raw_hex):
                calls.append(raw_hex)
                return {"txid": txid_of(bytes.fromhex(raw_hex))}

        account = WalletAccount(wallet=wallet, indexer=Indexer(), verify_utxos=False)
        options = {
            "to_address": wallet.get_address(1, 0),
            "amount_maza": "0.0004",
            "utxos": [utxo_for(wallet, 100000)],
        }
        account.send(**options, idempotency_key="first")
        with self.assertRaisesRegex(ValueError, "no spendable"):
            account.send(**options, idempotency_key="second")
        self.assertEqual(len(calls), 1)

    def test_utxo_verification_against_raw_transaction(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        funding = wallet.sign_transaction(
            [{
                "txid": "ab" * 32,
                "vout": 0,
                "script_pubkey": p2pkh_script_from_address(wallet.get_address(1, 0)),
                "value_sats": 100000,
                "key_index": 1,
                "key_chain": 0,
            }],
            [{
                "value_sats": 90000,
                "script_pubkey": p2pkh_script_from_address(wallet.get_address(0, 0)),
            }],
        )

        class Indexer:
            def get_transaction(self, txid):
                return {"txid": funding.txid, "hex": funding.raw_hex}

            def broadcast(self, raw_hex):
                return {"txid": txid_of(bytes.fromhex(raw_hex))}

        utxo = {
            "txid": funding.txid,
            "vout": 0,
            "value_sats": 90000,
            "address": wallet.get_address(0, 0),
            "key_index": 0,
            "key_chain": 0,
        }
        account = WalletAccount(wallet=wallet, indexer=Indexer(), verify_utxos=True)
        signed = account.create_transaction(
            to_address=wallet.get_address(1, 0),
            amount_maza="0.0004",
            utxos=[utxo],
        )
        self.assertTrue(signed.txid)

        other = WalletAccount(wallet=wallet, indexer=Indexer(), verify_utxos=True)
        with self.assertRaisesRegex(ValueError, "does not match"):
            other.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza="0.0004",
                utxos=[{**utxo, "value_sats": 80000}],
            )

    def test_change_index_outside_window_refused(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
        with self.assertRaisesRegex(ValueError, "change window"):
            account.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza="0.0004",
                utxos=[utxo_for(wallet, 100000)],
                change_key_index=20,
            )

    def test_fee_rate_minimum_enforced(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        account = WalletAccount(wallet=wallet, indexer=object(), verify_utxos=False)
        with self.assertRaisesRegex(ValueError, "minimum"):
            account.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza="0.0004",
                utxos=[utxo_for(wallet, 100000)],
                fee_rate_per_k=0,
            )
        with self.assertRaisesRegex(ValueError, "minimum"):
            account.create_transaction(
                to_address=wallet.get_address(1, 0),
                amount_maza="0.0004",
                utxos=[utxo_for(wallet, 100000)],
                fee_rate_per_k=1.5,
            )

    def test_truncated_utxo_snapshot_refused(self):
        wallet = Wallet.from_mnemonic(MNEMONIC)
        address = wallet.get_address(0, 0)

        class Indexer:
            def get_wallet(self, addresses):
                return {
                    "height": 1,
                    "addresses": {
                        address: {
                            "balance_sats": 0,
                            "utxos": [],
                            "txs": [],
                            "truncated": True,
                        }
                    },
                }

        account = WalletAccount(
            wallet=wallet,
            indexer=Indexer(),
            receiving_address_count=1,
            change_address_count=0,
            verify_utxos=False,
        )
        with self.assertRaisesRegex(ValueError, "truncated"):
            account.get_utxos()


if __name__ == "__main__":
    unittest.main()
