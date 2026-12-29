"""USD-M contracts use the same price chain and planner with variation margin and funding."""

from msm_portfolios.rebalance_strategy import TargetWeightExecutionModel

from binance_connectors.assets.terms import perpetual_terms
from binance_connectors.funding import (
    BinancePerpetualFundingRateConfig,
    BinancePerpetualFundingRateDataNode,
    BinanceUsdmPerpetualFundingCashFlowModel,
    BinanceUsdmPerpetualFundingTerms,
)
from binance_connectors.funding.data_node import FUNDING_OFFSET_START
from binance_connectors.portfolios.accounting import (
    BinanceUsdmVariationMarginCashFlowModel,
    BinanceUsdmVariationMarginValuationModel,
    build_usdm_instrument_execution_specs,
)
from binance_connectors.portfolios.marks import BinancePortfolioMarkConfig, BinancePortfolioMarks
from binance_connectors.settings import QUOTE


def perpetual_accounting(resolved, prices, staleness):
    from binance_connectors.market_data.binance_bars import BinanceInstrumentBarsFetch

    if resolved.signal_start_time < FUNDING_OFFSET_START:
        raise ValueError(
            "USD-M signals must start at or after "
            f"{FUNDING_OFFSET_START.isoformat()} for settled funding mark coverage."
        )
    ids = list(resolved.asset_identifiers)
    contracts = perpetual_terms(ids)
    terms = {
        key: BinanceUsdmPerpetualFundingTerms(
            settlement_asset_identifier=QUOTE,
            contract_size=t.contract_size,
            quantity_unit=t.contract_unit,
            quantity_step=t.quantity_step,
            terms_version=t.execution_terms_revision,
        )
        for key, t in contracts.items()
    }
    marks = BinancePortfolioMarks(
        config=BinancePortfolioMarkConfig(
            offset_start=BinanceInstrumentBarsFetch.OFFSET_START,
            asset_list=ids,
            source_price_instance=prices,
            price_asset_identifier=QUOTE,
            price_column=resolved.configuration.valuation_column,
        )
    )
    funding = BinancePerpetualFundingRateDataNode(
        config=BinancePerpetualFundingRateConfig(asset_list=ids)
    )
    valuation = BinanceUsdmVariationMarginValuationModel(maximum_staleness=staleness)
    lifecycle = (
        BinanceUsdmVariationMarginCashFlowModel(
            mark_source=marks, terms_by_asset_identifier=terms, valuation_asset_identifier=QUOTE
        ),
        BinanceUsdmPerpetualFundingCashFlowModel(
            funding_source=funding,
            terms_by_asset_identifier=terms,
            valuation_asset_identifier=QUOTE,
        ),
    )
    execution = TargetWeightExecutionModel(
        instrument_specs=build_usdm_instrument_execution_specs(list(contracts.values()))
    )
    return marks, valuation, lifecycle, execution
