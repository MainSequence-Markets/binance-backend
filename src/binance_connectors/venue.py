"""Binance REST transport and conversion to connector account and execution records."""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import logging
import re
import time
import uuid
from dataclasses import dataclass
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlencode, urlsplit

import requests

from binance_connectors.settings import FAMILY, QUOTE

logger = logging.getLogger(__name__)


class APIError(RuntimeError):
    """No provider body, signed URL or request object crosses the service boundary."""

    def __init__(self, status_code, code=None):
        self.status_code = status_code
        self.code = code
        super().__init__(f"Binance request failed ({status_code}).")


def instrument_id(symbol, family=FAMILY):
    # A spot position is the currency. Its price and orders use the registered pair.
    return uuid.uuid5(uuid.NAMESPACE_URL, f"binance:{family}:{symbol.upper()}")


def _decimal(value):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Non-finite Binance amount.")
    return amount


def _get(method, url, params, headers, timeout):
    try:
        response = requests.request(
            method, url, params=params, headers=headers, timeout=timeout, allow_redirects=False
        )
    except requests.RequestException as exc:
        # Never log a request, a response body or exception text. Signed URLs contain credentials.
        logger.warning(
            "Binance transport failure host=%s kind=%s", urlsplit(url).hostname, type(exc).__name__
        )
        raise APIError(503) from None
    try:
        data = response.json()
    except ValueError:
        logger.warning(
            "Binance non-JSON response host=%s status=%d",
            urlsplit(url).hostname,
            response.status_code,
        )
        raise APIError(503) from None
    if not 200 <= response.status_code < 300:
        code = data.get("code") if isinstance(data, dict) else None
        code = code if type(code) is int else None
        logger.warning(
            "Binance upstream refusal host=%s status=%d provider_code=%s",
            urlsplit(url).hostname,
            response.status_code,
            code,
        )
        status = {-2013: 404, -2015: 401, -2014: 401, -1022: 401, -1002: 403}.get(
            code, response.status_code
        )
        raise APIError(status, code)
    return data


class MarketDataClient:
    def __init__(self, *, family=FAMILY, paper=False, timeout=20):
        if family not in ("spot", "usdm") or type(paper) is not bool:
            raise ValueError("A known Binance market and environment are required.")
        self.family = family
        self.paper = paper
        self.timeout = timeout
        self.base = {
            ("spot", False): "https://api.binance.com/api/v3",
            ("spot", True): "https://demo-api.binance.com/api/v3",
            ("usdm", False): "https://fapi.binance.com/fapi/v1",
            ("usdm", True): "https://demo-fapi.binance.com/fapi/v1",
        }[family, paper]

    def public(self, path, **params):
        return _get("GET", self.base + path, params, {}, self.timeout)

    def prices(self, symbols):
        if not symbols:
            return {}
        wanted = set(symbols)
        rows = self.public("/ticker/price")
        return {r["symbol"]: float(_decimal(r["price"])) for r in rows if r["symbol"] in wanted}

    def catalog(self):
        rows = self.public("/exchangeInfo")["symbols"]
        return {
            row["symbol"]: row
            for row in rows
            if row["quoteAsset"] == QUOTE
            and (
                self.family == "spot"
                and row.get("isSpotTradingAllowed", True)
                or self.family == "usdm"
                and row.get("contractType") == "PERPETUAL"
                and row.get("marginAsset") == QUOTE
            )
        }


@dataclass(frozen=True)
class MarketOrderRequest:
    symbol: str
    qty: float
    side: str
    client_order_id: str


def quantity_step(row):
    from math import lcm

    increments = [
        _decimal(rule["stepSize"])
        for rule in row["filters"]
        if rule["filterType"] in {"LOT_SIZE", "MARKET_LOT_SIZE"} and _decimal(rule["stepSize"]) > 0
    ]
    if not increments:
        raise ValueError("Missing Binance quantity increment.")
    scale = 10 ** max(0, *(-v.as_tuple().exponent for v in increments))
    return Decimal(lcm(*(int(v * scale) for v in increments))) / scale


