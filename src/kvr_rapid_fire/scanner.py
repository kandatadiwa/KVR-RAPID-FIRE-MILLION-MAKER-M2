from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from kvr_rapid_fire.entry_engines import evaluate_all_engines
from kvr_rapid_fire.instruments import classify_approved_symbol
from kvr_rapid_fire.intelligence import MarketAssessment, assess_symbol, rank_assessments
from kvr_rapid_fire.mt5.adapter import MT5Adapter
from kvr_rapid_fire.research import audit_ohlc_history


class MarketScanner:
    def __init__(
        self,
        adapter: MT5Adapter,
        *,
        bars: int = 300,
        max_spread_atr_fraction: float = 0.15,
        min_tick_age_seconds: int = 120,
    ) -> None:
        self.adapter = adapter
        self.bars = bars
        self.max_spread_atr_fraction = max_spread_atr_fraction
        self.min_tick_age_seconds = min_tick_age_seconds

    def scan(self) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("M2 safety block: connected account is not DEMO.")
        symbols = self.adapter.market_watch_symbols()
        assessments: list[MarketAssessment] = []
        errors: list[dict[str, str]] = []
        history_quality: dict[str, dict[str, Any]] = {}
        excluded: list[dict[str, str]] = []
        approved_symbols: list[str] = []
        for symbol in symbols:
            try:
                info = self.adapter.symbol_info(symbol)
                if classify_approved_symbol(symbol, info) is None:
                    excluded.append({
                        "symbol": symbol,
                        "reason": "NOT_IN_APPROVED_TRADING_UNIVERSE",
                    })
                    continue
                approved_symbols.append(symbol)
                tick = self.adapter.tick(symbol)
                history = self.adapter.m1_rates(symbol, self.bars)
                history_quality[symbol] = audit_ohlc_history(history)
                assessment = assess_symbol(
                    symbol, info, tick, history,
                    max_spread_atr_fraction=self.max_spread_atr_fraction,
                    min_tick_age_seconds=self.min_tick_age_seconds,
                )
                # Legacy single-engine pullback-breakout signals are display-only while
                # independent A/B/C entry engines are being built and validated.
                row = assessment.to_dict()
                row["entry_engines"] = [
                    signal.to_dict() for signal in evaluate_all_engines(symbol, history)
                ]
                if row.get("setup"):
                    row["setup"] = False
                    row["reason"] = "LEGACY_SINGLE_ENGINE_DISABLED_MULTI_ENGINE_BUILD"
                assessments.append(row)
            except Exception as exc:  # isolate a bad symbol; continue scanning the universe
                errors.append({"symbol": symbol, "error": str(exc)})
        ranked = rank_assessments(assessments)
        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "account_mode": "DEMO",
            "execution_mode": "READ_ONLY",
            "entry_timeframe": "M1",
            "market_watch_count": len(symbols),
            "universe_count": len(approved_symbols),
            "approved_symbols": approved_symbols,
            "excluded_count": len(excluded),
            "excluded_symbols": excluded,
            "assessed_count": len(assessments),
            "eligible_count": sum(item.eligible for item in assessments),
            "errors": errors,
            "history_quality": history_quality,
            "ranked": [\n                next(\n                    row for row in assessments if row["symbol"] == item.symbol\n                )\n                for item in ranked\n            ],
        }
