"""Offline exchange fixtures. No endpoint or account key is needed."""

import datetime as dt
from decimal import Decimal
from unittest.mock import Mock

import pytest
import requests

from binance_connectors import venue
from binance_connectors.assets import binance_instruments as instruments
from binance_connectors.holdings.sizing import AssetTerms, _position
from binance_connectors.market_data import binance_bars_support as bars

PAIR = {
    "symbol": "BTCUSDT",
    "baseAsset": "BTC",
    "quoteAsset": "USDT",
    "status": "TRADING",
    "orderTypes": ["LIMIT", "MARKET"],
    "filters": [
        {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "50", "stepSize": "0.001"},
        {"filterType": "MARKET_LOT_SIZE", "minQty": "0", "maxQty": "45", "stepSize": "0"},
        {"filterType": "MIN_NOTIONAL", "applyToMarket": True, "minNotional": "5"},
    ],
}


def client(paper=True):
    return venue.TradingClient(api_key="mock-key", secret_key="mock-secret", paper=paper)


def test_signed_paper_request_uses_demo_and_redacts_provider_errors(monkeypatch):
    attempted = Mock(
        return_value=Mock(status_code=400, json=lambda: dict(code=-2015, msg="mock-secret"))
    )
    monkeypatch.setattr(requests, "request", attempted)
    with pytest.raises(venue.APIError) as exc:
        client().get_account()
    assert exc.value.status_code == 401 and "mock" not in repr(exc.value)
    assert attempted.call_args.args == ("GET", "https://demo-api.binance.com/api/v3/account")
    assert "signature=" in attempted.call_args.kwargs["params"]
    assert not attempted.call_args.kwargs["allow_redirects"]
    attempted.side_effect = requests.Timeout("mock-secret")
    with pytest.raises(venue.APIError) as exc:
        client().get_account()
    assert exc.value.status_code == 503 and "mock" not in repr(exc.value)


def test_zero_spot_balance_is_distinct_from_an_invalid_report():
    api = client()
    balance = dict(asset="USDT", free="0", locked="0")
    payload = dict(uid=234, canTrade=True, balances=[balance])
    api._signed = Mock(return_value=payload)
    account, positions = api.snapshot()
    assert account.cash == 0 and positions == []
    for malformed in ({}, None, [balance, balance]):
        payload["balances"] = malformed
        with pytest.raises(ValueError, match="balance"):
            api.snapshot()


def test_spot_uses_stable_uid_locked_assets_and_free_buying_power():
    api = client()
    api._signed = Mock(
        return_value=dict(
            uid=234,
            canTrade=True,
            balances=[
                dict(asset="BTC", free="0.05", locked="0.01"),
                dict(asset="USDT", free="11", locked="2"),
            ],
        )
    )
    api.prices = Mock(return_value={"BTCUSDT": 100})
    account, positions = api.snapshot()
    assert (account.cash, account.equity, account.buying_power) == (13, 19, 11)
    assert account.id == "spot-demo-234-paper" and len(positions) == 1
    assert positions[0].qty == Decimal(".06")
    assert (
        positions[0].asset_id
        == venue.instrument_id("BTCUSDT", "spot")
        != venue.instrument_id("BTCUSDT", "usdm")
    )
    api.prices.return_value = {}
    with pytest.raises(ValueError, match="direct valuation"):
        api.snapshot()


def test_usdm_verifies_paired_uid_and_captures_open_short(monkeypatch):
    api = venue.TradingClient(
        api_key="mock-key", secret_key="mock-secret", paper=False, family="usdm"
    )
    api._catalog = {"BTCUSDT": PAIR}
    balance = dict(asset="USDT", walletBalance="25", marginBalance="24", availableBalance="10")
    position = dict(symbol="BTCUSDT", positionSide="BOTH", positionAmt="-0.1")
    config = dict(dualSidePosition=False, multiAssetsMargin=False, canTrade=False)
    payload = dict(assets=[balance], positions=[position])

    def signed(self, method, path):
        return {
            "/fapi/v1/accountConfig": config,
            "/fapi/v3/account": payload,
            "/fapi/v3/balance": [dict(accountAlias="sample")],
            "/account": {"uid": 234},
        }[path]

    monkeypatch.setattr(venue.TradingClient, "_signed", signed)
    account, positions = api.snapshot()
    assert account.id == "usdm-234-live"
    assert account.trading_blocked
    assert positions[0].asset_id == venue.instrument_id("BTCUSDT", "usdm")
    config["dualSidePosition"] = True
    with pytest.raises(ValueError, match="one-way"):
        api.snapshot()
    config["dualSidePosition"] = False
    assert (account.cash, account.equity, account.buying_power) == (25, 24, 10)
    assert positions[0].qty == Decimal("0.1") and positions[0].side == "short"
    position["positionSide"] = "SHORT"
    with pytest.raises(ValueError, match="one-way"):
        api.snapshot()
    balance.update(walletBalance="0", marginBalance="0", availableBalance="0")
    payload["positions"] = {}
    with pytest.raises(ValueError, match="Incomplete"):
        api.snapshot()
    payload["positions"] = []
    account, positions = api.snapshot()
    assert account.cash == 0 and positions == []
    payload["assets"].append(dict(asset="USDC", walletBalance="1"))
    with pytest.raises(ValueError, match="Multi-collateral"):
        api.snapshot()


