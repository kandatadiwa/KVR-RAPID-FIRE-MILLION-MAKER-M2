from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import wraps
from threading import RLock
from typing import Any


def _serialize_mt5_calls(cls):
    """Serialize adapter operations over the single MT5 terminal connection."""
    for name, method in tuple(vars(cls).items()):
        if name == "__init__" or not callable(method):
            continue
        @wraps(method)
        def synchronized(self, *args, __method=method, **kwargs):
            with self._io_lock:
                return __method(self, *args, **kwargs)
        setattr(cls, name, synchronized)
    return cls


@_serialize_mt5_calls
class MT5Adapter:
    """DEMO-gated MT5 adapter for execution and protective-stop updates."""

    def __init__(self, terminal_path: str | None = None) -> None:
        self._io_lock = RLock()
        self.terminal_path = terminal_path
        self._mt5: Any = None
        self._connected = False
        self._account_identity: tuple[int, str] | None = None

    def connect(self) -> None:
        try:
            import MetaTrader5 as mt5
        except ImportError as exc:
            raise RuntimeError(
                "MetaTrader5 package missing. Install with: pip install -e '.[mt5]'"
            ) from exc

        self._mt5 = mt5
        self._account_identity = None
        kwargs = {"path": self.terminal_path} if self.terminal_path else {}
        if not mt5.initialize(**kwargs):
            raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
        self._connected = True

    def _require_connection(self) -> None:
        if not self._connected or self._mt5 is None:
            raise RuntimeError("MT5 adapter is not connected.")

    def account_snapshot(self) -> dict[str, Any]:
        self._require_connection()
        account = self._mt5.account_info()
        if account is None:
            raise RuntimeError(f"MT5 account_info failed: {self._mt5.last_error()}")
        mode_map = {
            getattr(self._mt5, "ACCOUNT_TRADE_MODE_DEMO", object()): "DEMO",
            getattr(self._mt5, "ACCOUNT_TRADE_MODE_REAL", object()): "REAL",
            getattr(self._mt5, "ACCOUNT_TRADE_MODE_CONTEST", object()): "CONTEST",
        }
        login = int(account.login)
        server = str(account.server)
        trade_mode = mode_map.get(account.trade_mode, "UNKNOWN")
        if trade_mode == "DEMO":
            identity = (login, server)
            if self._account_identity is None:
                self._account_identity = identity
            elif identity != self._account_identity:
                raise RuntimeError(
                    "MT5 DEMO account identity changed after startup; restart KVR "
                    "to establish a new account-scoped session."
                )
        return {
            "login": login,
            "server": server,
            "company": str(account.company),
            "currency": str(account.currency),
            "balance": float(account.balance),
            "equity": float(account.equity),
            "trade_mode": trade_mode,
        }

    def market_watch_symbols(self) -> list[str]:
        self._require_connection()
        symbols = self._mt5.symbols_get()
        if symbols is None:
            raise RuntimeError(f"MT5 symbols_get failed: {self._mt5.last_error()}")
        return sorted({str(item.name) for item in symbols if getattr(item, "visible", False)})

    def symbol_info(self, symbol: str) -> dict[str, Any] | None:
        self._require_connection()
        info = self._mt5.symbol_info(symbol)
        if info is None:
            return None
        trade_mode_disabled = getattr(self._mt5, "SYMBOL_TRADE_MODE_DISABLED", -999)
        return {
            "name": str(info.name),
            "visible": bool(info.visible),
            "trade_mode": self._trade_mode_name(info.trade_mode),
            "trade_mode_raw": int(info.trade_mode),
            "trade_calc_mode": int(getattr(info, "trade_calc_mode", -1)),
            "currency_base": str(getattr(info, "currency_base", "")),
            "currency_profit": str(getattr(info, "currency_profit", "")),
            "currency_margin": str(getattr(info, "currency_margin", "")),
            "trade_allowed": int(info.trade_mode) != int(trade_mode_disabled),
            "digits": int(info.digits),
            "point": float(info.point),
            "tick_size": float(info.trade_tick_size),
            "tick_value": float(info.trade_tick_value),
            "volume_min": float(info.volume_min),
            "volume_max": float(info.volume_max),
            "volume_step": float(info.volume_step),
            "contract_size": float(info.trade_contract_size),
        }

    def _trade_mode_name(self, value: int) -> str:
        names = {
            getattr(self._mt5, "SYMBOL_TRADE_MODE_DISABLED", object()): "DISABLED",
            getattr(self._mt5, "SYMBOL_TRADE_MODE_LONGONLY", object()): "LONG_ONLY",
            getattr(self._mt5, "SYMBOL_TRADE_MODE_SHORTONLY", object()): "SHORT_ONLY",
            getattr(self._mt5, "SYMBOL_TRADE_MODE_CLOSEONLY", object()): "CLOSE_ONLY",
            getattr(self._mt5, "SYMBOL_TRADE_MODE_FULL", object()): "FULL",
        }
        return names.get(value, "UNKNOWN")

    def rates(self, symbol: str, timeframe: str, count: int = 300) -> list[dict[str, Any]]:
        """Return completed candles only for explicitly supported MT5 timeframes."""
        self._require_connection()
        normalized = timeframe.strip().upper()
        if normalized not in {"M1", "M5", "M15"}:
            raise ValueError(f"Unsupported timeframe: {timeframe}")
        mt5_timeframe = getattr(self._mt5, f"TIMEFRAME_{normalized}", None)
        if mt5_timeframe is None:
            raise RuntimeError(f"MT5 terminal does not expose TIMEFRAME_{normalized}.")
        rates = self._mt5.copy_rates_from_pos(symbol, mt5_timeframe, 1, count)
        if rates is None:
            raise RuntimeError(
                f"{normalized} rates failed for {symbol}: {self._mt5.last_error()}"
            )
        return [
            {
                "time": int(row["time"]),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "tick_volume": int(row["tick_volume"]),
                "spread": int(row["spread"]),
                "real_volume": int(row["real_volume"]),
            }
            for row in rates
        ]

    def m1_rates(self, symbol: str, count: int = 300) -> list[dict[str, Any]]:
        """Backward-compatible closed M1 history accessor."""
        return self.rates(symbol, "M1", count)

    def m5_rates(self, symbol: str, count: int = 200) -> list[dict[str, Any]]:
        """Return closed M5 bars; position 1 excludes the forming candle."""
        return self.rates(symbol, "M5", count)

    def m15_rates(self, symbol: str, count: int = 200) -> list[dict[str, Any]]:
        """Return closed M15 bars; position 1 excludes the forming candle."""
        return self.rates(symbol, "M15", count)

    def tick(self, symbol: str) -> dict[str, Any] | None:
        self._require_connection()
        tick = self._mt5.symbol_info_tick(symbol)
        if tick is None:
            return None
        return {
            "symbol": symbol,
            "time_msc": int(tick.time_msc),
            "bid": float(tick.bid),
            "ask": float(tick.ask),
            "last": float(tick.last),
            "volume": float(tick.volume),
        }


    def ticks_from(
        self, symbol: str, since_time_msc: int, count: int = 5000,
    ) -> list[dict[str, Any]]:
        """Return ordered broker ticks from a UTC millisecond cursor.

        MT5's Python API accepts a UTC datetime. Preserve the millisecond cursor;
        the inclusive boundary tick is deduplicated by the scanner using time_msc.
        """
        self._require_connection()
        if not symbol or since_time_msc <= 0:
            raise ValueError("Tick-history symbol and positive millisecond cursor are required")
        if count < 1 or count > 20_000:
            raise ValueError("Tick-history count must be between 1 and 20000")
        copy_ticks = getattr(self._mt5, "copy_ticks_from", None)
        if not callable(copy_ticks):
            raise RuntimeError("MT5 terminal does not expose copy_ticks_from.")
        flags = getattr(self._mt5, "COPY_TICKS_ALL", None)
        if flags is None:
            raise RuntimeError("MT5 terminal does not expose COPY_TICKS_ALL.")
        date_from = datetime.fromtimestamp(since_time_msc / 1000.0, tz=UTC)
        rows = copy_ticks(symbol, date_from, count, flags)
        if rows is None:
            raise RuntimeError(
                f"MT5 tick history failed for {symbol}: {self._mt5.last_error()}"
            )
        normalized: list[tuple[int, dict[str, Any]]] = []
        for index, row in enumerate(rows):
            try:
                time_msc = int(row["time_msc"])
                if time_msc <= 0:
                    continue
                normalized.append((time_msc, {
                    "symbol": symbol,
                    "time": int(row["time"]),
                    "time_msc": time_msc,
                    "bid": float(row["bid"]),
                    "ask": float(row["ask"]),
                    "last": float(row["last"]),
                    "volume": float(row["volume"]),
                    "volume_real": float(row["volume_real"]),
                    "flags": int(row["flags"]),
                }))
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise RuntimeError(
                    f"MT5 returned malformed tick history for {symbol} at row {index}: {exc}"
                ) from exc
        normalized.sort(key=lambda item: item[0])
        return [item for _, item in normalized]

    def positions(self) -> list[dict[str, Any]]:
        self._require_connection()
        rows = self._mt5.positions_get()
        if rows is None:
            raise RuntimeError(f"MT5 positions_get failed: {self._mt5.last_error()}")
        return [{
            "ticket": int(row.ticket),
            "symbol": str(row.symbol),
            "type": "BUY" if int(row.type) == int(self._mt5.POSITION_TYPE_BUY) else "SELL",
            "volume": float(row.volume),
            "price_open": float(row.price_open),
            "sl": float(row.sl),
            "tp": float(row.tp),
            "magic": int(row.magic),
            "price_current": float(row.price_current),
            "profit": float(row.profit),
            "swap": float(row.swap),
            "time": int(row.time),
            "time_msc": int(getattr(row, "time_msc", 0)),
        } for row in rows]

    def pending_orders(self) -> list[dict[str, Any]]:
        self._require_connection()
        rows = self._mt5.orders_get()
        if rows is None:
            raise RuntimeError(f"MT5 orders_get failed: {self._mt5.last_error()}")
        return [{
            "ticket": int(row.ticket),
            "symbol": str(row.symbol),
            "type": int(row.type),
            "volume_initial": float(row.volume_initial),
            "price_open": float(row.price_open),
            "sl": float(row.sl),
            "tp": float(row.tp),
        } for row in rows]

    def calculate_profit(
        self, direction: str, symbol: str, volume: float, entry: float, exit_price: float
    ) -> float | None:
        self._require_connection()
        order_type = self._mt5.ORDER_TYPE_BUY if direction == "BUY" else self._mt5.ORDER_TYPE_SELL
        result = self._mt5.order_calc_profit(order_type, symbol, volume, entry, exit_price)
        return float(result) if result is not None else None

    def submit_market_order(
        self, *, symbol: str, direction: str, volume: float,
        stop_loss: float, take_profit: float, magic: int, max_risk: float
    ) -> dict[str, Any]:
        self._require_connection()
        account = self.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Order submission blocked: MT5 account is not DEMO.")
        info = self._mt5.symbol_info(symbol)
        tick = self._mt5.symbol_info_tick(symbol)
        if info is None or tick is None or not info.visible:
            return {"success": False, "error": "SYMBOL_OR_TICK_UNAVAILABLE"}
        order_type = self._mt5.ORDER_TYPE_BUY if direction == "BUY" else self._mt5.ORDER_TYPE_SELL
        tick_size = float(info.trade_tick_size or info.point)
        digits = int(info.digits)
        raw_price = float(tick.ask if direction == "BUY" else tick.bid)
        price = round(round(raw_price / tick_size) * tick_size, digits)
        stop_loss = round(round(stop_loss / tick_size) * tick_size, digits)
        take_profit = round(round(take_profit / tick_size) * tick_size, digits)
        filling_flags = int(getattr(info, "filling_mode", 0))
        if filling_flags & int(getattr(self._mt5, "SYMBOL_FILLING_IOC", 2)):
            filling = self._mt5.ORDER_FILLING_IOC
        elif filling_flags & int(getattr(self._mt5, "SYMBOL_FILLING_FOK", 1)):
            filling = self._mt5.ORDER_FILLING_FOK
        else:
            filling = self._mt5.ORDER_FILLING_RETURN
        estimated_pnl = self._mt5.order_calc_profit(
            order_type, symbol, volume, price, stop_loss
        )
        if estimated_pnl is None:
            return {"success": False, "error": "FINAL_STOP_RISK_CALCULATION_FAILED"}
        if max(0.0, -float(estimated_pnl)) > max_risk:
            return {"success": False, "error": "FINAL_QUOTE_EXCEEDS_RISK_BUDGET"}
        request = {
            "action": self._mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": volume,
            "type": order_type,
            "price": price,
            "sl": stop_loss,
            "tp": take_profit,
            "deviation": 20,
            "magic": magic,
            "comment": "KVR-M2-DEMO",
            "type_time": self._mt5.ORDER_TIME_GTC,
            "type_filling": filling,
        }
        check = self._mt5.order_check(request)
        if check is None or int(check.retcode) != 0:
            detail = (
                self._mt5.last_error()
                if check is None
                else getattr(check, "comment", str(check.retcode))
            )
            return {"success": False, "error": f"ORDER_CHECK_FAILED: {detail}"}
        result = self._mt5.order_send(request)
        if result is None:
            return {"success": False, "error": f"ORDER_SEND_FAILED: {self._mt5.last_error()}"}
        done = int(getattr(self._mt5, "TRADE_RETCODE_DONE", 10009))
        placed = int(getattr(self._mt5, "TRADE_RETCODE_PLACED", 10008))
        partial = int(getattr(self._mt5, "TRADE_RETCODE_DONE_PARTIAL", 10010))
        retcode = int(result.retcode)
        if retcode not in {done, placed, partial}:
            return {
                "success": False,
                "error": f"ORDER_REJECTED: {result.retcode} {result.comment}",
                "retcode": retcode,
            }
        ticket = int(getattr(result, "order", 0) or getattr(result, "deal", 0))
        return {
            "success": True,
            "ticket": ticket,
            "retcode": retcode,
            "partial_fill": retcode == partial,
            "filled_volume": float(getattr(result, "volume", 0.0) or 0.0),
            "fill_price": float(getattr(result, "price", 0.0) or 0.0),
            "comment": str(getattr(result, "comment", "")),
        }


    def modify_position_stop(
        self, *, ticket: int, symbol: str, direction: str,
        stop_loss: float, take_profit: float, current_stop: float, magic: int = 26112901,
    ) -> dict[str, Any]:
        """Tighten a DEMO position stop; preserve TP and never widen the stop."""
        self._require_connection()
        if self.account_snapshot().get("trade_mode") != "DEMO":
            raise RuntimeError("Stop modification blocked: MT5 account is not DEMO.")
        if direction not in {"BUY", "SELL"}:
            return {"success": False, "error": "INVALID_POSITION_DIRECTION"}
        # Re-read the exact ticket immediately before modification. The earlier
        # engine snapshot is not sufficient ownership proof because a position
        # may have changed or disappeared between the snapshot and this request.
        rows = self._mt5.positions_get(ticket=int(ticket))
        if rows is None or len(rows) != 1:
            return {"success": False, "error": "POSITION_TICKET_NOT_FOUND_OR_AMBIGUOUS"}
        live_position = rows[0]
        position_type = int(live_position.type)
        if position_type == int(self._mt5.POSITION_TYPE_BUY):
            live_direction = "BUY"
        elif position_type == int(self._mt5.POSITION_TYPE_SELL):
            live_direction = "SELL"
        else:
            return {"success": False, "error": "POSITION_OWNERSHIP_OR_IDENTITY_MISMATCH"}
        if (
            int(live_position.magic) != int(magic)
            or str(live_position.symbol) != str(symbol)
            or live_direction != direction
        ):
            return {"success": False, "error": "POSITION_OWNERSHIP_OR_IDENTITY_MISMATCH"}
        live_stop = float(live_position.sl or 0.0)
        live_tp = float(live_position.tp or 0.0)
        live_info = self._mt5.symbol_info(symbol)
        if live_info is None or not live_info.point or float(live_info.point) <= 0:
            return {"success": False, "error": "SYMBOL_OR_TICK_UNAVAILABLE"}
        if live_stop <= 0 or abs(live_stop - float(current_stop)) > float(live_info.point):
            return {"success": False, "error": "POSITION_STOP_CHANGED_SINCE_SNAPSHOT"}
        # Preserve the broker's current TP, not a potentially stale caller value.
        take_profit = live_tp
        current_stop = live_stop
        info = live_info
        tick = self._mt5.symbol_info_tick(symbol)
        if info is None or tick is None or not info.visible:
            return {"success": False, "error": "SYMBOL_OR_TICK_UNAVAILABLE"}
        tick_size = float(info.trade_tick_size or info.point)
        digits = int(info.digits)
        proposed = round(round(float(stop_loss) / tick_size) * tick_size, digits)
        old_stop = float(current_stop or 0.0)
        if old_stop <= 0:
            return {"success": False, "error": "EXISTING_STOP_UNVERIFIABLE"}
        if direction == "BUY" and proposed <= old_stop:
            return {"success": False, "error": "STOP_NOT_TIGHTER"}
        if direction == "SELL" and proposed >= old_stop:
            return {"success": False, "error": "STOP_NOT_TIGHTER"}
        bid, ask = float(tick.bid), float(tick.ask)
        min_points = max(
            int(getattr(info, "trade_stops_level", 0)),
            int(getattr(info, "trade_freeze_level", 0)),
        )
        min_distance = float(min_points) * float(info.point)
        if direction == "BUY" and (proposed >= bid or bid - proposed < min_distance):
            return {"success": False, "error": "BUY_STOP_TOO_CLOSE_OR_ABOVE_BID"}
        if direction == "SELL" and (proposed <= ask or proposed - ask < min_distance):
            return {"success": False, "error": "SELL_STOP_TOO_CLOSE_OR_BELOW_ASK"}
        request = {
            "action": self._mt5.TRADE_ACTION_SLTP, "position": int(ticket),
            "symbol": symbol, "sl": proposed, "tp": float(take_profit or 0.0),
            "magic": int(magic), "comment": "KVR-M2-DEMO-TRAIL",
        }
        check = self._mt5.order_check(request)
        if check is None or int(check.retcode) != 0:
            detail = (
                self._mt5.last_error()
                if check is None
                else getattr(check, "comment", str(check.retcode))
            )
            return {"success": False, "error": f"STOP_MODIFY_CHECK_FAILED: {detail}"}
        result = self._mt5.order_send(request)
        if result is None:
            return {"success": False, "error": f"STOP_MODIFY_SEND_FAILED: {self._mt5.last_error()}"}
        done = int(getattr(self._mt5, "TRADE_RETCODE_DONE", 10009))
        if int(result.retcode) != done:
            return {
                "success": False,
                "error": f"STOP_MODIFY_REJECTED: {result.retcode} {result.comment}",
            }
        return {"success": True, "ticket": int(ticket), "stop_loss": proposed}

    def deal_history(self, days: int = 365) -> list[dict[str, Any]]:
        """Return recent broker deal history for journal reconciliation."""
        self._require_connection()
        if days < 1 or days > 3650:
            raise ValueError("Deal-history window must be between 1 and 3650 days.")
        end = datetime.now(UTC)
        start = end - timedelta(days=days)
        rows = self._mt5.history_deals_get(start, end)
        if rows is None:
            raise RuntimeError(f"MT5 deal history failed: {self._mt5.last_error()}")
        type_names = {
            getattr(self._mt5, "DEAL_TYPE_BUY", 0): "BUY",
            getattr(self._mt5, "DEAL_TYPE_SELL", 1): "SELL",
        }
        entry_names = {
            getattr(self._mt5, "DEAL_ENTRY_IN", 0): "IN",
            getattr(self._mt5, "DEAL_ENTRY_OUT", 1): "OUT",
            getattr(self._mt5, "DEAL_ENTRY_INOUT", 2): "INOUT",
            getattr(self._mt5, "DEAL_ENTRY_OUT_BY", 3): "OUT_BY",
        }
        return [{
            "ticket": int(row.ticket),
            "order": int(getattr(row, "order", 0)),
            "position_id": int(getattr(row, "position_id", 0)),
            "time": int(row.time),
            "time_msc": int(getattr(row, "time_msc", 0)),
            "type": int(row.type),
            "type_name": type_names.get(int(row.type), "OTHER"),
            "entry": int(row.entry),
            "entry_name": entry_names.get(int(row.entry), "UNKNOWN"),
            "magic": int(row.magic),
            "symbol": str(row.symbol),
            "volume": float(row.volume),
            "price": float(row.price),
            "profit": float(row.profit),
            "commission": float(getattr(row, "commission", 0.0)),
            "swap": float(getattr(row, "swap", 0.0)),
            "fee": float(getattr(row, "fee", 0.0)),
            "comment": str(getattr(row, "comment", "")),
        } for row in rows]

    def shutdown(self) -> None:
        if self._connected and self._mt5 is not None:
            self._mt5.shutdown()
        self._connected = False
        self._mt5 = None
