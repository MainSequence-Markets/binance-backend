# Daily public prices

The installation advertises its active `1d/spot/raw` or `1d/usdm/raw` profile. Stored klines
use the midnight UTC close and exclude the open period. Each account feed selects registered
assets or recent holdings. Each portfolio has a dedicated configuration. Its account update
shares public prices across all historical constituents of active portfolios on the profile.

The REST reader pages incrementally by final close. To use monthly Binance Vision archives
set `BINANCE_USE_ARCHIVES=true` or configure `BINANCE_RAW_FILE_CACHE_DIR` or
`BINANCE_RAW_FILE_MIRROR_ROOT`. A mirror can be local, HTTP(S) or S3. Archive timestamps
are normalized from milliseconds or microseconds. The REST reader handles partial months
and missing observations. A mirror-only archive policy disables primary archive downloads on
a miss. It does not disable REST market data. See [USD-M funding](perpetual-funding.md).
