"""Signing tests for the Kraken client.

The main test uses Kraken's OFFICIAL published signing example from the Spot
REST Authentication guide (https://docs.kraken.com/api/docs/guides/spot-rest-auth):
a documented private key, nonce, payload and the expected API-Sign for
/0/private/AddOrder. The key is a public documentation sample, not a real
credential. Run from the project root:

    python3 -m unittest discover -s tests -v
    # or
    python3 tests/test_signing.py
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.kraken_client import KrakenClient, kraken_sign

# Official documentation test vector (see docstring above).
DOC_SECRET = "kQH5HW/8p1uGOVjbgWA7FunAmGO8lsSUXNsu3eow76sz84Q18fWxnyRzBHCd3pd5nE9qa99HAZtuZuj6F1huXg=="
DOC_DATA = {
    "nonce": "1616492376594",
    "ordertype": "limit",
    "pair": "XBTUSD",
    "price": "37500",
    "type": "buy",
    "volume": "1.25",
}
DOC_PATH = "/0/private/AddOrder"
DOC_EXPECTED_SIGN = "4/dpxb3iT4tp/ZCVEwSnEsLxx0bqyhLpdfOpc6fn7OR8+UClSV5n9E6aSS8MPtnRfp32bAb0nmbRn6H8ndwLUQ=="


class TestOfficialVector(unittest.TestCase):
    def test_matches_krakens_published_api_sign(self):
        self.assertEqual(kraken_sign(DOC_PATH, DOC_DATA, DOC_SECRET), DOC_EXPECTED_SIGN)

    def test_signature_depends_on_path_nonce_and_secret(self):
        base = kraken_sign(DOC_PATH, DOC_DATA, DOC_SECRET)
        self.assertNotEqual(kraken_sign("/0/private/Balance", DOC_DATA, DOC_SECRET), base)
        other_nonce = dict(DOC_DATA, nonce="1616492376595")
        self.assertNotEqual(kraken_sign(DOC_PATH, other_nonce, DOC_SECRET), base)


class TestNonce(unittest.TestCase):
    def test_nonce_is_strictly_increasing(self):
        client = KrakenClient(api_key="k", api_secret=DOC_SECRET)
        nonces = [client._nonce() for _ in range(1000)]
        self.assertTrue(all(b > a for a, b in zip(nonces, nonces[1:])))


class TestReadOnlySurface(unittest.TestCase):
    def test_no_trading_or_funding_methods_exist(self):
        client = KrakenClient(api_key="k", api_secret=DOC_SECRET)
        for forbidden in ("add_order", "cancel_order", "withdraw", "deposit", "place_order"):
            self.assertFalse(hasattr(client, forbidden), forbidden)
        for expected in ("get_balance", "get_ledgers", "get_trades_history", "get_open_orders", "get_ticker"):
            self.assertTrue(hasattr(client, expected), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
