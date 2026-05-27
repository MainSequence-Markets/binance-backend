from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from ..settings import (
    BINANCE_FUTURES_MARKET_TYPE,
    BINANCE_FUTURES_TYPE,
    BINANCE_FUTURES_UID_SUFFIX,
    BINANCE_FUTURES_VENUE,
)
from .binance_spot import build_spot_pair_unique_identifier
from .binance_spot_source import (
    fetch_binance_spot_exchange_info,
    load_binance_spot_symbols,
)
from .binance_usdm_futures_source import (
    BinanceUsdmAssetInfo,
    BinanceUsdmPerpetualSymbol,
    fetch_binance_usdm_futures_exchange_info,
    find_binance_usdm_perpetual_symbol,
    load_binance_usdm_asset_info,
    load_binance_usdm_perpetual_symbols,
)

class BinanceUsdmAssetKind(StrEnum):
    CURRENCY = "currency"
    USDM_FUTURE = "usdm_future"


class BinanceUsdmPricingConfiguration(BaseModel):
    asset_kind: BinanceUsdmAssetKind
    venue: str = BINANCE_FUTURES_VENUE
    market_type: str = BINANCE_FUTURES_MARKET_TYPE
    futures_type: str = BINANCE_FUTURES_TYPE
    unique_identifier: str
    base_asset: str
    quote_asset: str | None = None
    margin_asset: str | None = None
    base_asset_symbol: str
    quote_asset_symbol: str | None = None
    margin_asset_symbol: str | None = None
    binance_symbol: str | None = None
    contract_type: str | None = None
    spot_reference_unique_identifier: str | None = None

    def to_backend_payload(
        self,
        *,
        asset_id: int | None = None,
        pricing_details_date: dt.datetime | None = None,
    ) -> dict[str, Any]:
        as_of = pricing_details_date or dt.datetime.now(dt.timezone.utc)
        if as_of.tzinfo is None:
            as_of = as_of.replace(tzinfo=dt.timezone.utc)
        else:
            as_of = as_of.astimezone(dt.timezone.utc)

        instrument_payload = {
            "instrument_type": "binance_usdm_future_asset",
            "asset_kind": self.asset_kind.value,
            "venue": self.venue,
            "market_type": self.market_type,
            "futures_type": self.futures_type,
            "unique_identifier": self.unique_identifier,
            "base_asset": self.base_asset,
            "quote_asset": self.quote_asset,
            "margin_asset": self.margin_asset,
            "base_asset_symbol": self.base_asset_symbol,
            "quote_asset_symbol": self.quote_asset_symbol,
            "margin_asset_symbol": self.margin_asset_symbol,
            "binance_symbol": self.binance_symbol,
            "contract_type": self.contract_type,
            "spot_reference_unique_identifier": self.spot_reference_unique_identifier,
        }
        if asset_id is not None:
            instrument_payload["main_sequence_asset_id"] = asset_id

        return {
            "instrument": instrument_payload,
            "pricing_details_date": as_of.timestamp(),
        }


