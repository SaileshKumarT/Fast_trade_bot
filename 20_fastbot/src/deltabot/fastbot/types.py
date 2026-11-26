"""Shared value types for the fast-track bot. Owned by the orchestrator; builders import, never edit."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Side = Literal["buy", "sell"]


@dataclass(frozen=True, slots=True)
class Candle:
    time_s: int  # bar OPEN time, UTC epoch seconds
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal


@dataclass(frozen=True, slots=True)
class Product:
    id: int
    symbol: str
    contract_value: Decimal  # underlying per contract, e.g. 0.001 BTC
    tick_size: Decimal


@dataclass(frozen=True, slots=True)
class Position:
    product_id: int
    size: int  # signed contracts: + long, - short, 0 flat
    entry_price: Decimal | None


@dataclass(frozen=True, slots=True)
class Order:
    id: int
    client_order_id: str | None
    product_id: int
    side: Side
    size: int
    unfilled_size: int
    order_type: str  # "limit_order" | "market_order"
    stop_order_type: str | None  # e.g. "stop_loss_order" or None
    limit_price: Decimal | None
    stop_price: Decimal | None
    reduce_only: bool
    state: str  # "open" | "pending" | "closed" | "cancelled"


@dataclass(frozen=True, slots=True)
class Signal:
    side: Side
    entry_cap: Decimal  # worst acceptable entry price (IOC limit price)
    stop: Decimal  # initial protective stop price
    reason: str
