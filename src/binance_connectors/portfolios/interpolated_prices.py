"""The interpolated Binance prices that value every portfolio of this connector."""

from __future__ import annotations

from typing import Any

from binance_connectors.market_data import storage_for
from binance_connectors.settings import FAMILY


def resolve_binance_bars_time_index_meta_table_uid(
    *,
    frequency_id: str = "1d",
    feed: str = FAMILY,
    adjustment: str = "raw",
) -> str:
    """Resolve the registered Binance bars table UID for one migrated storage profile."""
    from metatables import TimeIndexMetaTable

    storage = storage_for(frequency_id, feed, adjustment)
    # The physical name identifies a bars table; its namespace and identifier change when the
    # project tables move to `binance-connectors` (docs/operations/markets-api-boundary.md).
    matches = TimeIndexMetaTable.filter_by_body(
        physical_table_name__in=[storage.__table__.name],
        limit=2,
    )
    exact_matches = [
        table for table in matches if table.physical_table_name == storage.__table__.name
    ]
    if len(exact_matches) != 1:
        raise RuntimeError(
            "Expected exactly one registered Binance bars TimeIndexMetaTable for "
            f"{storage.__table__.name}; found {len(exact_matches)}. Run and verify the project "
            "markets migration before building a Binance-backed portfolio price source."
        )
    return str(exact_matches[0].uid)


def resolve_binance_bars_tables(
    profiles: list[tuple[str, str, str]],
) -> dict[tuple[str, str, str], Any]:
    """The registered bars table of each ``(frequency_id, feed, adjustment)``, in one read.

    The batch form of ``resolve_binance_bars_time_index_meta_table_uid`` (issue #46): one
    MetaTables request for every profile. Each profile is answered with its ``TimeIndexMetaTable``,
    which a portfolio's interpolated prices read as their source (``TimeIndexTableRef``, ms-markets
    ADR 0066), or with the error the single form raises for it: ``ValueError`` for a profile
    without storage, ``RuntimeError`` when its table is not registered exactly once.
    """
    from metatables import TimeIndexMetaTable

    answers: dict[tuple[str, str, str], Any] = {}
    names: dict[tuple[str, str, str], str] = {}
    for profile in dict.fromkeys(profiles):
        try:
            names[profile] = storage_for(*profile).__table__.name
        except ValueError as exc:
            answers[profile] = exc
    if not names:
        return answers
    physical_names = sorted(set(names.values()))
    matches = TimeIndexMetaTable.filter_by_body(
        physical_table_name__in=physical_names,
        limit=2 * len(physical_names),
    )
    for profile, name in names.items():
        exact = [table for table in matches if table.physical_table_name == name]
        if len(exact) == 1:
            answers[profile] = exact[0]
        else:
            answers[profile] = RuntimeError(
                "Expected exactly one registered Binance bars TimeIndexMetaTable for "
                f"{name}; found {len(exact)}. Run and verify the project markets migration "
                "before building a Binance-backed portfolio price source."
            )
    return answers


def resolve_binance_bars_time_index_meta_table_uids(
    profiles: list[tuple[str, str, str]],
) -> dict[tuple[str, str, str], str | Exception]:
    """The registered bars table UID of each profile, as ``resolve_binance_bars_tables`` reads it."""
    return {
        profile: table if isinstance(table, Exception) else str(table.uid)
        for profile, table in resolve_binance_bars_tables(profiles).items()
    }


def build_binance_interpolated_prices(
    *,
    source: Any,
    profile: tuple[str, str, str],
    upsample_frequency_id: str = "1d",
    intraday_bar_interpolation_rule: str = "ffill",
) -> Any:
    """Build InterpolatedPrices that take their assets from their source bars updater.

    Neither ``asset_list`` nor ``asset_category_unique_id`` is set, so the assets are the
    source's ``get_asset_list()`` (ms-markets 6.2.1) and the update hash holds the source's update
    hash, never an asset (ADR 0033). The source is a dependency, so the bars run first, in the
    same graph. Each asset's bars follow the stored trading calendar it is linked to (ms-markets
    ADR 0056), which registration sets from its Binance class (ADR 0026). It writes the
    interpolated-price table of the bars profile (``INTERPOLATED_PRICES_BY_PROFILE``, ADR 0029),
    and ms-markets refuses a table keyed by another configuration.
    """
    from msm_portfolios.contrib.prices.updaters import (
        InterpolatedPrices,
        InterpolatedPricesConfig,
    )

    from binance_connectors.instances import INTERPOLATED_PRICES_BY_PROFILE

    return InterpolatedPrices(
        interpolation_config=InterpolatedPricesConfig(
            source_price_instance=source,
            upsample_frequency_id=upsample_frequency_id,
            intraday_bar_interpolation_rule=intraday_bar_interpolation_rule,
        ),
        output_table=INTERPOLATED_PRICES_BY_PROFILE[profile],
    )


def build_account_interpolated_prices(
    *,
    account_uid: Any,
    profile: tuple[str, str, str],
    upsample_frequency_id: str = "1d",
    intraday_bar_interpolation_rule: str = "ffill",
) -> Any:
    """The account's price chain on one profile: its ``AccountInstrumentBars`` and their prices."""
    from binance_connectors.market_data.account_bars import (
        AccountInstrumentBars,
        AccountInstrumentBarsConfig,
    )

    frequency_id, feed, adjustment = profile
    bars = AccountInstrumentBars(
        AccountInstrumentBarsConfig(
            account_uid=account_uid,
            frequency_id=frequency_id,
            feed=feed,
            adjustment=adjustment,
        )
    )
    return build_binance_interpolated_prices(
        source=bars,
        profile=bars.bars_profile,
        upsample_frequency_id=upsample_frequency_id,
        intraday_bar_interpolation_rule=intraday_bar_interpolation_rule,
    )


__all__ = [
    "build_account_interpolated_prices",
    "build_binance_interpolated_prices",
    "resolve_binance_bars_tables",
    "resolve_binance_bars_time_index_meta_table_uid",
    "resolve_binance_bars_time_index_meta_table_uids",
]
