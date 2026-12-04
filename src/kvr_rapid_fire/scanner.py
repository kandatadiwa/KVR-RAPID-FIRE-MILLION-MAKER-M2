from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from kvr_rapid_fire.ema_journal import EMAInteractionJournal
from kvr_rapid_fire.ema_monitor import EMATouchMonitor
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
        self.ema_touch_monitor = EMATouchMonitor()
        self.ema_journal = EMAInteractionJournal()

    def scan(self) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("M2 safety block: connected account is not DEMO.")
        symbols = self.adapter.market_watch_symbols()
        assessments: list[MarketAssessment] = []
        errors: list[dict[str, str]] = []
        history_quality: dict[str, dict[str, Any]] = {}
        ema_journal_errors: list[dict[str, str]] = []
        observed_at = datetime.now(UTC).isoformat()
        for symbol in symbols:
            try:
                info = self.adapter.symbol_info(symbol)
                tick = self.adapter.tick(symbol)
                history = self.adapter.m1_rates(symbol, self.bars)
                history_quality[symbol] = audit_ohlc_history(history)
                assessment = assess_symbol(
                    symbol, info, tick, history,
                    max_spread_atr_fraction=self.max_spread_atr_fraction,
                    min_tick_age_seconds=self.min_tick_age_seconds,
                )
                if (info is not None and tick is not None
                        and assessment.atr > 0 and assessment.ema9 > 0):
                    interactions = self.ema_touch_monitor.update(
                        symbol, tick,
                        {"ema9": assessment.ema9, "ema21": assessment.ema21,
                         "ema50": assessment.ema50},
                        assessment.atr, float(info.get("tick_size") or 0),
                    )
                    assessment = replace(assessment, ema_interactions=interactions)
                    try:
                        self.ema_journal.append(
                            symbol=symbol,
                            observed_at=observed_at,
                            tick_time_msc=int(tick.get("time_msc") or 0),
                            atr_value=assessment.atr,
                            interactions=interactions,
                        )
                    except OSError as journal_exc:
                        ema_journal_errors.append({
                            "symbol": symbol,
                            "error": f"EMA_JOURNAL_WRITE_FAILED: {journal_exc}",
                        })
                assessments.append(assessment)
            except Exception as exc:  # isolate a bad symbol; continue scanning the universe
                errors.append({"symbol": symbol, "error": str(exc)})
        ranked = rank_assessments(assessments)
        return {
            "generated_at": datetime.now(UTC).isoformat(),
            "account_mode": "DEMO",
            "execution_mode": "READ_ONLY",
            "entry_timeframe": "M1",
            "universe_count": len(symbols),
            "assessed_count": len(assessments),
            "eligible_count": sum(item.eligible for item in assessments),
            "errors": errors,
            "history_quality": history_quality,
            "ema_journal_errors": ema_journal_errors,
            "ranked": [item.to_dict() for item in ranked],
        }