def validate_quantity(row, quantity, price=None):
    """Check all active market quantity and notional filters without silently rounding."""
    qty = _decimal(quantity)
    if qty <= 0:
        raise ValueError("Quantity must be positive.")
    if row["status"] != "TRADING" or "MARKET" not in row["orderTypes"]:
        raise ValueError("Market trading unavailable.")
    for rule in row["filters"]:
        kind = rule["filterType"]
        if kind in {"LOT_SIZE", "MARKET_LOT_SIZE"}:
            low, high, step = (_decimal(rule[k]) for k in ("minQty", "maxQty", "stepSize"))
            if qty < low or high and qty > high or step and qty % step:
                raise ValueError("Quantity violates Binance market lot rules.")
        if price is not None and kind in {"MIN_NOTIONAL", "NOTIONAL"}:
            amount = qty * _decimal(price) * _decimal(row.get("contractSize", 1))
            if rule.get("applyToMarket", rule.get("applyMinToMarket", True)) and amount < _decimal(
                rule.get("minNotional", rule.get("notional", 0))
            ):
                raise ValueError("Order is below minimum notional.")
            if rule.get("applyMaxToMarket") and amount > _decimal(rule["maxNotional"]):
                raise ValueError("Order exceeds maximum notional.")


def _order(row):
    filled = _decimal(row["executedQty"])
    quote = _decimal(row.get("cummulativeQuoteQty", row.get("cumQuote", 0)))
    avg = _decimal(row.get("avgPrice", 0)) or (quote / filled if filled else None)

    def stamp(*keys):
        for key in keys:
            if row.get(key):
                return dt.datetime.fromtimestamp(row[key] / 1000, dt.UTC)

    return SimpleNamespace(
        id=str(row["orderId"]),
        symbol=row["symbol"],
        status=row["status"].lower(),
        qty=row["origQty"],
        filled_qty=filled,
        filled_avg_price=avg,
        submitted_at=stamp("time", "transactTime", "updateTime"),
        updated_at=stamp("updateTime", "transactTime"),
        asset_id=instrument_id(row["symbol"]),
        client_order_id=row.get("clientOrderId"),
        side=row.get("side", "").lower(),
    )


def _verified_spot_uid(payload):
    uid = payload.get("uid") if isinstance(payload, dict) else None
    if type(uid) not in (int, str) or not re.fullmatch(r"[1-9][0-9]*", str(uid)):
        raise ValueError("Binance did not confirm an account UID.")
    return str(uid)


def _balance_rows(rows):
    """Check completeness before folding Spot balances or futures collateral by asset."""
    if not isinstance(rows, list):
        raise ValueError("Missing Binance balance list.")
    assets = {}
    for row in rows:
        asset = row.get("asset") if isinstance(row, dict) else None
        if not isinstance(asset, str) or not asset.strip() or asset in assets:
            raise ValueError("Invalid or duplicate Binance balance asset.")
        assets[asset] = row
    return assets


