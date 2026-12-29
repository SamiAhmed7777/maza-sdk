import json
import unittest
from dataclasses import replace
from pathlib import Path

from maza_sdk.errors import MazaValidationError
from maza_sdk.networks import MAINNET, TESTNET
from maza_sdk.wallet import Wallet, WalletAccount, WalletUtxo

VECTORS = json.loads((Path(__file__).parents[2] / "spec" / "vectors.json").read_text())

DERIVATION_VECTORS = json.loads(
    (Path(__file__).parents[2] / "spec" / "derivation-vectors.json").read_text()
)
INVALID_INDEXES = (
    -1, 2147483648, 4294967296, 2**53, True, False, None,
    0.0, 1.5, float("nan"), float("inf"), "0", "0'", "m////0", "m/m/0",
)


class WalletTests(unittest.TestCase):
    def test_derives_mainnet_addresses_and_wif(self):
        wallet = Wallet.from_mnemonic(VECTORS["mnemonic"])
        self.assertEqual(wallet.get_address(0, 0), VECTORS["mainnet"]["addresses"][0])
        self.assertEqual(wallet.get_address(1, 0), VECTORS["mainnet"]["addresses"][1])
        self.assertEqual(wallet.get_address(2, 0), VECTORS["mainnet"]["addresses"][2])
        self.assertEqual(wallet.get_wif(0, 0), VECTORS["mainnet"]["wif0"])

    def test_derives_from_seed(self):
        wallet = Wallet.from_seed(bytes.fromhex(VECTORS["seedHex"]))
        self.assertEqual(wallet.get_address(0, 0), VECTORS["mainnet"]["addresses"][0])

    def test_testnet_versions(self):
        wallet = Wallet.from_mnemonic(VECTORS["mnemonic"], network=TESTNET)
        self.assertEqual(wallet.get_address(0, 0), VECTORS["testnet"]["addresses"][0])
        self.assertEqual(wallet.get_address(1, 0), VECTORS["testnet"]["addresses"][1])
        self.assertEqual(wallet.get_wif(0, 0), VECTORS["testnet"]["wif0"])

    def test_create_fresh_wallet(self):
        wallet, mnemonic = Wallet.create()
        self.assertEqual(len(mnemonic.split()), 12)
        self.assertTrue(wallet.get_address(0, 0).startswith("M"))

    def test_receive_and_change_addresses(self):
        wallet = Wallet.from_mnemonic(VECTORS["mnemonic"])
        self.assertEqual(wallet.get_receiving_addresses(3), VECTORS["mainnet"]["addresses"])
        self.assertNotEqual(wallet.get_address(0, 1), wallet.get_address(0, 0))

    def test_invalid_mnemonic(self):
        with self.assertRaises(ValueError):
            Wallet.from_mnemonic("abandon abandon abandon")

    def test_unknown_derivation_rejected(self):
        with self.assertRaisesRegex(ValueError, "unknown derivation"):
            Wallet.from_seed(
                bytes.fromhex(VECTORS["seedHex"]),
                derivation="mazacore ",
            )

    def test_truncated_seed_rejected(self):
        with self.assertRaisesRegex(ValueError, "16..64"):
            Wallet.from_seed(b"\x00" * 15)


    def test_derivation_vectors_preserve_bip44_and_legacy_recovery(self):
        for vector in DERIVATION_VECTORS:
            with self.subTest(vector=vector):
                wallet = Wallet.from_seed(
                    bytes.fromhex(VECTORS["seedHex"]),
                    network=MAINNET if vector["network"] == "mainnet" else TESTNET,
                    account=vector["account"],
                    derivation=vector["derivation"],
                )
                self.assertEqual(
                    wallet.get_address(vector["keyIndex"], vector["keyChain"]),
                    vector["address"],
                )

    def test_reject_invalid_path_components(self):
        seed = bytes.fromhex(VECTORS["seedHex"])
        for scheme in ("bip44", "mazacore"):
            wallet = Wallet.from_seed(seed, derivation=scheme)
            for invalid in INVALID_INDEXES:
                with self.subTest(scheme=scheme, invalid=invalid):
                    with self.assertRaisesRegex(MazaValidationError, "account"):
                        Wallet.from_seed(seed, account=invalid, derivation=scheme)
                    for accessor in (wallet.get_address, wallet.get_public_key,
                                     wallet.get_private_key, wallet.get_wif):
                        with self.assertRaisesRegex(MazaValidationError, "key index"):
                            accessor(invalid, 0)
                        with self.assertRaisesRegex(MazaValidationError, "key chain"):
                            accessor(0, invalid)

    def test_invalid_custom_coin_type_cannot_inject_path(self):
        for invalid in INVALID_INDEXES:
            with self.subTest(invalid=invalid):
                wallet = Wallet.from_seed(
                    bytes.fromhex(VECTORS["seedHex"]),
                    network=replace(MAINNET, coin_type=invalid),
                )
                with self.assertRaisesRegex(MazaValidationError, "coin type"):
                    wallet.get_address()

    def test_receiving_count_rejects_invalid_and_impossible_ranges(self):
        wallet = Wallet.from_seed(bytes.fromhex(VECTORS["seedHex"]))
        self.assertEqual(wallet.get_receiving_addresses(0), [])
        for count in (-1, True, False, None, 1.5, "1", 2147483649, 4294967296):
            with self.subTest(count=count), self.assertRaises(MazaValidationError):
                wallet.get_receiving_addresses(count)

    def test_signing_rejects_malformed_paths(self):
        from maza_sdk.address import p2pkh_script_from_address

        wallet = Wallet.from_seed(bytes.fromhex(VECTORS["seedHex"]))
        base = dict(txid="ab" * 32, vout=0, value_sats=100000,
                    script_pubkey=p2pkh_script_from_address(wallet.get_address()),
                    key_index=0, key_chain=0)
        outputs = [dict(value_sats=90000,
                        script_pubkey=p2pkh_script_from_address(wallet.get_address(1)))]
        # None is intentionally the optional signing-input default, not an index.
        for field in ("key_index", "key_chain"):
            for invalid in INVALID_INDEXES:
                if invalid is None:
                    continue
                with self.subTest(field=field, invalid=invalid), self.assertRaises(MazaValidationError):
                    wallet.sign_transaction([{**base, field: invalid}], outputs)

    def test_utxo_paths_are_not_coerced_before_signing(self):
        wallet = Wallet.from_seed(bytes.fromhex(VECTORS["seedHex"]))
        account = WalletAccount(wallet, object(), verify_utxos=False)
        base = dict(txid="ab" * 32, vout=0, value_sats=100000,
                    address=wallet.get_address(), key_index=0, key_chain=0)
        for field in ("key_index", "key_chain"):
            for invalid in INVALID_INDEXES:
                bad = {**base, field: invalid}
                for utxo in (bad, WalletUtxo(**bad)):
                    with self.subTest(field=field, invalid=invalid), self.assertRaises(MazaValidationError):
                        account.create_transaction(wallet.get_address(1), "0.0004", utxos=[utxo])


if __name__ == "__main__":
    unittest.main()
