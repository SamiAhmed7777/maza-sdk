import unittest
from maza_sdk.money import format_sats_to_maza, normalize_usd, parse_maza_to_sats


class MoneyTests(unittest.TestCase):
    def test_parse_maza(self):
        self.assertEqual(parse_maza_to_sats("1.25"), 125_000_000)
        self.assertEqual(parse_maza_to_sats("0.00000001"), 1)
        self.assertEqual(parse_maza_to_sats("0"), 0)

    def test_format_maza(self):
        self.assertEqual(format_sats_to_maza(125_000_000), "1.25000000")
        self.assertEqual(format_sats_to_maza(1), "0.00000001")
        self.assertEqual(format_sats_to_maza(0), "0.00000000")

    def test_reject_bad_maza(self):
        for bad in ["-1", "1e-8", "1.234567891", "", "NaN", "Infinity", " 1.0"]:
            with self.assertRaises(ValueError, msg=bad):
                parse_maza_to_sats(bad)
        with self.assertRaises(TypeError):
            parse_maza_to_sats(1.25)  # type: ignore[arg-type]

    def test_normalize_usd(self):
        self.assertEqual(normalize_usd("25"), "25.00")
        self.assertEqual(normalize_usd("25.5"), "25.50")
        self.assertEqual(normalize_usd("0.01"), "0.01")
        for bad in ["0", "-1", "1.234", "NaN", "Infinity", "1e2"]:
            with self.assertRaises(ValueError, msg=bad):
                normalize_usd(bad)


if __name__ == "__main__":
    unittest.main()
