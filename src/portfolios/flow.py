"""One-command market-cap portfolio flow — create the category if missing, then build (ADR 0008).

`portfolio mkcap top_50` enters here. It only does the **registry** work the DataNode graph can't do
for us — ensure the market-cap `AssetCategory` + its top-N assets exist (create only if missing) — then
calls `build_market_cap_portfolio`, which explicitly updates the source bars before the market-cap
series and ms-markets signal/NAV graph run.

Heavy ms-markets imports are deferred so this module imports offline.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Callable

from .builder import PortfolioBuildResult, build_market_cap_portfolio
from .config import DEFAULT_NUM_TOP_ASSETS, DEFAULT_PORTFOLIO_FREQUENCY_ID

EmitFn = Callable[[str], None]


def resolve_category_asset_identifiers(
    category_unique_identifier: str,
    *,
    asset_class: str,
) -> list[str] | None:
    """Member assets' ``unique_identifier``s for a market-cap category, or ``None`` if it doesn't exist.

    Class-agnostic (spot or USD-M futures): both are ms-markets ``AssetCategory`` rows, so resolve via
    the msm catalog (`AssetCategory` + `AssetCategoryMembership` + `search_model`), attaching the runtime
    that matches the asset class. Returns ``[]`` for an existing-but-empty category.
    """

    from ..registration.top_market_cap import SPOT_ASSET_CLASS

    from ..assets.msm_runtime import (
        create_futures_markets_runtime,
        create_spot_markets_runtime,
    )

    if asset_class == SPOT_ASSET_CLASS:
        create_spot_markets_runtime(include_categories=True)
    else:
        create_futures_markets_runtime(include_categories=True)

    from msm.api.assets import Asset, AssetCategory, AssetCategoryMembership
    from msm.api.base import operation_result_rows
    from msm.repositories.crud import search_model

    category = AssetCategory.get_by_unique_identifier(category_unique_identifier)
    if category is None:
        return None
    memberships = AssetCategoryMembership.filter(
        category_uid=category.uid, limit=10_000
    )
    asset_uids = [str(m.asset_uid) for m in memberships]
    if not asset_uids:
        return []
    result = search_model(
        Asset._active_context(),
        model=Asset.__table__,
        in_filters={"uid": asset_uids},
        limit=max(500, len(asset_uids)),
    )
    return [
        str(Asset.model_validate(row).unique_identifier)
        for row in operation_result_rows(result)
    ]


def create_market_cap_portfolio_full(
    *,
    asset_class: str,
    top_n: int,
    quote_asset: str = "USDT",
    frequency_id: str = DEFAULT_PORTFOLIO_FREQUENCY_ID,
    exclude_stablecoins: bool = True,
    refresh: bool = False,
    emit: EmitFn | None = None,
) -> PortfolioBuildResult:
    """Full flow: ensure the market-cap category + assets exist (create if missing), then build.

    The category + assets are registry entities (not DataNodes), so they're created here via the existing
    top-market-cap registration. The builder then explicitly updates source bars before running the
    market-cap series, signal, weights, and NAV DataNodes.
    """

    from ..market_universe import build_top_market_cap_asset_category_unique_identifier
    from ..registration.top_market_cap import (
        TopMarketCapRegistrationRequest,
        run_top_market_cap_registration,
    )

    category_unique_identifier = build_top_market_cap_asset_category_unique_identifier(
        top_n=top_n,
        asset_type=asset_class,
        quote_asset=quote_asset,
    )

    members: Sequence[str] | None = resolve_category_asset_identifiers(
        category_unique_identifier, asset_class=asset_class
    )

    # Create only if missing/empty (idempotent); --refresh forces re-registration.
    if refresh or not members:
        run_top_market_cap_registration(
            TopMarketCapRegistrationRequest(
                asset_class=asset_class,
                top_n=top_n,
                quote_asset=quote_asset,
                exclude_stablecoins=exclude_stablecoins,
            )
        )
        members = resolve_category_asset_identifiers(
            category_unique_identifier, asset_class=asset_class
        )

    if not members:
        raise ValueError(
            f"Market-cap category {category_unique_identifier!r} has no members after registration "
            "(no matching Binance pairs for the requested top-N universe)."
        )

    return build_market_cap_portfolio(
        category_unique_identifier,
        frequency_id=frequency_id,
        num_top_assets=top_n,
        asset_identifiers=list(members),
        emit=emit,
    )


# Back-compat private alias (the resolver was module-private before it was promoted for examples).
_resolve_category_asset_identifiers = resolve_category_asset_identifiers


__all__ = ["create_market_cap_portfolio_full", "resolve_category_asset_identifiers"]
