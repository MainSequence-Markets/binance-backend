from __future__ import annotations

import unittest

from binance_connectors.account import (
    build_account_unique_identifier,
)


class AccountIdentityTests(unittest.TestCase):
    def test_unique_identifier_paper_vs_live_suffix(self) -> None:
        self.assertEqual(
            build_account_unique_identifier(account_number="010203ABCD", is_paper=False),
            "010203ABCD__BINANCE",
        )
        self.assertEqual(
            build_account_unique_identifier(account_number="010203ABCD", is_paper=True),
            "010203ABCD__BINANCE_PAPER",
        )

    def test_unique_identifier_is_stable_and_strips(self) -> None:
        self.assertEqual(
            build_account_unique_identifier(account_number="  PA123  ", is_paper=False),
            "PA123__BINANCE",
        )


if __name__ == "__main__":
    unittest.main()
