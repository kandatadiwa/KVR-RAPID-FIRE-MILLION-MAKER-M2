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

    def shutdown(self) -> None:
        if self._connected and self._mt5 is not None:
            self._mt5.shutdown()
        self._connected = False
        self._mt5 = None
