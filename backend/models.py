"""跨交易对的精确行情模型。"""
from dataclasses import dataclass
from decimal import Decimal, getcontext
from typing import Protocol, AsyncIterator

getcontext().prec = 60


def positive(value):
    if isinstance(value, float):
        raise ValueError("禁止浮点输入")
    n = Decimal(value)
    if not n.is_finite() or n <= 0:
        raise ValueError("价格或数量非法")
    return n


@dataclass(frozen=True, slots=True)
class Exchange:
    name: str


@dataclass(frozen=True, slots=True)
class Product:
    exchange: Exchange
    id: str
    base: str
    quote: str
    tick: Decimal
    step: Decimal
    status: str


@dataclass(frozen=True, slots=True)
class Order:
    id: str
    side: str
    price: Decimal
    size: Decimal


@dataclass(frozen=True, slots=True)
class Trade:
    product: str
    id: str
    time: str
    maker: str
    taker: str
    price: Decimal
    size: Decimal
    maker_id: str | None = None
    taker_id: str | None = None


@dataclass(frozen=True, slots=True)
class OrderEvent:
    product: str
    sequence: int | None
    kind: str
    raw: str
    order_id: str | None = None
    side: str | None = None
    price: Decimal | None = None
    size: Decimal | None = None
    trade: Trade | None = None
    reason: str | None = None
    old_size: Decimal | None = None
    old_price: Decimal | None = None
    levels: tuple = ()
    last_id: int | None = None


@dataclass(slots=True)
class OrderBookSnapshot:
    product: str
    sequence: int
    orders: dict[str, Order]
    time: str | None = None


@dataclass(frozen=True)
class MarketStatistics:
    product: str
    open: Decimal
    high: Decimal
    low: Decimal
    last: Decimal
    volume: Decimal


class ExchangeAdapter(Protocol):
    exchange: Exchange

    def events(self, product: str) -> AsyncIterator[OrderEvent]: ...
    def snapshot(self, product: str) -> OrderBookSnapshot: ...
    def products(self) -> list[Product]: ...
    def trades(self, product: str) -> list[Trade]: ...
    def stats(self, product: str) -> MarketStatistics: ...
