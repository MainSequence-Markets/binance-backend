"""Calls into ms-markets use names and payloads ms-markets actually defines.

The registration tests mock the ms-markets loaders, so a wrong module path or a
payload field ms-markets does not accept only fails against a real deployment.
These tests use the real classes without a runtime.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest


def test_index_loaders_return_the_ms_markets_classes() -> None:
    from msm.api.indices import Index, IndexType

    from src.assets import msm_asset_registry

    assert msm_asset_registry._load_msm_index_api() is Index
    assert msm_asset_registry._load_msm_index_type_api() is IndexType


@pytest.mark.parametrize(
    "payload",
    [
        {
            # Underlying index created by futures registration.
            "unique_identifier": "BTC/USDT__BINANCE_INDEX",
            "index_type": "crypto",
            "display_name": "Binance BTC/USDT Index",
            "calculation_method": "custom",
            "value_format": "decimal",
            "metadata_json": {"pair": "BTCUSDT"},
        },
        {
            # Published index created by the market-cap portfolio builder.
            "unique_identifier": "MKCAP__TOP10",
            "index_type": "portfolio",
            "display_name": "Market-cap index — TOP10",
            "calculation_method": "custom",
            "value_format": "decimal",
        },
    ],
)
def test_index_upsert_payloads_validate_against_ms_markets(payload) -> None:
    from msm.api.indices import IndexUpsert

    IndexUpsert.model_validate(payload)


def test_account_detail_row_reads_without_credential_envelopes(monkeypatch) -> None:
    from api.app.services import accounts

    from src.account.binance_account_details import CREDENTIAL_COLUMNS

    credential = sorted(CREDENTIAL_COLUMNS)[0]
    monkeypatch.setattr(accounts, "_context", lambda: object())
    monkeypatch.setattr(accounts, "detail_model_for_family", lambda family: SimpleNamespace())
    monkeypatch.setattr(
        accounts,
        "get_model_by_uid",
        lambda context, *, model, uid: {
            "rows": [{"account_uid": uid, credential: "mt1.key.c2VhbGVk", "is_paper": True}]
        },
    )

    row = accounts._detail_row("account-uid", "spot")

    assert row[credential] is True
    assert row["is_paper"] is True
