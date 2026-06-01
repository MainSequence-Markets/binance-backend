from __future__ import annotations

import argparse
import json
import os
import uuid
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal
from typing import Any

from src.assets import (
    build_binance_underlying_index_definition,
    build_future_upsert_payload,
    build_single_coinm_registration_plan,
    build_single_usdm_delivery_registration_plan,
    build_single_usdm_perpetual_registration_plan,
    create_futures_markets_runtime,
    register_binance_futures_assets,
    resolve_binance_futures_registration_plan,
    shared_currency_reference_unique_identifier,
)
from src.assets.binance_asset_characteristics import (
    BINANCE_COINM_FUTURES_ASSET_FAMILY,
    BINANCE_USDM_FUTURES_ASSET_FAMILY,
    BinanceAssetCharacteristics,
    BinanceAssetCharacteristicsTable,
    ensure_binance_asset_characteristics_context,
)
from src.market_universe import build_top_market_cap_asset_category_unique_identifier
from src.registration.top_market_cap import (
    USDM_FUTURE_ASSET_CLASS,
    TopMarketCapRegistrationRequest,
    run_top_market_cap_registration,
)
from src.settings import BINANCE_MARKETS_DATA_SOURCE_UID_ENV


def _coerce_uuid(value: uuid.UUID | str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    return uuid.UUID(str(value))


def _json_default(value: Any) -> str:
    return str(value)


def _contracts_from_plan(plan: Any) -> list[Any]:
    contracts: list[Any] = []
    contracts.extend(getattr(plan, "perpetuals", []) or [])
    contracts.extend(getattr(plan, "delivery_futures", []) or [])
    return contracts


def _operation_rows(result: Any) -> list[dict[str, Any]]:
    from msm.api.base import operation_result_rows

    return operation_result_rows(result)


def _search_model_rows(
    context: Any,
    *,
    model: type[Any],
    filters: Mapping[str, Any] | None = None,
    in_filters: Mapping[str, Iterable[Any]] | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    from msm.repositories.crud import search_model

    return _operation_rows(
        search_model(
            context,
            model=model,
            filters=dict(filters or {}),
            in_filters={
                key: list(values)
                for key, values in dict(in_filters or {}).items()
            },
            limit=limit,
        )
    )


def _require_single_row(rows: list[dict[str, Any]], *, label: str) -> dict[str, Any]:
    if len(rows) != 1:
        raise AssertionError(f"Expected one {label} row, found {len(rows)}.")
    return rows[0]


def _load_asset_by_unique_identifier(unique_identifier: str) -> Any:
    from msm.api.assets import Asset

    rows = _search_model_rows(
        Asset._active_context(),
        model=Asset.__table__,
        filters={"unique_identifier": unique_identifier},
        limit=2,
    )
    return Asset.model_validate(
        _require_single_row(rows, label=f"AssetTable {unique_identifier!r}")
    )


def _load_assets_by_uid(asset_uids: Iterable[uuid.UUID | str]) -> dict[uuid.UUID, Any]:
    from msm.api.assets import Asset

    normalized_uids = sorted({_coerce_uuid(asset_uid) for asset_uid in asset_uids}, key=str)
    if not normalized_uids:
        return {}
    rows = _search_model_rows(
        Asset._active_context(),
        model=Asset.__table__,
        in_filters={"uid": normalized_uids},
        limit=max(500, len(normalized_uids)),
    )
    return {
        _coerce_uuid(asset.uid): asset
        for asset in (Asset.model_validate(row) for row in rows)
    }


def _load_index_by_unique_identifier(unique_identifier: str) -> Any:
    from msm.api.indices import Index

    rows = _search_model_rows(
        Index._active_context(),
        model=Index.__table__,
        filters={"unique_identifier": unique_identifier},
        limit=2,
    )
    return Index.model_validate(
        _require_single_row(rows, label=f"IndexTable {unique_identifier!r}")
    )


def _load_future_detail_by_asset_uid(asset_uid: uuid.UUID | str) -> dict[str, Any]:
    from msm.api.derivatives import Future
    from msm.models import FutureAssetDetailsTable

    rows = _search_model_rows(
        Future._active_context(),
        model=FutureAssetDetailsTable,
        filters={"asset_uid": _coerce_uuid(asset_uid)},
        limit=2,
    )
    return _require_single_row(rows, label=f"FutureAssetDetailsTable asset_uid={asset_uid!s}")


def _load_characteristics_by_asset_unique_identifier(
    asset_unique_identifier: str,
    *,
    futures_runtime: Any,
) -> BinanceAssetCharacteristics:
    context = ensure_binance_asset_characteristics_context(
        futures_runtime=futures_runtime,
    )
    rows = _search_model_rows(
        context,
        model=BinanceAssetCharacteristicsTable,
        filters={"asset_unique_identifier": asset_unique_identifier},
        limit=2,
    )
    return BinanceAssetCharacteristics.model_validate(
        _require_single_row(
            rows,
            label=f"BinanceAssetCharacteristics {asset_unique_identifier!r}",
        )
    )


def _normalize_decimal(value: Any) -> Decimal:
    return Decimal(str(value))


def _normalize_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def _assert_equal(label: str, actual: Any, expected: Any) -> None:
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}.")


def _create_futures_runtime(*, include_categories: bool = False) -> Any:
    try:
        return create_futures_markets_runtime(include_categories=include_categories)
    except Exception as exc:
        if (
            "default data source" in str(exc)
            and not os.getenv(BINANCE_MARKETS_DATA_SOURCE_UID_ENV)
        ):
            raise RuntimeError(
                "Authenticated futures validation requires a dynamic table data source. "
                f"Set {BINANCE_MARKETS_DATA_SOURCE_UID_ENV}=<data-source-uid> or run in "
                "a Main Sequence pod/session that has a default data source."
            ) from exc
        raise


def _validate_contract_rows(
    *,
    contract: Any,
    futures_by_unique_identifier: Mapping[str, Any],
    currency_assets_by_unique_identifier: Mapping[str, Any],
    indexes_by_unique_identifier: Mapping[str, Any],
    expected_asset_family: str,
    futures_runtime: Any,
) -> dict[str, Any]:
    payload = build_future_upsert_payload(
        contract,
        currency_assets_by_unique_identifier=currency_assets_by_unique_identifier,
        indexes_by_unique_identifier=indexes_by_unique_identifier,
    )
    future = futures_by_unique_identifier[contract.unique_identifier]
    asset = _load_asset_by_unique_identifier(contract.unique_identifier)
    _assert_equal("AssetTable.uid", _coerce_uuid(asset.uid), _coerce_uuid(future.uid))
    _assert_equal("AssetTable.asset_type", asset.asset_type, "future")

    index_definition = build_binance_underlying_index_definition(contract)
    index = _load_index_by_unique_identifier(index_definition.unique_identifier)
    _assert_equal("IndexTable.uid", _coerce_uuid(index.uid), _coerce_uuid(payload["underlying_index_uid"]))
    _assert_equal("IndexTable.provider", index.provider, index_definition.provider)
    for key, expected_value in index_definition.metadata_json.items():
        actual_value = (index.metadata_json or {}).get(key)
        _assert_equal(f"IndexTable.metadata_json[{key!r}]", actual_value, expected_value)

    margin_unique_identifier = shared_currency_reference_unique_identifier(
        contract.margin_asset_symbol
    )
    margin_asset = _load_asset_by_unique_identifier(margin_unique_identifier)
    _assert_equal("Margin AssetTable.asset_type", margin_asset.asset_type, "currency")

    detail = _load_future_detail_by_asset_uid(asset.uid)
    _assert_equal("FutureAssetDetailsTable.kind", detail["kind"], payload["kind"])
    _assert_equal(
        "FutureAssetDetailsTable.underlying_index_uid",
        _coerce_uuid(detail["underlying_index_uid"]),
        _coerce_uuid(payload["underlying_index_uid"]),
    )
    _assert_equal("FutureAssetDetailsTable.quote_unit", detail["quote_unit"], payload["quote_unit"])
    _assert_equal(
        "FutureAssetDetailsTable.settlement_asset",
        _coerce_uuid(detail["settlement_asset"]),
        _coerce_uuid(payload["settlement_asset"]),
    )
    _assert_equal(
        "FutureAssetDetailsTable.margin_asset",
        _coerce_uuid(detail["margin_asset"]),
        _coerce_uuid(payload["margin_asset"]),
    )
    _assert_equal(
        "FutureAssetDetailsTable.settlement_model",
        detail["settlement_model"],
        payload["settlement_model"],
    )
    _assert_equal(
        "FutureAssetDetailsTable.settlement_method",
        detail["settlement_method"],
        payload["settlement_method"],
    )
    _assert_equal(
        "FutureAssetDetailsTable.contract_size",
        _normalize_decimal(detail["contract_size"]),
        _normalize_decimal(payload["contract_size"]),
    )
    _assert_equal(
        "FutureAssetDetailsTable.contract_unit",
        detail["contract_unit"],
        payload["contract_unit"],
    )
    _assert_equal(
        "FutureAssetDetailsTable.expires_at",
        _normalize_timestamp(detail.get("expires_at")),
        _normalize_timestamp(payload.get("expires_at")),
    )
    _assert_equal(
        "FutureAssetDetailsTable.settles_at",
        _normalize_timestamp(detail.get("settles_at")),
        _normalize_timestamp(payload.get("settles_at")),
    )

    characteristics = _load_characteristics_by_asset_unique_identifier(
        contract.unique_identifier,
        futures_runtime=futures_runtime,
    )
    _assert_equal(
        "BinanceAssetCharacteristics.asset_uid",
        _coerce_uuid(characteristics.asset_uid),
        _coerce_uuid(asset.uid),
    )
    _assert_equal(
        "BinanceAssetCharacteristics.asset_family",
        characteristics.asset_family,
        expected_asset_family,
    )
    _assert_equal(
        "BinanceAssetCharacteristics.binance_symbol",
        characteristics.binance_symbol,
        contract.symbol,
    )
    _assert_equal(
        "BinanceAssetCharacteristics.margin_asset_unique_identifier",
        characteristics.margin_asset_unique_identifier,
        margin_unique_identifier,
    )
    _assert_equal(
        "BinanceAssetCharacteristics.underlying_index_unique_identifier",
        characteristics.underlying_index_unique_identifier,
        index_definition.unique_identifier,
    )

    return {
        "unique_identifier": contract.unique_identifier,
        "asset_uid": str(asset.uid),
        "asset_type": asset.asset_type,
        "index_unique_identifier": index.unique_identifier,
        "index_uid": str(index.uid),
        "future_kind": detail["kind"],
        "settlement_model": detail["settlement_model"],
        "contract_size": str(detail["contract_size"]),
        "contract_unit": detail["contract_unit"],
        "binance_symbol": characteristics.binance_symbol,
        "asset_family": characteristics.asset_family,
    }


def _register_and_validate_plan(
    *,
    label: str,
    plan: Any,
    expected_asset_family: str,
) -> dict[str, Any]:
    resolution = resolve_binance_futures_registration_plan(plan)
    if resolution.has_conflicts:
        raise RuntimeError(
            f"Conflicting existing ms-markets rows were found for {label}:\n"
            + json.dumps(
                resolution.conflicting_assets_by_unique_identifier,
                indent=2,
                sort_keys=True,
                default=_json_default,
            )
        )

    results = register_binance_futures_assets(
        plan=plan,
        registration_resolution=resolution,
    )
    futures_runtime = _create_futures_runtime()
    contracts = _contracts_from_plan(plan)
    validated_contracts = [
        _validate_contract_rows(
            contract=contract,
            futures_by_unique_identifier=results["futures"],
            currency_assets_by_unique_identifier=results["currency_references"],
            indexes_by_unique_identifier=results["underlying_indexes"],
            expected_asset_family=expected_asset_family,
            futures_runtime=futures_runtime,
        )
        for contract in contracts
    ]
    return {
        "label": label,
        "plan_summary": plan.summary(),
        "resolution_summary": resolution.summary(),
        "validated_contracts": validated_contracts,
    }


def _load_category_and_memberships(
    category_unique_identifier: str,
) -> tuple[Any, list[dict[str, Any]]]:
    from msm.api.assets import AssetCategory, AssetCategoryMembership

    category_rows = _search_model_rows(
        AssetCategory._active_context(),
        model=AssetCategory.__table__,
        filters={"unique_identifier": category_unique_identifier},
        limit=2,
    )
    category = AssetCategory.model_validate(
        _require_single_row(
            category_rows,
            label=f"AssetCategoryTable {category_unique_identifier!r}",
        )
    )
    membership_rows = _search_model_rows(
        AssetCategoryMembership._active_context(),
        model=AssetCategoryMembership.__table__,
        filters={"category_uid": _coerce_uuid(category.uid)},
        limit=500,
    )
    return category, membership_rows


def _run_and_validate_top_n_category(
    *,
    top_n: int,
    quote_asset: str,
    force_refresh_top_n_market_cap_state: bool,
    required_asset_uid: uuid.UUID | str,
) -> dict[str, Any]:
    emitted_lines: list[str] = []
    run_top_market_cap_registration(
        request=TopMarketCapRegistrationRequest(
            asset_class=USDM_FUTURE_ASSET_CLASS,
            top_n=top_n,
            quote_asset=quote_asset,
            attach_pricing_details=False,
            force_refresh_top_n_market_cap_state=force_refresh_top_n_market_cap_state,
        ),
        emit=emitted_lines.append,
    )
    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=top_n,
        asset_type=USDM_FUTURE_ASSET_CLASS,
        quote_asset=quote_asset,
    )
    category, membership_rows = _load_category_and_memberships(category_unique_identifier)
    asset_uids = [_coerce_uuid(row["asset_uid"]) for row in membership_rows]
    if not asset_uids:
        raise AssertionError(
            f"Top-N futures category {category_unique_identifier!r} has no memberships."
        )

    required_uid = _coerce_uuid(required_asset_uid)
    if required_uid not in asset_uids:
        raise AssertionError(
            f"Top-N futures category {category_unique_identifier!r} does not include "
            f"the validated USD-M perpetual asset_uid={required_uid!s}."
        )

    assets_by_uid = _load_assets_by_uid(asset_uids)
    wrong_type_assets = {
        str(asset_uid): asset.asset_type
        for asset_uid, asset in assets_by_uid.items()
        if asset.asset_type != "future"
    }
    if wrong_type_assets:
        raise AssertionError(
            "Top-N futures category contains non-future AssetTable rows: "
            f"{wrong_type_assets!r}."
        )

    return {
        "category_unique_identifier": category.unique_identifier,
        "category_uid": str(category.uid),
        "membership_count": len(asset_uids),
        "asset_uids": [str(asset_uid) for asset_uid in asset_uids],
        "captured_cli_output_lines": len(emitted_lines),
    }


