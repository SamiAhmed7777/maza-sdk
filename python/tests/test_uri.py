import json
import unittest
from pathlib import Path

from maza_sdk.uri import build_maza_uri, parse_maza_uri
from maza_sdk.wallet import Wallet

VECTORS = json.loads((Path(__file__).parents[2] / "spec" / "vectors.json").read_text())


class UriTests(unittest.TestCase):
    def test_build(self):
        uri = build_maza_uri(
            VECTORS["mainnet"]["addresses"][0],
            amount_maza="1.25",
            message="Hello MAZA",
        )
        self.assertEqual(
            uri,
            f"maza:{VECTORS['mainnet']['addresses'][0]}?amount=1.25000000&message=Hello%20MAZA",
        )

    def test_parse(self):
        parsed = parse_maza_uri(
            f"maza:{VECTORS['mainnet']['addresses'][0]}?amount=1.25000000&message=Hello%20MAZA"
        )
        self.assertEqual(parsed.address, VECTORS["mainnet"]["addresses"][0])
        self.assertEqual(parsed.amount_maza, "1.25000000")
        self.assertEqual(parsed.message, "Hello MAZA")

    def test_bare_address(self):
        parsed = parse_maza_uri(f"maza:{VECTORS['mainnet']['addresses'][0]}")
        self.assertEqual(parsed.address, VECTORS["mainnet"]["addresses"][0])

    def test_rejects_bad_uris(self):
        for uri in [
            f"maza:{VECTORS['mainnet']['addresses'][0]}?amount=-1",
            f"maza:{VECTORS['mainnet']['addresses'][0]}?amount=1e2",
            "maza:not-a-maza-address",
            f"bitcoin:{VECTORS['mainnet']['addresses'][0]}",
        ]:
            with self.assertRaises(ValueError, msg=uri):
                parse_maza_uri(uri)

    def test_wallet_round_trip(self):
        wallet = Wallet.from_mnemonic(VECTORS["mnemonic"])
        uri = build_maza_uri(wallet.get_address(0, 0), amount_maza="0.00000001")
        self.assertEqual(parse_maza_uri(uri).amount_maza, "0.00000001")

    def test_maza_compatibility_forms(self):
        address = VECTORS["mainnet"]["addresses"][0]
        self.assertEqual(parse_maza_uri(f"maza://{address}?amount=.5").amount_maza, "0.50000000")
        self.assertEqual(
            build_maza_uri(address, amount_maza=".5"),
            f"maza:{address}?amount=0.50000000",
        )


if __name__ == "__main__":
    unittest.main()
