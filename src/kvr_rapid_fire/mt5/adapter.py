from __future__ import annotations

from typing import Any


class MT5Adapter:
    """Read-only adapter. Intentionally exposes no order_send/modify/close methods."""

    def __init__(self, terminal_path: str | None = None) -> None:
        self.terminal_path = terminal_path
        self._mt5: Any = None
        self._connected = False

    def connect(self) -> None:
        try:
            import MetaTrader5 as mt5
        except ImportError as exc:
            raise RuntimeError(
                "MetaTrader5 package missing. Install with: pip install -e '.[mt5]'"
            ) from exc

        self._mt5 = mt5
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
        return {
            "login": int(account.login),
            "server": str(account.server),
            "company": str(account.company),
            "currency": str(account.currency),
            "balance": float(account.balance),
            "equity": float(account.equity),
            "trade_mode": mode_map.get(account.trade_mode, "UNKNOWN"),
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

    def m1_rates(self, symbol: str, count: int = 300) -> list[dict[str, Any]]:
        """Return closed M1 bars only; position 1 excludes the currently forming candle."""
        self._require_connection()
        rates = self._mt5.copy_rates_from_pos(symbol, self._mt5.TIMEFRAME_M1, 1, count)
        if rates is None:
            raise RuntimeError(f"M1 rates failed for {symbol}: {self._mt5.last_error()}")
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


    def positions(self) -> list[dict[str, Any]]:
        self._require_connection()
        rows = self._mt5.positions_get()
        if rows is None:
            raise RuntimeError(f"MT5 positions_get failed: {self._mt5.last_error()}")
        result = []
        for row in rows:
            identifier = int(getattr(row, "identifier", row.ticket))
            deals = self.position_deals(identifier)
            if deals is None:
                raise RuntimeError(
                    f"POSITION_DEAL_HISTORY_UNAVAILABLE: {row.symbol} #{identifier}"
                )
            entry_in = int(getattr(self._mt5, "DEAL_ENTRY_IN", 0))
            opening_commission = sum(
                float(deal.get("commission") or 0.0)
                for deal in deals if deal.get("entry") == entry_in
            )
            result.append({
                "ticket": int(row.ticket),
                "identifier": identifier,
                "symbol": str(row.symbol),
                "type": "BUY" if int(row.type) == int(self._mt5.POSITION_TYPE_BUY) else "SELL",
                "volume": float(row.volume),
                "time": int(getattr(row, "time", 0)),
                "price_open": float(row.price_open),
                "sl": float(row.sl),
                "tp": float(row.tp),
                "magic": int(row.magic),
                "profit": float(getattr(row, "profit", 0.0)),
                "swap": float(getattr(row, "swap", 0.0)),
                "commission": opening_commission,
            })
        return result

    def position_id_for_deal(self, deal_ticket: int) -> int | None:
        """Resolve an executed deal to its durable MT5 position identifier."""
        self._require_connection()
        rows = self._mt5.history_deals_get(ticket=int(deal_ticket))
        if rows is None:
            return None
        if not rows:
            return None
        position_id = int(getattr(rows[0], "position_id", 0) or 0)
        return position_id or None

    def position_deals(self, position_id: int) -> list[dict[str, Any]] | None:
        """Return broker deal-ledger values for one MT5 position identifier."""
        self._require_connection()
        rows = self._mt5.history_deals_get(position=int(position_id))
        if rows is None:
            return None
        return [{
            "ticket": int(row.ticket),
            "position_id": int(getattr(row, "position_id", position_id) or position_id),
            "entry": int(row.entry),
            "volume": float(getattr(row, "volume", 0.0) or 0.0),
            "profit": float(row.profit),
            "commission": float(row.commission),
            "swap": float(row.swap),
        } for row in rows]

    def position_is_fully_closed(self, position_id: int) -> bool | None:
        """Confirm closure from MT5 deal history; None means history is inconclusive."""
        deals = self.position_deals(position_id)
        if not deals:
            return None
        entry_in = int(getattr(self._mt5, "DEAL_ENTRY_IN", 0))
        entry_out = int(getattr(self._mt5, "DEAL_ENTRY_OUT", 1))
        entry_out_by = int(getattr(self._mt5, "DEAL_ENTRY_OUT_BY", 3))
        entry_inout = int(getattr(self._mt5, "DEAL_ENTRY_INOUT", 2))
        if any(deal["entry"] == entry_inout for deal in deals):
            # INOUT represents a reversal; the position identifier may remain
            # active on the opposite side, so do not treat it as flat.
            return False
        opened = sum(
            deal["volume"] for deal in deals if deal["entry"] == entry_in
        )
        closed = sum(
            deal["volume"] for deal in deals
            if deal["entry"] in {entry_out, entry_out_by, entry_inout}
        )
        if opened <= 0:
            return None
        return closed >= opened - 1e-8

    def close_position(self, ticket: int) -> dict[str, Any]:
        """Close one position at market; execution is strictly DEMO-only."""
        self._require_connection()
        account = self.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("Position close blocked: MT5 account is not DEMO.")
        rows = self._mt5.positions_get(ticket=int(ticket))
        if rows is None:
            return {"success": False, "error": f"POSITIONS_GET_FAILED: {self._mt5.last_error()}"}
        if not rows:
            return {"success": True, "already_closed": True, "ticket": int(ticket)}
        position = rows[0]
        symbol = str(position.symbol)
        info = self._mt5.symbol_info(symbol)
        tick = self._mt5.symbol_info_tick(symbol)
        if info is None or tick is None:
            return {"success": False, "error": "SYMBOL_OR_TICK_UNAVAILABLE"}
        is_buy = int(position.type) == int(self._mt5.POSITION_TYPE_BUY)
        order_type = self._mt5.ORDER_TYPE_SELL if is_buy else self._mt5.ORDER_TYPE_BUY
        price = float(tick.bid if is_buy else tick.ask)
        filling_flags = int(getattr(info, "filling_mode", 0))
        if filling_flags & int(getattr(self._mt5, "SYMBOL_FILLING_IOC", 2)):
            filling = self._mt5.ORDER_FILLING_IOC
        elif filling_flags & int(getattr(self._mt5, "SYMBOL_FILLING_FOK", 1)):
            filling = self._mt5.ORDER_FILLING_FOK
        else:
            filling = self._mt5.ORDER_FILLING_RETURN
        request = {
            "action": self._mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "position": int(position.ticket),
            "volume": float(position.volume),
            "type": order_type,
            "price": price,
            "deviation": 20,
            "magic": int(getattr(position, "magic", 0)),
            "comment": "KVR-M2-DEMO-HARVEST",
            "type_time": self._mt5.ORDER_TIME_GTC,
            "type_filling": filling,
        }
        check = self._mt5.order_check(request)
        if check is None or int(check.retcode) != 0:
            detail = self._mt5.last_error() if check is None else getattr(
                check, "comment", str(check.retcode)
            )
            return {"success": False, "error": f"CLOSE_CHECK_FAILED: {detail}"}
        result = self._mt5.order_send(request)
        if result is None:
            return {"success": False, "error": f"CLOSE_SEND_FAILED: {self._mt5.last_error()}"}
        done = int(getattr(self._mt5, "TRADE_RETCODE_DONE", 10009))
        if int(result.retcode) != done:
            return {
                "success": False,
                "error": f"CLOSE_REJECTED: {result.retcode} {result.comment}",
            }
        return {
            "success": True,
            "ticket": int(position.ticket),
            "deal": int(getattr(result, "deal", 0)),
        }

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
        if int(result.retcode) not in {done, placed}:
            return {
                "success": False,
                "error": f"ORDER_REJECTED: {result.retcode} {result.comment}",
            }
        order_ticket = int(getattr(result, "order", 0) or 0)
        deal_ticket = int(getattr(result, "deal", 0) or 0)
        ticket = int(order_ticket or deal_ticket)
        return {
            "success": True,
            "ticket": ticket,
            "order_ticket": order_ticket,
            "deal_ticket": deal_ticket,
            "retcode": int(result.retcode),
            "broker_comment": str(getattr(result, "comment", "")),
            "fill_confirmed": int(result.retcode) == done and deal_ticket > 0,
            "requested_price": price,
            "fill_price": float(getattr(result, "price", 0.0) or price),
        }

    def shutdown(self) -> None:
        if self._connected and self._mt5 is not None:
            self._mt5.shutdown()
        self._connected = False
        self._mt5 = None
