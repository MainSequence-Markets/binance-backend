# Instruments

| Input | Meaning | Supported use |
| --- | --- | --- |
| `BTCUSDT` on a spot installation | Spot currency valued through the named direct pair | Registration, prices, signals, portfolios, capture and execution |
| `BTCUSDT` on a USD-M installation | Linear quote-margined perpetual | Registration, prices, accounting, capture and one-way execution |
| `SPOT_PAIR:BTCUSDT`, `INDEX:BTCUSDT` | Public spot pair and USD-M underlying | Reference registration |
| `COINM:BTCUSD_PERP`, `USDM_DELIVERY:<symbol>`, `OPTION:<symbol>` | Public contracts | Reference registration |

The qualifier is part of the symbol request and avoids a new request field. Catalog existence
is checked at registration. Reference records carry the exchange metadata. They are excluded
from signal pricing and orders. No support is implied for inverse contract accounting,
delivery settlement, option exercise, portfolio margin or multi-collateral positions.
