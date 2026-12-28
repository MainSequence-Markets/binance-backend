from __future__ import annotations

import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from msm.constants import ASSET_TYPE_CURRENCY, ASSET_TYPE_CURRENCY_DEFINITION

from binance_connectors.account import api_key_fingerprint
from binance_connectors.account.credentials import (
    CREDENTIAL_SOURCE_MANAGED,
    BinanceCredentialsRejectedError,
    ResolvedBinanceCredentials,
)
from binance_connectors.account.services import (
    build_account_balance_values,
    build_account_detail_values,
    ensure_cash_currency_asset,
    plan_binance_account,
    register_binance_account,
    remove_account_keys,
    resolve_held_assets,
    update_account_registration,
)
from binance_connectors.holdings import build_account_holdings_rows
from binance_connectors.holdings.services import (
    AccountHoldingsRegistryError,
    AccountRegistrationHoldings,
    _holdings_sets,
    resolve_account_registration_holdings,
)


def _stub_account() -> SimpleNamespace:
    return SimpleNamespace(
        id="aid-uuid",
        account_number="010203ABCD",
        status=SimpleNamespace(value="ACTIVE"),
        crypto_status=None,
        currency="USDT",
        multiplier="4",
        cash="1000.50",
        equity="2500.00",
        pattern_day_trader=False,
        shorting_enabled=True,
        trading_blocked=False,
        transfers_blocked=False,
        account_blocked=False,
        trade_suspended_by_user=False,
        options_approved_level=2,
        options_trading_level=2,
        created_at=None,
    )


def _stub_positions() -> list[SimpleNamespace]:
    return [
        SimpleNamespace(
            symbol="AAPL",
            asset_class=SimpleNamespace(value="crypto"),
            side=SimpleNamespace(value="long"),
            qty="10",
            avg_entry_price="150",
            market_value="1600",
            cost_basis="1500",
            unrealized_pl="100",
            current_price="160",
            exchange=SimpleNamespace(value="NASDAQ"),
            asset_id=uuid.UUID("11111111-1111-4111-8111-111111111111"),
        ),
        SimpleNamespace(
            symbol="BTCUSD",
            asset_class=SimpleNamespace(value="crypto"),
            side=SimpleNamespace(value="long"),
            qty="0.5",
            asset_id=uuid.UUID("22222222-2222-4222-8222-222222222222"),
        ),
    ]


def _stub_registration() -> dict[str, object]:
    """A registration whose keys are stored on the row (ADR 0017)."""
    return {
        "uid": "acc-uid-1",
        "account_uid": "acc-uid-1",
        "unique_identifier": "010203ABCD__BINANCE_PAPER",
        "binance_account_id": "expected-binance-id",
        "credential_source": CREDENTIAL_SOURCE_MANAGED,
        "credentials_stored": True,
        "api_key_fingerprint": "abc123",
        "is_paper": True,
    }


# The Secret reference columns of ADR 0011: no write names them any more (issue #13).
LEGACY_REFERENCE_COLUMNS = (
    "api_key_secret_name",
    "secret_key_secret_name",
    "api_key_secret_uid",
    "secret_key_secret_uid",
)


MANAGED_INPUT = ResolvedBinanceCredentials(api_key="mock-key", secret_key="mock-secret")


def _managed_credentials():
    import contextlib

    return contextlib.nullcontext()


def test_latest_holdings_set_query_is_account_scoped_and_deterministic() -> None:
    from msm.api.accounts import AccountHoldingsSet

    account_uid = uuid.uuid4()
    calls: list[dict] = []
    with patch.object(
        AccountHoldingsSet,
        "filter",
        classmethod(lambda cls, **kw: calls.append(kw) or []),
    ):
        _holdings_sets(account_uid, limit=1)

    assert calls == [
        {"account_uid": str(account_uid), "order_by": ["-time_index", "-uid"], "limit": 1}
    ]


SERVICES = "binance_connectors.account.services"


class StubTradingClient:
    def __init__(self, account, positions, raw, catalog=()):
        self._account = account
        self._positions = positions
        self._raw = raw
        self._catalog = list(catalog)
        self.position_reads = 0
        self.asset_reads: list[str] = []

    def catalog(self):
        self.asset_reads.append("/exchangeInfo")
        return {
            r["symbol"]: dict(r, baseAsset=r["name"], quoteAsset="USDT", status="TRADING")
            for r in self._catalog
        }

    def get_account(self):
        return self._account

    def get_account_configurations(self):
        return None

    def get_all_positions(self):
        self.position_reads += 1
        return self._positions

    def get(self, path, data=None):
        return self._raw if path == "/account" else {}


ACCOUNT_UID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


def _markets_account(**fields):
    """The ms-markets Account row a registration answers."""
    from msm.api.accounts import Account

    return Account(
        uid=ACCOUNT_UID,
        unique_identifier="010203ABCD__BINANCE_PAPER",
        account_name="010203ABCD__BINANCE_PAPER",
        is_paper=True,
        account_is_active=True,
        **fields,
    )


def _registration_holdings(*identifiers: str) -> AccountRegistrationHoldings:
    return AccountRegistrationHoldings(
        positions=[
            {"asset_identifier": identifier, "quantity": 1, "direction": 1, "extra_details": {}}
            for identifier in identifiers
        ],
        assets=[],
        cash_currency="USDT",
    )
