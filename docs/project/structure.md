# Project structure

`src/binance_connectors` is the installable package. `api/app/main.py`, `api/agent/main.py`
and `src/jobs` are deployment shims. The application mounts eleven router groups. Services
under `account`, `assets`, `holdings`, `execution`, `market_data`, `operations` and `portfolios`
implement the workflows. `venue.py` owns authenticated exchange I/O. `runtime.py` selects the
Markets API. `instances.py` declares private storage. `migrations` owns the fresh schema.

The workflow and [operating guide](../operations/index.md) describe the workload boundaries.
