import json
import unittest
from pathlib import Path

from maza_sdk.networks import TESTNET
from maza_sdk.wallet import Wallet

VECTORS = json.loads((Path(__file__).parents[2] / "spec" / "vectors.json").read_text())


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


if __name__ == "__main__":
    unittest.main()