@pytest.mark.parametrize("quantity", ["0", "0.0011", "46", "0.002", "NaN"])
def test_invalid_order_never_reaches_signed_endpoint(quantity):
    api = client()
    api.prices = Mock(return_value={"BTCUSDT": 100})
    api._catalog = {"BTCUSDT": PAIR}
    api._signed = Mock()
    with pytest.raises(ValueError):
        api.submit_order(venue.MarketOrderRequest("BTCUSDT", quantity, "buy", "client-1"))
    api._signed.assert_not_called()


def test_symbol_scopes_market_order_lookup_and_cancel():
    api = client()
    api._catalog = {"BTCUSDT": PAIR}
    api.prices = Mock(return_value={"BTCUSDT": 100})
    api._signed = Mock(
        return_value=dict(
            symbol="BTCUSDT",
            orderId=1,
            status="FILLED",
            origQty="0.1",
            executedQty="0.1",
            cummulativeQuoteQty="10",
            transactTime=1000,
        )
    )
    with pytest.raises(ValueError, match="client order ID"):
        api.submit_order(venue.MarketOrderRequest("BTCUSDT", 0.1, "buy", "a" * 37))
    order = api.submit_order(venue.MarketOrderRequest("BTCUSDT", 0.1, "buy", "client-1"))
    assert order.filled_avg_price == 100 and order.id == "1"
    assert api._signed.call_args.kwargs == dict(
        symbol="BTCUSDT",
        side="BUY",
        type="MARKET",
        quantity="0.1",
        newClientOrderId="client-1",
        newOrderRespType="FULL",
    )
    api.get_order_by_client_id("client-1", symbol="BTCUSDT")
    api._signed.assert_called_with("GET", "/order", symbol="BTCUSDT", origClientOrderId="client-1")
    api.cancel_order_by_id("1", symbol="BTCUSDT")
    api._signed.assert_called_with("DELETE", "/order", symbol="BTCUSDT", orderId="1")


def test_registration_resolves_exact_pairs_only(monkeypatch):
    api = client()
    api.public = Mock(
        return_value={"symbols": [PAIR, {**PAIR, "symbol": "BTCUSDC", "quoteAsset": "USDC"}]}
    )
    monkeypatch.setattr(
        instruments, "build_binance_instrument_trading_client", lambda **kwargs: api
    )
    plan = instruments.build_binance_instrument_registration_plan(
        account_uid="registered", symbols=["BTC", "btcusdt", "BTCUSDT", "BTCUSDC"]
    )
    assert plan.missing_symbols_from_binance == ["BTC", "BTCUSDC"]
    assert [r.binance_asset_id for r in plan.binance_assets] == [venue.instrument_id("BTCUSDT")]
    api.public.assert_called_once_with("/exchangeInfo")


def test_increment_multiplier_and_signed_sizing():
    step = venue.quantity_step(PAIR)
    assert step == Decimal("0.001")
    asset = AssetTerms("uid", 100, True, step, Decimal(10))
    assert _position(asset, -1.019)["quantity"] == 0.101
    assert _position(asset, 0.009) is None


def test_final_daily_bars_use_close_boundary_and_exclude_open_day():
    api = client()
    start = dt.datetime(2025, 1, 1, tzinfo=dt.UTC)
    cutoff = start + dt.timedelta(days=1)
    t = int(start.timestamp() * 1000)
    row = [t, "8", "11", "8", "10", "2", t + 86399999, "20", 3]
    api.public = Mock(return_value=[row, [t + 86400000, *row[1:6], t + 172799999, "20", 3]])
    frame = bars.fetch_instrument_bars_frame(
        client=api,
        symbol_batch=["BTCUSDT"],
        frequency_id="1d",
        start=start,
        end=cutoff,
        feed="spot",
        adjustment="raw",
    )
    assert api.public.call_args.kwargs["endTime"] == t + 86399999
    result = bars.normalize_instrument_bars_frame(
        frame=frame,
        frequency_id="1d",
        asset_identifier_by_symbol={"BTCUSDT": "btc"},
        last_update_by_asset_identifier={"btc": start},
        period_cutoff=cutoff,
    )
    assert list(result.index) == [(cutoff, "btc")]
    assert result.iloc[0]["vwap"] == 10
    for field in ("open", "high", "low", "close", "volume", "trade_count", "vwap"):
        assert result[field].dtype == "float64"


