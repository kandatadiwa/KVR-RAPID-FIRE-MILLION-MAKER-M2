from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class AccountSnapshot:
    login: int
    server: str
    company: str
    currency: str
    balance: float
    equity: float
    trade_mode: Literal["DEMO", "REAL", "CONTEST", "UNKNOWN"]


@dataclass(frozen=True)
class SymbolSnapshot:
    name: str
    visible: bool
    trade_mode: str
    digits: int
    point: float
    tick_size: float
    tick_value: float
    volume_min: float
    volume_max: float
    volume_step: float
    contract_size: float


@dataclass(frozen=True)
class TickSnapshot:
    symbol: str
    time_msc: int
    bid: float
    ask: float
    last: float
    volume: float
