"""Hosted daily updates use public kline files for both markets, no exchange keys."""

from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pandas as pd
import pytest
import yaml

from binance_connectors.market_data import archive
from binance_connectors.market_data.binance_raw_storage import MissingRawFile

DAY = 86400000


def test_workflow_selects_public_files_for_all_four_workers():
    path = Path(__file__).parents[1] / ".mainsequence/workflows/binance-connectors-api.yaml"
    workers = [
        r
        for r in yaml.safe_load(path.read_text())["resources"]
        if r["spec"].get("execution_path", "").startswith("src/jobs/run_binance_")
    ]
    assert len(workers) == 4
    for worker in workers:
        assert {"name": "BINANCE_UPDATES_SOURCE", "value": "vision"} in worker["spec"]["env_vars"]
        assert not worker["access"].get("secrets")


@pytest.mark.parametrize("family,root,scale", [("spot", "spot", 1000), ("usdm", "futures/um", 1)])
def test_backfill_and_incremental_tail_use_files_only(family, root, scale, monkeypatch, tmp_path):
    monkeypatch.setenv("BINANCE_UPDATES_SOURCE", "vision")
    monkeypatch.setenv("BINANCE_RAW_FILE_MIRROR_ROOT", str(tmp_path))
    monkeypatch.setenv("BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS", "false")
    monkeypatch.delenv("BINANCE_RAW_FILE_CACHE_DIR", raising=False)
    client = Mock(family=family)
    client.public.side_effect = AssertionError("unexpected REST call")
    start = int(pd.Timestamp("2026-11-30", tz="UTC").timestamp() * 1000)

    def write(freq, date, t):
        name = f"BTCUSDT-1d-{date}"
        folder = tmp_path / "data" / root / freq / "klines" / "BTCUSDT" / "1d"
        folder.mkdir(parents=True, exist_ok=True)
        with ZipFile(folder / (name + ".zip"), "w") as z:
            z.writestr(
                name + ".csv",
                ("open_time,open\n" if family == "usdm" else "")
                + f"{t * scale},1,2,1,2,8,{(t + DAY) * scale - 1},16,3\n",
            )

    write("monthly", "2026-11", start)
    write("daily", "2026-12-01", start + DAY)

    def fetch(lo, hi):
        return [
            r
            for page in archive.daily_pages(client, symbol="BTCUSDT", start=lo, stop=hi)
            for r in page
        ]

    assert [r[0] for r in fetch(start, start + 2 * DAY)] == [start, start + DAY]
    assert fetch(start + DAY, start + 2 * DAY)[0][6] == start + 2 * DAY - 1
    with pytest.raises(MissingRawFile):
        fetch(start, start + 3 * DAY)
    client.public.assert_not_called()


def test_only_initial_load_can_skip_prelisting_history(monkeypatch):
    monkeypatch.setenv("BINANCE_UPDATES_SOURCE", "vision")
    day1 = int(pd.Timestamp("2018-01-01", tz="UTC").timestamp() * 1000)
    march = int(pd.Timestamp("2018-03-01", tz="UTC").timestamp() * 1000)

    def load(family, symbol, date, daily=False):
        if date.month == 1:
            raise MissingRawFile("not yet listed")
        stamp = int(date.timestamp() * 1000)
        if daily:
            return [[stamp, 1, 2, 1, 1, 3, stamp + DAY - 1]]
        return [[t, 1, 2, 1, 1, 3, t + DAY - 1] for t in range(stamp, march, DAY)]

    monkeypatch.setattr(archive, "_archive_rows", load)
    pages = list(
        archive._vision_pages(family="usdm", symbol="BTCUSDT", start=day1, stop=march + DAY)
    )
    assert [len(p) for p in pages] == [28, 1]
    with pytest.raises(MissingRawFile):
        list(
            archive._vision_pages(
                family="usdm", symbol="BTCUSDT", start=day1 + DAY, stop=march + DAY
            )
        )