def _build_secondary_plan(args: argparse.Namespace) -> tuple[str, Any, str] | None:
    if args.secondary_family == "none":
        return None
    if args.secondary_family == "coinm":
        return (
            "COIN-M contract",
            build_single_coinm_registration_plan(args.coinm_contract),
            BINANCE_COINM_FUTURES_ASSET_FAMILY,
        )
    if args.secondary_family == "usdm-delivery":
        return (
            "USD-M delivery contract",
            build_single_usdm_delivery_registration_plan(args.usdm_delivery_contract),
            BINANCE_USDM_FUTURES_ASSET_FAMILY,
        )
    raise ValueError(f"Unsupported secondary family: {args.secondary_family!r}.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run authenticated ADR 0004 validation for Binance futures registration "
            "against ms-markets Asset, Index, FutureDetails, sidecar, and category rows."
        )
    )
    parser.add_argument(
        "--usdm-symbol",
        default="BTC/USDT",
        help="USD-M perpetual selector to register and verify.",
    )
    parser.add_argument(
        "--secondary-family",
        choices=["coinm", "usdm-delivery", "none"],
        default="coinm",
        help="Secondary futures family to validate before closing the broader ADR.",
    )
    parser.add_argument(
        "--coinm-contract",
        default="BTCUSD_PERP",
        help="COIN-M selector used when --secondary-family=coinm.",
    )
    parser.add_argument(
        "--usdm-delivery-contract",
        default="BTCUSDT_260626",
        help="USD-M delivery selector used when --secondary-family=usdm-delivery.",
    )
    parser.add_argument(
        "--top-n",
        type=int,
        default=10,
        help="Top-N market-cap size for USD-M category validation.",
    )
    parser.add_argument(
        "--quote-asset",
        default="USDT",
        help="Quote asset for the top-N USD-M category validation.",
    )
    parser.add_argument(
        "--force-refresh-top-n-market-cap-state",
        action="store_true",
        help="Refresh the market-cap artifact before top-N category validation.",
    )
    return parser


