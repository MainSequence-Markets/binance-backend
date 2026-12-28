# Settings

The workflow pins `BINANCE_CONNECTORS_ACCOUNT_FAMILY` and `BINANCE_CONNECTORS_QUOTE`
for the whole installation. Defaults are `spot` and `USDT`. Select `usdm` for quote-margined
perpetuals. Keep `BINANCE_CONNECTORS_VOUCHING_CALLERS` empty unless a gateway is explicitly
trusted. The encryption keyring is a platform Secret. Environment variables never supply
Binance account keys. See [the operating guide](../operations/index.md).
