import json
import unittest
from pathlib import Path

from maza_sdk.tx import (
    DUST_THRESHOLD_SATS,
    estimate_fee_sats,
    parse_transaction,
    verify_input_signature,
)
from maza_sdk.wallet import Wallet

ROOT = Path(__file__).parents[2]
VECTORS = json.loads((ROOT / "spec" / "vectors.json").read_text())
REAL_TX = json.loads((ROOT / "spec" / "fixtures" / "sent-tx-raw.json").read_text())


def fixture_transaction():
    wallet = Wallet.from_mnemonic(VECTORS["mnemonic"])
    script = bytes.fromhex(VECTORS["transaction"]["prevScriptPubKey"])
    inputs = [{
        "txid": VECTORS["transaction"]["prevTxid"],
        "vout": VECTORS["transaction"]["prevVout"],
        "script_pubkey": script,
        "value_sats": int(VECTORS["transaction"]["prevValueSats"]),
        "key_index": 0,
        "key_chain": 0,
    }]
    outputs = [{
        "value_sats": int(out["valueSats"]),
        "script_pubkey": bytes.fromhex(out["scriptPubKey"]),
    } for out in VECTORS["transaction"]["outputs"]]
    return wallet, inputs, outputs


class TransactionTests(unittest.TestCase):
    def test_matches_java_vector(self):
        wallet, inputs, outputs = fixture_transaction()
        signed = wallet.sign_transaction(inputs, outputs)
        self.assertEqual(signed.raw_hex, VECTORS["transaction"]["rawHex"])
        self.assertEqual(signed.txid, VECTORS["transaction"]["txid"])

    def test_parse_and_verify(self):
        wallet, inputs, outputs = fixture_transaction()
        parsed = parse_transaction(VECTORS["transaction"]["rawHex"])
        self.assertEqual(parsed.txid, VECTORS["transaction"]["txid"])
        self.assertEqual([out.value_sats for out in parsed.outputs], [40000, 50000])
        self.assertTrue(verify_input_signature(
            VECTORS["transaction"]["rawHex"],
            0,
            inputs[0]["script_pubkey"],
        ))

    def test_real_mainnet_fixture(self):
        parsed = parse_transaction(REAL_TX["hex"])
        self.assertEqual(parsed.txid, REAL_TX["txid"])
        self.assertEqual(parsed.inputs[0].txid, REAL_TX["vin"][0]["txid"])
        self.assertEqual(parsed.outputs[0].value_sats, 50_000_000)

    def test_fee_and_dust(self):
        self.assertEqual(estimate_fee_sats(226), 2260)
        self.assertEqual(estimate_fee_sats(0), 0)
        self.assertEqual(DUST_THRESHOLD_SATS, 546)

    def test_negative_output_refused(self):
        wallet, inputs, outputs = fixture_transaction()
        outputs[0]["value_sats"] = -1
        with self.assertRaises(ValueError):
            wallet.sign_transaction(inputs, outputs)

    def test_duplicate_non_p2pkh_and_max_money_refused(self):
        wallet, inputs, outputs = fixture_transaction()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            wallet.sign_transaction([inputs[0], inputs[0]], outputs)
        bad_input = dict(inputs[0])
        bad_input["script_pubkey"] = bytes(25)
        with self.assertRaisesRegex(ValueError, "P2PKH"):
            wallet.sign_transaction([bad_input], outputs)
        too_big = [dict(outputs[0])]
        too_big[0]["value_sats"] = 240_000_000_000_000_001
        with self.assertRaisesRegex(ValueError, "MAX_MONEY"):
            wallet.sign_transaction(inputs, too_big)


if __name__ == "__main__":
    unittest.main()