def test_mirrored_archive_normalizes_microseconds_and_fetches_only_tail(tmp_path, monkeypatch):
    from zipfile import ZipFile

    from binance_connectors.market_data.archive import daily_pages

    api = client()
    monkeypatch.setenv("BINANCE_RAW_FILE_MIRROR_ROOT", str(tmp_path))
    monkeypatch.setenv("BINANCE_RAW_FILE_ALLOW_PRIMARY_DOWNLOAD_ON_MISS", "false")
    monkeypatch.delenv("BINANCE_RAW_FILE_CACHE_DIR", raising=False)
    base = tmp_path / "data/spot/monthly/klines/BTCUSDT/1d"
    base.mkdir(parents=True)
    t = int(dt.datetime(2025, 2, 1, tzinfo=dt.UTC).timestamp() * 1000)
    day = 86400000
    with ZipFile(base / "BTCUSDT-1d-2025-02.zip", "w") as archive:
        archive.writestr(
            "BTCUSDT-1d-2025-02.csv",
            "".join(
                f"{x * 1000},1,2,1,2,8,{(x + day) * 1000 - 1},16,3\n"
                for x in range(t, t + 28 * day, day)
            ),
        )
    api.public = Mock(return_value=[])
    first, tail = list(daily_pages(api, symbol="BTCUSDT", start=t, stop=t + 29 * day))
    assert len(first) == 28 and first[0][0] == t and first[-1][6] == t + 28 * day - 1
    assert not tail
    api.public.assert_called_once_with(
        "/klines",
        symbol="BTCUSDT",
        interval="1d",
        startTime=t + 28 * day,
        endTime=t + 29 * day - 1,
        limit=1000,
    )


def test_reference_products_are_separate_from_executable_instruments(monkeypatch):
    from binance_connectors.assets import reference, resolution
    from binance_connectors.portfolios.provided_weights import (
        ProvidedWeightsError,
        require_binance_assets,
    )

    docs = [
        {
            "symbols": [
                {**PAIR, "contractType": "PERPETUAL", "pair": "BTCUSDT"},
                {**PAIR, "symbol": "BTCUSDT_260327", "contractType": "CURRENT_QUARTER"},
            ]
        },
        {"symbols": [{"symbol": "BTCUSD_PERP", "contractType": "PERPETUAL"}]},
        {"optionSymbols": [{"symbol": "BTC-260327-90000-C"}]},
        {"symbols": [PAIR]},
    ]
    fetch = Mock(side_effect=docs)
    monkeypatch.setattr(reference, "_get", fetch)
    qualified = [
        "INDEX:BTCUSDT",
        "USDM_DELIVERY:BTCUSDT_260327",
        "COINM:BTCUSD_PERP",
        "OPTION:BTC-260327-90000-C",
        "SPOT_PAIR:BTCUSDT",
    ]
    found = reference.reference_instruments(
        qualified + ["BTCUSDT", "USDM_DELIVERY:BTCUSDT"], timeout=2
    )
    assert fetch.call_count == 4 and list(found) == qualified
    assert all(not item.tradable and item.raw_payload for item in found.values())
    monkeypatch.setattr(
        resolution, "binance_details_by_identifier", lambda _: {"id": {"asset_class": "coinm"}}
    )
    with pytest.raises(ProvidedWeightsError, match="reference-only"):
        require_binance_assets(["id"])


def test_asset_registration_runs_the_service_and_emits_the_reference_fields(monkeypatch):
    from binance_connectors.api.app.schemas import AssetRegistrationRequest
    from binance_connectors.api.app.services import assets

    api = client()
    api._catalog = {"BTCUSDT": PAIR}
    monkeypatch.setattr(
        instruments, "build_binance_instrument_trading_client", lambda **kwargs: api
    )

    def resolve(plan, **kwargs):
        return instruments.resolve_binance_instrument_registration_plan(
            plan,
            query_existing_assets_fn=lambda *args, **kwargs: {},
            query_registered_symbols_fn=lambda *args, **kwargs: {},
        )

    monkeypatch.setattr(assets, "resolve_binance_instrument_registration_plan", resolve)
    request = AssetRegistrationRequest(account_uid="registered", symbols=["BTCUSDT"])
    plan = assets.build_asset_registration_discovery(request)
    assert plan.can_register and not plan.missing_symbols_from_binance
    monkeypatch.setattr(
        instruments,
        "_register_binance_assets_batch",
        lambda rows: {"BTCUSDT": "00000000-0000-4000-8000-000000000043"},
    )
    response = assets.execute_asset_registration(request)
    assert response.registered_assets[0].symbol == "BTCUSDT"


