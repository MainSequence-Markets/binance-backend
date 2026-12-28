from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class BinancePortfolioExposureMapping:
    """One verified source-currency to held-Future mapping."""

    source_currency_identifier: str
    held_asset_identifier: str
    binance_symbol: str
    contract_size: float
    quantity_step: float
    contract_unit: str
    settlement_asset_identifier: str
    execution_terms_revision: str

    def summary(self) -> dict[str, Any]:
        return {
            "source_currency_identifier": self.source_currency_identifier,
            "held_asset_identifier": self.held_asset_identifier,
            "binance_symbol": self.binance_symbol,
            "contract_size": self.contract_size,
            "quantity_step": self.quantity_step,
            "contract_unit": self.contract_unit,
            "settlement_asset_identifier": self.settlement_asset_identifier,
            "execution_terms_revision": self.execution_terms_revision,
        }