class TradingClient(MarketDataClient):
    """One client per operation. All authenticated snapshots use the chosen environment."""

    def __init__(self, *, api_key, secret_key, paper, family=FAMILY):
        super().__init__(family=family, paper=paper)
        self._key = api_key
        self._secret = secret_key
        self._catalog = None
        self._order_prices = {}

    def _signed(self, method, path, **params):
        params["timestamp"] = int(time.time() * 1000)
        query = urlencode(params)
        signature = hmac.new(self._secret.encode(), query.encode(), hashlib.sha256).hexdigest()
        base = self.base
        if path.startswith("/fapi/"):
            base = base.split("/fapi/")[0]
        return _get(
            method,
            base + path,
            query + "&signature=" + signature,
            {"X-MBX-APIKEY": self._key},
            self.timeout,
        )

    def catalog(self):
        if self._catalog is None:
            self._catalog = super().catalog()
        return self._catalog

    def snapshot(self):
        if self.family == "usdm":
            return self._futures_snapshot()
        payload = self._signed("GET", "/account")
        uid = _verified_spot_uid(payload)
        amounts = {
            asset: (_decimal(b["free"]), _decimal(b["locked"]))
            for asset, b in _balance_rows(payload.get("balances")).items()
        }
        free, locked = amounts.get(QUOTE, (Decimal(0), Decimal(0)))
        positions = []
        for currency, (available, reserved) in amounts.items():
            qty = available + reserved
            if currency == QUOTE or not qty:
                continue
            symbol = currency + QUOTE
            positions.append(
                SimpleNamespace(
                    symbol=symbol,
                    asset_id=instrument_id(symbol, self.family),
                    asset_class="crypto",
                    qty=qty,
                    side="long",
                    exchange="BINANCE",
                    currency=currency,
                )
            )
        prices = self.prices([p.symbol for p in positions])
        equity = free + locked
        for position in positions:
            price = prices.get(position.symbol)
            if not price or price <= 0:
                raise ValueError("A held currency has no direct valuation pair.")
            position.current_price = price
            equity += position.qty * _decimal(price)
        return self._account(
            uid, free + locked, free, equity, payload["canTrade"] is True
        ), positions

    def _account(self, uid, cash, buying_power, equity, can_trade):
        # Keep former Spot Testnet registrations distinct even if a numeric UID recurs.
        number = f"{self.family}-demo-{uid}" if self.paper else f"{self.family}-{uid}"
        return SimpleNamespace(
            id=f"{number}-{'paper' if self.paper else 'live'}",
            account_number=number,
            cash=cash,
            equity=equity,
            buying_power=buying_power,
            currency=QUOTE,
            status="ACTIVE",
            trading_blocked=not can_trade,
            account_blocked=False,
            portfolio_value=equity,
        )

    def _futures_snapshot(self):
        config = self._signed("GET", "/fapi/v1/accountConfig")
        if config["dualSidePosition"] is not False:
            raise ValueError("Only one-way USD-M accounts are supported.")
        if config["multiAssetsMargin"] is not False:
            raise ValueError("Multi-collateral USD-M accounts are unsupported.")
        payload = self._signed("GET", "/fapi/v3/account")
        balances = self._signed("GET", "/fapi/v3/balance")
        aliases = {r["accountAlias"] for r in balances if r.get("accountAlias")}
        if len(aliases) != 1:
            raise ValueError("Cannot verify USD-M account identity.")
        # An alias alone is too short to identify a customer across registrations.
        # Verify ownership with the same key on the paired Spot endpoint. Never
        # probe another environment if the key lacks permission or the UID is absent.
        spot = TradingClient(
            api_key=self._key, secret_key=self._secret, paper=self.paper, family="spot"
        )
        uid = _verified_spot_uid(spot._signed("GET", "/account"))
        assets = _balance_rows(payload.get("assets"))
        if QUOTE not in assets or not isinstance(payload.get("positions"), list):
            raise ValueError("Incomplete USD-M account snapshot.")
        if any(_decimal(a["walletBalance"]) for c, a in assets.items() if c != QUOTE):
            raise ValueError("Multi-collateral USD-M accounts are unsupported.")
        balance = assets[QUOTE]
        positions = []
        for p in payload["positions"]:
            qty = _decimal(p["positionAmt"])
            if not qty:
                continue
            symbol = p["symbol"]
            if p["positionSide"] != "BOTH" or symbol not in self.catalog():
                raise ValueError("Only one-way quote-margined perpetual positions are supported.")
            positions.append(
                SimpleNamespace(
                    symbol=symbol,
                    asset_id=instrument_id(symbol, self.family),
                    asset_class="crypto_perp",
                    qty=abs(qty),
                    side="short" if qty < 0 else "long",
                    exchange="BINANCE",
                    unrealized_pl=p.get("unrealizedProfit"),
                )
            )
        return self._account(
            uid,
            _decimal(balance["walletBalance"]),
            _decimal(balance["availableBalance"]),
            _decimal(balance["marginBalance"]),
            config["canTrade"] is True,
        ), positions

    def get_account(self):
        return self.snapshot()[0]

    def get_clock(self):
        return SimpleNamespace(is_open=True)

    def prepare_orders(self, symbols):
        self.catalog()
        self._order_prices = self.prices(symbols)
        return self._order_prices

    def get_asset(self, key):
        row = next(
            (
                v
                for sym, v in self.catalog().items()
                if str(instrument_id(sym, self.family)) == key or sym == key
            ),
            None,
        )
        if row is None:
            raise APIError(404)
        return SimpleNamespace(
            symbol=row["symbol"],
            tradable=row["status"] == "TRADING",
            fractionable=True,
            filters=row,
        )

    def get_order_by_client_id(self, client_order_id, *, symbol):
        return _order(
            self._signed("GET", "/order", symbol=symbol, origClientOrderId=client_order_id)
        )

    def submit_order(self, request):
        if not re.fullmatch(r"[a-zA-Z0-9._:/-]{1,36}", request.client_order_id):
            raise ValueError("Invalid Binance client order ID.")
        row = self.catalog()[request.symbol]
        price = self._order_prices.get(request.symbol)
        if price is None:
            price = self.prices([request.symbol])[request.symbol]
        validate_quantity(row, request.qty, price)
        params = dict(
            symbol=request.symbol,
            side=request.side.upper(),
            type="MARKET",
            quantity=format(_decimal(request.qty), "f"),
            newClientOrderId=request.client_order_id,
            newOrderRespType="FULL" if self.family == "spot" else "RESULT",
        )
        return _order(self._signed("POST", "/order", **params))

    def cancel_order_by_id(self, order_id, *, symbol):
        self._signed("DELETE", "/order", symbol=symbol, orderId=order_id)
