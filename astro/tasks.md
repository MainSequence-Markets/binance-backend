# Current Tasks

- Refresh the project token with `mainsequence project refresh_token` before any backend validation or registration run.
- Repeat the Binance spot asset registration in a dedicated test namespace before running the full SPOT universe.
- Confirm whether the backend accepts the connector-owned pricing configuration payload exactly as modeled in `src/assets/binance_spot.py`.
- Validate whether the chosen security-type literals should be tightened to match organization-specific MainSequence conventions for crypto assets.
- Validate a focused Binance options registration before running the full options universe.
- Confirm whether the backend accepts the custom option `Asset` payload shape in `src/assets/binance_options.py`, especially `security_type = OPTION`, `security_type_2 = CALL | PUT`, and the reuse of `BINANCE_EV_SYMBOL`.
- Confirm whether Binance options should eventually migrate to a dedicated MainSequence option model if the SDK adds one.
- Validate a focused Binance USDM futures perpetual registration in a dedicated test namespace before running the full USDM universe.
- Confirm whether the backend accepts the custom perpetual `Asset` payload shape in `src/assets/binance_usdm_futures.py`, including the MainSequence futures constants and venue metadata.
- Confirm whether futures-venue currency assets should keep the current crypto security-type mapping or move to a stricter organization-specific convention.
- Validate a focused Binance USD-M delivery-future registration before running the full dated-futures universe.
- Confirm whether the backend accepts the custom delivery-future `Asset` payload shape in `src/assets/binance_usdm_delivery_futures.py`, especially `security_type_2 = CURRENT_QUARTER | NEXT_QUARTER`.
- Validate a focused Binance COIN-M futures registration before running the full COIN-M universe.
- Confirm whether COIN-M should keep using `BINANCE_FUTURES_EV_SYMBOL` or wait for a dedicated MainSequence exchange constant.
- Confirm whether `mainsequence.instruments` is expected to gain a documented futures/perpetual model or whether custom asset payloads are the intended long-term path.
- Replace the temporary spot-pricing payload with an SDK-native instrument model if MainSequence adds first-class FX or crypto spot support.
- Re-evaluate whether USDM perpetuals should migrate to `AssetFutureUSDM` if the SDK adds a way to register them without an `AssetCurrencyPair` dependency.
