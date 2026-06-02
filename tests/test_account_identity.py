from __future__ import annotations

import unittest

from src.account import (
    BINANCE_ACCOUNT_FAMILIES,
    BINANCE_SPOT_ACCOUNT_FAMILY,
    BINANCE_USDM_FUTURES_ACCOUNT_FAMILY,
    account_family_venue,
    api_key_fingerprint,
    build_account_unique_identifier,
    normalize_account_family,
)
from src.settings import (
    BINANCE_FUTURES_UID_SUFFIX,
    BINANCE_FUTURES_VENUE,
    BINANCE_UID_SUFFIX,
    BINANCE_VENUE,
)

_API_KEY = "EXAMPLEbinanceAPIkey0123456789"


class AccountFamilyTests(unittest.TestCase):
    def test_supported_families(self) -> None:
        self.assertEqual(
            BINANCE_ACCOUNT_FAMILIES,
            (BINANCE_SPOT_ACCOUNT_FAMILY, BINANCE_USDM_FUTURES_ACCOUNT_FAMILY),
        )

    def test_normalize_accepts_aliases_and_rejects_unknown(self) -> None:
        self.assertEqual(normalize_account_family(" SPOT "), "spot")
        self.assertEqual(normalize_account_family("usdm_futures"), "usdm_futures")
        with self.assertRaises(ValueError):
            normalize_account_family("options")

    def test_family_venue(self) -> None:
        self.assertEqual(account_family_venue("spot"), BINANCE_VENUE)
        self.assertEqual(account_family_venue("usdm_futures"), BINANCE_FUTURES_VENUE)


class ApiKeyFingerprintTests(unittest.TestCase):
    def test_fingerprint_is_stable_16_char_hex(self) -> None:
        fp = api_key_fingerprint(_API_KEY)
        self.assertEqual(len(fp), 16)
        self.assertTrue(all(c in "0123456789abcdef" for c in fp))
        self.assertEqual(fp, api_key_fingerprint(_API_KEY))

    def test_fingerprint_normalizes_whitespace(self) -> None:
        self.assertEqual(api_key_fingerprint(_API_KEY), api_key_fingerprint(f"  {_API_KEY}  "))

    def test_fingerprint_does_not_contain_the_key(self) -> None:
        # The identity must not leak the API key.
        self.assertNotIn(_API_KEY, api_key_fingerprint(_API_KEY))

    def test_empty_key_rejected(self) -> None:
        with self.assertRaises(ValueError):
            api_key_fingerprint("   ")


class AccountUniqueIdentifierTests(unittest.TestCase):
    def test_uses_project_venue_suffix_per_family(self) -> None:
        spot = build_account_unique_identifier(account_family="spot", api_key=_API_KEY)
        fut = build_account_unique_identifier(account_family="usdm_futures", api_key=_API_KEY)
        self.assertTrue(spot.endswith(BINANCE_UID_SUFFIX))
        self.assertTrue(fut.endswith(BINANCE_FUTURES_UID_SUFFIX))

    def test_stable_per_key_and_family(self) -> None:
        first = build_account_unique_identifier(account_family="spot", api_key=_API_KEY)
        again = build_account_unique_identifier(account_family="SPOT", api_key=f" {_API_KEY} ")
        self.assertEqual(first, again)

    def test_distinct_per_family_and_per_key(self) -> None:
        spot = build_account_unique_identifier(account_family="spot", api_key=_API_KEY)
        fut = build_account_unique_identifier(account_family="usdm_futures", api_key=_API_KEY)
        other_key = build_account_unique_identifier(account_family="spot", api_key="anotherKey999")
        self.assertNotEqual(spot, fut)
        self.assertNotEqual(spot, other_key)

    def test_identifier_does_not_leak_the_key(self) -> None:
        uid = build_account_unique_identifier(account_family="spot", api_key=_API_KEY)
        self.assertNotIn(_API_KEY, uid)


if __name__ == "__main__":
    unittest.main()