@pytest.mark.parametrize("paper", [True, False])
def test_futures_requests_stay_in_the_chosen_environment(monkeypatch, paper):
    api = venue.TradingClient(
        api_key="mock-key", secret_key="mock-secret", family="usdm", paper=paper
    )
    host = "https://demo-fapi.binance.com" if paper else "https://fapi.binance.com"
    spot = "https://demo-api.binance.com" if paper else "https://api.binance.com"
    paths = []

    def request(method, url, **kwargs):
        assert not kwargs["allow_redirects"]
        assert kwargs["headers"]["X-MBX-APIKEY"] == "mock-key"
        assert "signature=" in kwargs["params"]
        paths.append((method, url))
        data = {
            host + "/fapi/v1/accountConfig": dict(
                dualSidePosition=False, multiAssetsMargin=False, canTrade=True
            ),
            host + "/fapi/v3/account": dict(
                assets=[
                    dict(
                        asset="USDT", walletBalance="25", marginBalance="24", availableBalance="10"
                    )
                ],
                positions=[],
            ),
            host + "/fapi/v3/balance": [dict(accountAlias="sample")],
            spot + "/api/v3/account": dict(uid=234),
            host + "/fapi/v1/order": {},
        }[url]
        return Mock(status_code=200, json=lambda: data)

    monkeypatch.setattr(requests, "request", request)
    account, positions = api.snapshot()
    assert account.id == ("usdm-demo-234-paper" if paper else "usdm-234-live")
    assert not positions and not account.trading_blocked
    api.cancel_order_by_id("42", symbol="BTCUSDT")
    assert paths == [
        ("GET", host + "/fapi/v1/accountConfig"),
        ("GET", host + "/fapi/v3/account"),
        ("GET", host + "/fapi/v3/balance"),
        ("GET", spot + "/api/v3/account"),
        ("DELETE", host + "/fapi/v1/order"),
    ]


@pytest.mark.parametrize("uid", [None, "", 0, "0", -1, True, "unknown"])
def test_demo_futures_never_falls_back_to_an_alias_or_live_uid(monkeypatch, uid):
    calls = []

    def signed(self, method, path):
        calls.append(self.base)
        return {
            "/fapi/v1/accountConfig": dict(dualSidePosition=False, multiAssetsMargin=False),
            "/fapi/v3/account": {},
            "/fapi/v3/balance": [dict(accountAlias="alias")],
            "/account": {"uid": uid},
        }[path]

    monkeypatch.setattr(venue.TradingClient, "_signed", signed)
    with pytest.raises(ValueError, match="UID"):
        venue.TradingClient(
            api_key="mock-key", secret_key="mock-secret", family="usdm", paper=True
        ).snapshot()
    assert calls == ["https://demo-fapi.binance.com/fapi/v1"] * 3 + [
        "https://demo-api.binance.com/api/v3"
    ]


def test_testnet_registration_never_opens_old_keys(monkeypatch):
    from binance_connectors.account import credentials

    read = Mock()
    monkeypatch.setattr(credentials, "load_account_credentials", read)
    with pytest.raises(credentials.StoredCredentialError, match="Testnet"):
        credentials.resolve_registered_binance_credentials(
            {"binance_account_id": "spot-234-paper", "is_paper": True}
        )
    read.assert_not_called()


@pytest.mark.parametrize(
    "error,expected",
    [
        (
            Mock(status_code=451, json=lambda: dict(msg="private-body", code=-1000)),
            "status=451 provider_code=-1000",
        ),
        (Mock(status_code=502, json=Mock(side_effect=ValueError("private-body"))), "status=502"),
        (requests.Timeout("private-body"), "kind=Timeout"),
    ],
)
def test_upstream_diagnostics_omit_signed_data(monkeypatch, caplog, error, expected):
    monkeypatch.setattr(requests, "request", Mock(side_effect=[error]))
    with pytest.raises(venue.APIError):
        venue._get(
            "GET",
            "https://demo-api.binance.com/api/v3/account?signature=private-url",
            "signature=private-param",
            {"X-MBX-APIKEY": "private-header"},
            10,
        )
    assert "host=demo-api.binance.com" in caplog.text
    assert expected in caplog.text
    assert "private-" not in caplog.text
    assert "signature" not in caplog.text


@pytest.mark.parametrize("family", ["spot", "usdm"])
def test_account_sync_uses_one_snapshot_through_the_timed_client(family):
    from ms_markets_connectors.services.sync import TimedClient, VenueTime

    from binance_connectors.account.services import read_binance_account

    api = venue.TradingClient(
        api_key="mock-key", secret_key="mock-secret", paper=True, family=family
    )
    account, positions = object(), [object()]
    api.snapshot = Mock(return_value=(account, positions))
    result = read_binance_account(TimedClient(api, VenueTime()), include_details=False)
    assert result.account is account and result.positions == positions
    api.snapshot.assert_called_once_with()