def main(
    argv: list[str] | None = None,
    *,
    emit: Callable[[str], None] = print,
) -> None:
    args = build_parser().parse_args(argv)
    _create_futures_runtime(include_categories=True)

    usdm_plan = build_single_usdm_perpetual_registration_plan(args.usdm_symbol)
    usdm_validation = _register_and_validate_plan(
        label="USD-M perpetual",
        plan=usdm_plan,
        expected_asset_family=BINANCE_USDM_FUTURES_ASSET_FAMILY,
    )

    secondary = _build_secondary_plan(args)
    secondary_validation: dict[str, Any] | None = None
    if secondary is not None:
        label, plan, expected_asset_family = secondary
        secondary_validation = _register_and_validate_plan(
            label=label,
            plan=plan,
            expected_asset_family=expected_asset_family,
        )

    usdm_asset_uid = usdm_validation["validated_contracts"][0]["asset_uid"]
    category_validation = _run_and_validate_top_n_category(
        top_n=args.top_n,
        quote_asset=args.quote_asset,
        force_refresh_top_n_market_cap_state=args.force_refresh_top_n_market_cap_state,
        required_asset_uid=usdm_asset_uid,
    )

    emit(
        json.dumps(
            {
                "status": "passed",
                "usdm_perpetual": usdm_validation,
                "secondary_contract": secondary_validation,
                "top_n_category": category_validation,
            },
            indent=2,
            sort_keys=True,
            default=_json_default,
        )
    )


if __name__ == "__main__":
    main()