class BinanceUsdmCurrencyAssetDefinition(BaseModel):
    asset_symbol: str
    unique_identifier: str
    is_margin_asset: bool
    margin_available: bool | None = None
    auto_asset_exchange: str | None = None
    pricing_configuration: BinanceUsdmPricingConfiguration

    def to_mainsequence_payload(self) -> dict[str, Any]:
        constants = _load_markets_constants()
        return {
            "unique_identifier": self.unique_identifier,
            "is_tradable": False,
            "security_type": constants.FIGI_SECURITY_TYPE_CRYPTO,
            "security_type_2": constants.FIGI_SECURITY_TYPE_2_CRYPTO,
            "security_market_sector": constants.FIGI_MARKET_SECTOR_CURNCY,
            "snapshot": {
                "name": f"Binance Futures Currency {self.asset_symbol}",
                "ticker": self.asset_symbol,
                "exchange_code": constants.BINANCE_FUTURES_EV_SYMBOL,
                "asset_ticker_group_id": self.asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_FUTURES_VENUE,
                    "market_type": BINANCE_FUTURES_MARKET_TYPE,
                    "asset_kind": BinanceUsdmAssetKind.CURRENCY.value,
                    "is_margin_asset": self.is_margin_asset,
                    "margin_available": self.margin_available,
                    "auto_asset_exchange": self.auto_asset_exchange,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceUsdmPerpetualAssetDefinition(BaseModel):
    symbol: str
    pair: str
    status: str
    unique_identifier: str
    base_asset_symbol: str
    quote_asset_symbol: str
    margin_asset_symbol: str
    base_asset_unique_identifier: str
    quote_asset_unique_identifier: str
    margin_asset_unique_identifier: str
    contract_type: str
    delivery_date: dt.datetime | None = None
    onboard_date: dt.datetime | None = None
    underlying_type: str | None = None
    underlying_sub_type: list[str] = Field(default_factory=list)
    spot_reference_unique_identifier: str | None = None
    pricing_configuration: BinanceUsdmPricingConfiguration

    def to_mainsequence_payload(self) -> dict[str, Any]:
        constants = _load_markets_constants()
        ticker = f"{self.base_asset_symbol}/{self.quote_asset_symbol}"
        return {
            "unique_identifier": self.unique_identifier,
            "is_tradable": self.status == "TRADING",
            "security_type": constants.FIGI_SECURITY_TYPE_GENERIC_CURRENCY_FUTURE,
            "security_type_2": constants.FIGI_SECURITY_TYPE_2_PERPETUAL,
            "security_market_sector": constants.FIGI_MARKET_SECTOR_CURNCY,
            "snapshot": {
                "name": f"{ticker} PERPETUAL",
                "ticker": ticker,
                "exchange_code": constants.BINANCE_FUTURES_EV_SYMBOL,
                "asset_ticker_group_id": self.base_asset_symbol[:12],
                "venue_specific_properties": {
                    "venue": BINANCE_FUTURES_VENUE,
                    "market_type": BINANCE_FUTURES_MARKET_TYPE,
                    "futures_type": BINANCE_FUTURES_TYPE,
                    "asset_kind": BinanceUsdmAssetKind.USDM_FUTURE.value,
                    "binance_symbol": self.symbol,
                    "pair": self.pair,
                    "status": self.status,
                    "contract_type": self.contract_type,
                    "base_asset": self.base_asset_unique_identifier,
                    "quote_asset": self.quote_asset_unique_identifier,
                    "margin_asset": self.margin_asset_unique_identifier,
                    "underlying_type": self.underlying_type,
                    "underlying_sub_type": self.underlying_sub_type,
                    "delivery_date": (
                        self.delivery_date.isoformat() if self.delivery_date else None
                    ),
                    "onboard_date": self.onboard_date.isoformat() if self.onboard_date else None,
                    "spot_reference_unique_identifier": self.spot_reference_unique_identifier,
                    "pricing_configuration": self.pricing_configuration.model_dump(
                        mode="json",
                        exclude_none=True,
                    ),
                },
            },
        }


class BinanceUsdmFuturesRegistrationPlan(BaseModel):
    generated_at: dt.datetime = Field(
        default_factory=lambda: dt.datetime.now(dt.timezone.utc),
    )
    futures_type: str = BINANCE_FUTURES_TYPE
    currencies: list[BinanceUsdmCurrencyAssetDefinition]
    perpetuals: list[BinanceUsdmPerpetualAssetDefinition]

    def summary(self) -> dict[str, int]:
        return {
            "currency_assets": len(self.currencies),
            "usdm_perpetuals": len(self.perpetuals),
        }

    def pricing_configurations(self) -> dict[str, BinanceUsdmPricingConfiguration]:
        configs = {asset.unique_identifier: asset.pricing_configuration for asset in self.currencies}
        configs.update({asset.unique_identifier: asset.pricing_configuration for asset in self.perpetuals})
        return configs


class BinanceUsdmFuturesRegistrationResolution(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    existing_currency_ids_by_unique_identifier: dict[str, int | None] = Field(default_factory=dict)
    missing_currencies: list[BinanceUsdmCurrencyAssetDefinition] = Field(default_factory=list)
    existing_perpetual_ids_by_unique_identifier: dict[str, int | None] = Field(default_factory=dict)
    missing_perpetuals: list[BinanceUsdmPerpetualAssetDefinition] = Field(default_factory=list)
    existing_assets_by_unique_identifier: dict[str, Any] = Field(default_factory=dict, exclude=True)

    def summary(self) -> dict[str, int]:
        return {
            "existing_currency_assets": len(self.existing_currency_ids_by_unique_identifier),
            "currency_assets_to_create": len(self.missing_currencies),
            "existing_usdm_perpetuals": len(self.existing_perpetual_ids_by_unique_identifier),
            "usdm_perpetuals_to_create": len(self.missing_perpetuals),
        }


def build_futures_currency_unique_identifier(asset_symbol: str) -> str:
    return f"{asset_symbol.upper()}{BINANCE_FUTURES_UID_SUFFIX}"


def build_usdm_perpetual_unique_identifier(base_asset_symbol: str, quote_asset_symbol: str) -> str:
    return f"{base_asset_symbol.upper()}/{quote_asset_symbol.upper()}{BINANCE_FUTURES_UID_SUFFIX}"


def _load_markets_constants() -> Any:
    from mainsequence.client.utils import MARKETS_CONSTANTS

    try:
        _ = MARKETS_CONSTANTS.BINANCE_FUTURES_EV_SYMBOL
        return MARKETS_CONSTANTS
    except Exception as exc:  # pragma: no cover - depends on external auth state.
        raise RuntimeError(
            "Unable to load MainSequence MARKETS_CONSTANTS. Refresh the token and load "
            "the project MAINSEQUENCE_* environment variables before building Binance "
            "USDM futures payloads."
        ) from exc


def _build_currency_definition(
    asset_symbol: str,
    *,
    asset_info_by_symbol: dict[str, BinanceUsdmAssetInfo],
) -> BinanceUsdmCurrencyAssetDefinition:
    upper_symbol = asset_symbol.upper()
    unique_identifier = build_futures_currency_unique_identifier(upper_symbol)
    asset_info = asset_info_by_symbol.get(upper_symbol)
    pricing_configuration = BinanceUsdmPricingConfiguration(
        asset_kind=BinanceUsdmAssetKind.CURRENCY,
        unique_identifier=unique_identifier,
        base_asset=unique_identifier,
        base_asset_symbol=upper_symbol,
        margin_asset=unique_identifier if asset_info else None,
        margin_asset_symbol=upper_symbol if asset_info else None,
    )
    return BinanceUsdmCurrencyAssetDefinition(
        asset_symbol=upper_symbol,
        unique_identifier=unique_identifier,
        is_margin_asset=asset_info is not None,
        margin_available=asset_info.margin_available if asset_info else None,
        auto_asset_exchange=asset_info.auto_asset_exchange if asset_info else None,
        pricing_configuration=pricing_configuration,
    )


def _spot_pair_lookup(spot_exchange_info: dict[str, Any] | None) -> dict[str, str]:
    if spot_exchange_info is None:
        return {}

    spot_symbols = load_binance_spot_symbols(spot_exchange_info)
    return {
        symbol.symbol.upper(): build_spot_pair_unique_identifier(
            symbol.base_asset,
            symbol.quote_asset,
        )
        for symbol in spot_symbols
    }


def _build_perpetual_definition(
    symbol: BinanceUsdmPerpetualSymbol,
    *,
    currency_identifier_map: dict[str, str],
    spot_pairs_by_symbol: dict[str, str],
) -> BinanceUsdmPerpetualAssetDefinition:
    base_symbol = symbol.base_asset.upper()
    quote_symbol = symbol.quote_asset.upper()
    margin_symbol = symbol.margin_asset.upper()
    unique_identifier = build_usdm_perpetual_unique_identifier(base_symbol, quote_symbol)

    spot_reference_unique_identifier = spot_pairs_by_symbol.get(symbol.pair.upper())

    pricing_configuration = BinanceUsdmPricingConfiguration(
        asset_kind=BinanceUsdmAssetKind.USDM_FUTURE,
        unique_identifier=unique_identifier,
        base_asset=currency_identifier_map[base_symbol],
        quote_asset=currency_identifier_map[quote_symbol],
        margin_asset=currency_identifier_map[margin_symbol],
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        margin_asset_symbol=margin_symbol,
        binance_symbol=symbol.symbol,
        contract_type=symbol.contract_type,
        spot_reference_unique_identifier=spot_reference_unique_identifier,
    )
    return BinanceUsdmPerpetualAssetDefinition(
        symbol=symbol.symbol,
        pair=symbol.pair,
        status=symbol.status,
        unique_identifier=unique_identifier,
        base_asset_symbol=base_symbol,
        quote_asset_symbol=quote_symbol,
        margin_asset_symbol=margin_symbol,
        base_asset_unique_identifier=currency_identifier_map[base_symbol],
        quote_asset_unique_identifier=currency_identifier_map[quote_symbol],
        margin_asset_unique_identifier=currency_identifier_map[margin_symbol],
        contract_type=symbol.contract_type,
        delivery_date=symbol.delivery_date,
        onboard_date=symbol.onboard_date,
        underlying_type=symbol.underlying_type,
        underlying_sub_type=symbol.underlying_sub_type,
        spot_reference_unique_identifier=spot_reference_unique_identifier,
        pricing_configuration=pricing_configuration,
    )


def build_binance_usdm_futures_registration_plan(
    futures_exchange_info: dict[str, Any] | None = None,
    *,
    spot_exchange_info: dict[str, Any] | None = None,
) -> BinanceUsdmFuturesRegistrationPlan:
    futures_exchange_info = futures_exchange_info or fetch_binance_usdm_futures_exchange_info()
    if spot_exchange_info is None:
        spot_exchange_info = fetch_binance_spot_exchange_info()

    perpetual_symbols = load_binance_usdm_perpetual_symbols(futures_exchange_info)
    asset_info_by_symbol = load_binance_usdm_asset_info(futures_exchange_info)

    currency_symbols = sorted(
        set(asset_info_by_symbol)
        | {symbol.base_asset.upper() for symbol in perpetual_symbols}
        | {symbol.quote_asset.upper() for symbol in perpetual_symbols}
        | {symbol.margin_asset.upper() for symbol in perpetual_symbols}
    )
    currencies = [
        _build_currency_definition(
            asset_symbol,
            asset_info_by_symbol=asset_info_by_symbol,
        )
        for asset_symbol in currency_symbols
    ]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    spot_pairs_by_symbol = _spot_pair_lookup(spot_exchange_info)

    perpetuals = [
        _build_perpetual_definition(
            symbol,
            currency_identifier_map=currency_identifier_map,
            spot_pairs_by_symbol=spot_pairs_by_symbol,
        )
        for symbol in perpetual_symbols
    ]
    return BinanceUsdmFuturesRegistrationPlan(
        currencies=currencies,
        perpetuals=perpetuals,
    )


def build_usdm_futures_registration_plan_for_symbols(
    perpetual_symbols: list[BinanceUsdmPerpetualSymbol],
    futures_exchange_info: dict[str, Any] | None = None,
    *,
    spot_exchange_info: dict[str, Any] | None = None,
) -> BinanceUsdmFuturesRegistrationPlan:
    if not perpetual_symbols:
        raise ValueError("At least one Binance USDM perpetual symbol is required to build a registration plan.")

    futures_exchange_info = futures_exchange_info or fetch_binance_usdm_futures_exchange_info()
    if spot_exchange_info is None:
        spot_exchange_info = fetch_binance_spot_exchange_info()

    asset_info_by_symbol = load_binance_usdm_asset_info(futures_exchange_info)
    currency_symbols = sorted(
        {
            symbol.base_asset.upper()
            for symbol in perpetual_symbols
        }
        | {
            symbol.quote_asset.upper()
            for symbol in perpetual_symbols
        }
        | {
            symbol.margin_asset.upper()
            for symbol in perpetual_symbols
        }
    )
    currencies = [
        _build_currency_definition(
            asset_symbol,
            asset_info_by_symbol=asset_info_by_symbol,
        )
        for asset_symbol in currency_symbols
    ]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    spot_pairs_by_symbol = _spot_pair_lookup(spot_exchange_info)

    perpetuals = [
        _build_perpetual_definition(
            symbol,
            currency_identifier_map=currency_identifier_map,
            spot_pairs_by_symbol=spot_pairs_by_symbol,
        )
        for symbol in perpetual_symbols
    ]
    return BinanceUsdmFuturesRegistrationPlan(
        currencies=currencies,
        perpetuals=perpetuals,
    )


def build_single_usdm_perpetual_registration_plan(
    pair: str,
    futures_exchange_info: dict[str, Any] | None = None,
    *,
    spot_exchange_info: dict[str, Any] | None = None,
) -> BinanceUsdmFuturesRegistrationPlan:
    futures_exchange_info = futures_exchange_info or fetch_binance_usdm_futures_exchange_info()
    if spot_exchange_info is None:
        spot_exchange_info = fetch_binance_spot_exchange_info()

    target_symbol = find_binance_usdm_perpetual_symbol(
        pair,
        exchange_info=futures_exchange_info,
    )
    asset_info_by_symbol = load_binance_usdm_asset_info(futures_exchange_info)
    currency_symbols = sorted(
        {
            target_symbol.base_asset.upper(),
            target_symbol.quote_asset.upper(),
            target_symbol.margin_asset.upper(),
        }
        | ({target_symbol.margin_asset.upper()} if target_symbol.margin_asset else set())
    )
    currencies = [
        _build_currency_definition(
            asset_symbol,
            asset_info_by_symbol=asset_info_by_symbol,
        )
        for asset_symbol in currency_symbols
    ]
    currency_identifier_map = {
        currency.asset_symbol: currency.unique_identifier for currency in currencies
    }
    spot_pairs_by_symbol = _spot_pair_lookup(spot_exchange_info)
    perpetual = _build_perpetual_definition(
        target_symbol,
        currency_identifier_map=currency_identifier_map,
        spot_pairs_by_symbol=spot_pairs_by_symbol,
    )
    return BinanceUsdmFuturesRegistrationPlan(
        currencies=currencies,
        perpetuals=[perpetual],
    )


def _load_mainsequence_client() -> Any:
    import mainsequence.client as msc

    return msc


def _query_existing_assets_by_unique_identifier(
    unique_identifiers: list[str],
    *,
    timeout: float | None = None,
) -> dict[str, Any]:
    if not unique_identifiers:
        return {}

    msc = _load_mainsequence_client()
    query_identifiers = sorted(set(unique_identifiers))
    existing_assets = msc.Asset.query(
        unique_identifier__in=query_identifiers,
        per_page=min(500, len(query_identifiers)),
        timeout=timeout,
    )
    return {asset.unique_identifier: asset for asset in existing_assets}


def resolve_binance_usdm_futures_registration_plan(
    plan: BinanceUsdmFuturesRegistrationPlan,
    *,
    timeout: float | None = None,
) -> BinanceUsdmFuturesRegistrationResolution:
    existing_assets_by_uid = _query_existing_assets_by_unique_identifier(
        [asset.unique_identifier for asset in plan.currencies]
        + [asset.unique_identifier for asset in plan.perpetuals],
        timeout=timeout,
    )

    existing_currency_ids_by_uid: dict[str, int | None] = {}
    missing_currencies: list[BinanceUsdmCurrencyAssetDefinition] = []
    for currency in plan.currencies:
        existing_asset = existing_assets_by_uid.get(currency.unique_identifier)
        if existing_asset is None:
            missing_currencies.append(currency)
            continue
        existing_currency_ids_by_uid[currency.unique_identifier] = existing_asset.id

    existing_perpetual_ids_by_uid: dict[str, int | None] = {}
    missing_perpetuals: list[BinanceUsdmPerpetualAssetDefinition] = []
    for perpetual in plan.perpetuals:
        existing_asset = existing_assets_by_uid.get(perpetual.unique_identifier)
        if existing_asset is None:
            missing_perpetuals.append(perpetual)
            continue
        existing_perpetual_ids_by_uid[perpetual.unique_identifier] = existing_asset.id

    return BinanceUsdmFuturesRegistrationResolution(
        existing_currency_ids_by_unique_identifier=existing_currency_ids_by_uid,
        missing_currencies=missing_currencies,
        existing_perpetual_ids_by_unique_identifier=existing_perpetual_ids_by_uid,
        missing_perpetuals=missing_perpetuals,
        existing_assets_by_unique_identifier=existing_assets_by_uid,
    )


def apply_binance_usdm_pricing_configurations(
    *,
    assets_by_unique_identifier: dict[str, Any],
    plan: BinanceUsdmFuturesRegistrationPlan,
    pricing_details_date: dt.datetime | None = None,
    timeout: float | None = None,
) -> None:
    pricing_configurations = plan.pricing_configurations()
    for unique_identifier, asset in assets_by_unique_identifier.items():
        pricing_configuration = pricing_configurations[unique_identifier]
        asset.add_instrument_pricing_details(
            pricing_configuration.to_backend_payload(
                asset_id=asset.id,
                pricing_details_date=pricing_details_date,
            ),
            timeout=timeout,
        )


def register_binance_usdm_futures_assets(
    plan: BinanceUsdmFuturesRegistrationPlan | None = None,
    *,
    timeout: float | None = None,
    attach_pricing_details: bool = False,
    pricing_details_date: dt.datetime | None = None,
    registration_resolution: BinanceUsdmFuturesRegistrationResolution | None = None,
) -> dict[str, dict[str, Any]]:
    msc = _load_mainsequence_client()
    plan = plan or build_binance_usdm_futures_registration_plan()
    registration_resolution = registration_resolution or resolve_binance_usdm_futures_registration_plan(
        plan,
        timeout=timeout,
    )

    existing_currencies_by_uid = {
        unique_identifier: registration_resolution.existing_assets_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_currency_ids_by_unique_identifier
    }
    existing_perpetuals_by_uid = {
        unique_identifier: registration_resolution.existing_assets_by_unique_identifier[unique_identifier]
        for unique_identifier in registration_resolution.existing_perpetual_ids_by_unique_identifier
    }

    created_currency_assets = (
        msc.Asset.batch_get_or_register_custom_assets(
            [asset.to_mainsequence_payload() for asset in registration_resolution.missing_currencies],
            timeout=timeout,
        )
        if registration_resolution.missing_currencies
        else []
    )
    created_currencies_by_uid = {
        asset.unique_identifier: asset for asset in created_currency_assets
    }

    created_perpetual_assets = (
        msc.Asset.batch_get_or_register_custom_assets(
            [asset.to_mainsequence_payload() for asset in registration_resolution.missing_perpetuals],
            timeout=timeout,
        )
        if registration_resolution.missing_perpetuals
        else []
    )
    created_perpetuals_by_uid = {
        asset.unique_identifier: asset for asset in created_perpetual_assets
    }

    currencies_by_uid = {
        **existing_currencies_by_uid,
        **created_currencies_by_uid,
    }
    perpetuals_by_uid = {
        **existing_perpetuals_by_uid,
        **created_perpetuals_by_uid,
    }

    if attach_pricing_details:
        assets_by_uid = {
            **currencies_by_uid,
            **perpetuals_by_uid,
        }
        apply_binance_usdm_pricing_configurations(
            assets_by_unique_identifier=assets_by_uid,
            plan=plan,
            pricing_details_date=pricing_details_date,
            timeout=timeout,
        )

    return {
        "currencies": currencies_by_uid,
        "perpetuals": perpetuals_by_uid,
        "existing_currencies": existing_currencies_by_uid,
        "created_currencies": created_currencies_by_uid,
        "existing_perpetuals": existing_perpetuals_by_uid,
        "created_perpetuals": created_perpetuals_by_uid,
    }
