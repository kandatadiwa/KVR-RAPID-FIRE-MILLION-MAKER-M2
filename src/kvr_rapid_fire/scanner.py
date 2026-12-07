from __future__ import annotations

import time
from bisect import bisect_right
from dataclasses import replace
from datetime import UTC, datetime
from math import isfinite
from typing import Any

from kvr_rapid_fire.asset_universe import direction_permitted, filter_tradable_symbols
from kvr_rapid_fire.ema_journal import EMAInteractionJournal
from kvr_rapid_fire.ema_monitor import EMATouchMonitor
from kvr_rapid_fire.intelligence import (
    MarketAssessment,
    assess_symbol,
    rank_assessments,
    validate_ohlc_history,
)
from kvr_rapid_fire.market_structure import (
    analyze_market_structure,
    combine_multi_timeframe_context,
    market_structure_sl_tp,
)
from kvr_rapid_fire.mt5.adapter import MT5Adapter
from kvr_rapid_fire.research import audit_ohlc_history
from kvr_rapid_fire.scenario_engine import build_scenario_hypotheses
from kvr_rapid_fire.scenario_journal import ScenarioHypothesisJournal
from kvr_rapid_fire.tick_dynamics import TickDynamicsMonitor


class MarketScanner:
    def __init__(
        self,
        adapter: MT5Adapter,
        *,
        bars: int = 300,
        max_spread_atr_fraction: float = 0.15,
        min_tick_age_seconds: int = 120,
        ema_journal_path: str = "data/ema_interactions.jsonl",
        scenario_journal_path: str = "data/scenario_hypotheses.jsonl",
    ) -> None:
        self.adapter = adapter
        self.bars = bars
        self.max_spread_atr_fraction = max_spread_atr_fraction
        self.min_tick_age_seconds = min_tick_age_seconds
        self.ema_touch_monitor = EMATouchMonitor()
        self.ema_journal = EMAInteractionJournal(ema_journal_path)
        self._context_rates_cache: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}
        self.scenario_journal = ScenarioHypothesisJournal(scenario_journal_path)
        self.ema_tick_batch_size = 5000
        self._ema_tick_cursor_msc: dict[str, int] = {}
        self._ema_tick_seen_at_cursor: dict[
            str, set[tuple[int, float, float, float, float, float]]
        ] = {}
        self._ema_last_interactions: dict[str, list[dict[str, Any]]] = {}
        self.tick_dynamics_monitor = TickDynamicsMonitor()

    def _context_rates(self, symbol: str, timeframe: str) -> list[dict[str, Any]]:
        ttl = 5.0 if timeframe == "M5" else 15.0
        key = (symbol, timeframe)
        now = time.monotonic()
        cached = self._context_rates_cache.get(key)
        if cached is not None and now - cached[0] < ttl:
            return cached[1]
        bars = self.adapter.rates(symbol, timeframe, 200)
        self._context_rates_cache[key] = (now, bars)
        return bars


    @staticmethod
    def _build_m1_indicator_contexts(
        history: list[dict[str, Any]],
    ) -> tuple[list[int], list[dict[str, Any]]]:
        """Precompute EMA/ATR values as they existed at each completed M1 candle."""
        if len(history) < 15 or validate_ohlc_history(history) is not None:
            return [], []
        try:
            times = [int(item["time"]) for item in history]
            closes = [float(item["close"]) for item in history]
            highs = [float(item["high"]) for item in history]
            lows = [float(item["low"]) for item in history]
        except (KeyError, TypeError, ValueError, OverflowError):
            return [], []
        if (
            any(value <= 0 for value in times)
            or any(current <= previous for previous, current in zip(times, times[1:], strict=False))
            or any(not isfinite(value) or value <= 0 for value in closes)
            or any(not isfinite(value) or value <= 0 for value in highs)
            or any(not isfinite(value) or value <= 0 for value in lows)
        ):
            return [], []

        ema_series: dict[str, list[float]] = {}
        for name, period in (("ema9", 9), ("ema21", 21), ("ema50", 50)):
            alpha = 2.0 / (period + 1.0)
            value = closes[0]
            series = [value]
            for close in closes[1:]:
                value = alpha * close + (1.0 - alpha) * value
                series.append(value)
            ema_series[name] = series

        true_ranges = [0.0] * len(history)
        for index in range(1, len(history)):
            previous_close = closes[index - 1]
            true_ranges[index] = max(
                highs[index] - lows[index],
                abs(highs[index] - previous_close),
                abs(lows[index] - previous_close),
            )
        atr_series = [0.0] * len(history)
        for index in range(14, len(history)):
            atr_series[index] = sum(true_ranges[index - 13:index + 1]) / 14.0

        close_times = [value + 60 for value in times]
        contexts = [
            {
                "m1_bar_time": times[index],
                "ema_values": {
                    name: values[index] for name, values in ema_series.items()
                },
                "atr": atr_series[index],
            }
            for index in range(len(history))
        ]
        return close_times, contexts

    @staticmethod
    def _m1_context_for_tick(
        tick: dict[str, Any],
        close_times: list[int],
        contexts: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """Select the latest M1 bar that had fully closed at the tick timestamp."""
        try:
            time_msc = int(tick.get("time_msc") or 0)
        except (TypeError, ValueError, OverflowError):
            return None
        if time_msc <= 0 or not close_times or len(close_times) != len(contexts):
            return None
        tick_time_seconds = time_msc / 1000.0
        index = bisect_right(close_times, tick_time_seconds) - 1
        if index < 0:
            return None
        # Do not stretch stale EMA/ATR context across a missing M1 interval.
        if tick_time_seconds - close_times[index] >= 60.0:
            return None
        context = contexts[index]
        if float(context.get("atr") or 0.0) <= 0:
            return None
        return context

    @staticmethod
    def _tick_signature(tick: dict[str, Any]) -> tuple[int, float, float, float, float, float]:
        return (
            int(tick.get("time_msc") or 0),
            float(tick.get("bid") or 0.0),
            float(tick.get("ask") or 0.0),
            float(tick.get("last") or 0.0),
            float(tick.get("volume") or 0.0),
            float(tick.get("volume_real") or 0.0),
        )

    def _accept_ema_tick(self, symbol: str, tick: dict[str, Any]) -> bool:
        signature = self._tick_signature(tick)
        time_msc = signature[0]
        if time_msc <= 0:
            return False
        cursor = self._ema_tick_cursor_msc.get(symbol, 0)
        if time_msc < cursor:
            return False
        if time_msc > cursor:
            self._ema_tick_cursor_msc[symbol] = time_msc
            self._ema_tick_seen_at_cursor[symbol] = set()
        seen = self._ema_tick_seen_at_cursor.setdefault(symbol, set())
        if signature in seen:
            return False
        seen.add(signature)
        return True

    def _observe_ema_tick_batch(
        self, symbol: str, info: dict[str, Any], latest_tick: dict[str, Any],
        assessment: MarketAssessment, m1_history: list[dict[str, Any]],
    ) -> tuple[
        list[dict[str, Any]],
        dict[str, Any],
        dict[str, Any] | None,
        list[dict[str, Any]],
        list[dict[str, Any]],
    ]:
        """Process ordered MT5 tick history, with a quote fallback when unavailable."""
        history_reader = getattr(self.adapter, "ticks_from", None)
        cursor = self._ema_tick_cursor_msc.get(symbol)
        received = 0
        truncated = False
        history_error: str | None = None
        status = "BASELINED_LATEST_QUOTE" if cursor is None else "LATEST_QUOTE_FALLBACK"
        observations: list[dict[str, Any]] = []
        journal_errors: list[dict[str, Any]] = []
        candidates: list[tuple[dict[str, Any], str]] = []
        close_times, m1_contexts = self._build_m1_indicator_contexts(m1_history)
        skipped_no_m1_context = 0

        if cursor is not None and callable(history_reader):
            try:
                history_rows = list(
                    history_reader(symbol, cursor, count=self.ema_tick_batch_size)
                )
                received = len(history_rows)
                truncated = received >= self.ema_tick_batch_size
                history_rows.sort(key=lambda item: int(item.get("time_msc") or 0))
                candidates.extend((item, "MT5_TICK_HISTORY") for item in history_rows)
                status = (
                    "MT5_TICK_HISTORY_BATCH_LIMIT_REACHED" if truncated
                    else "MT5_TICK_HISTORY"
                )
            except Exception as exc:
                history_error = f"{type(exc).__name__}: {exc}"
                status = "LATEST_QUOTE_FALLBACK"
        elif cursor is not None and callable(history_reader) is False:
            history_error = "ADAPTER_TICK_HISTORY_UNAVAILABLE"

        # The current quote seeds the monitor on startup and catches any tick
        # that arrived after the history request completed.
        candidates.append((
            latest_tick,
            "MT5_LATEST_QUOTE_BASELINE" if cursor is None
            else "MT5_LATEST_QUOTE_FALLBACK" if history_error or not callable(history_reader)
            else "MT5_LATEST_QUOTE_CATCHUP",
        ))

        interactions = self._ema_last_interactions.get(symbol, [])
        processed = 0
        tick_dynamics = self.tick_dynamics_monitor.snapshot(symbol)
        for item, source in candidates:
            if not self._accept_ema_tick(symbol, item):
                continue
            time_msc = int(item.get("time_msc") or 0)
            tick_dynamics = self.tick_dynamics_monitor.update(symbol, item)
            m1_context = self._m1_context_for_tick(item, close_times, m1_contexts)
            if m1_context is None:
                skipped_no_m1_context += 1
                continue
            atr_value = float(m1_context["atr"])
            current = self.ema_touch_monitor.update(
                symbol, item, m1_context["ema_values"], atr_value,
                float(info.get("tick_size") or 0),
            )
            if not current:
                continue
            processed += 1
            interactions = current
            observations.append({
                "observed_at": datetime.fromtimestamp(
                    time_msc / 1000.0, tz=UTC,
                ).isoformat(),
                "tick_time_msc": time_msc,
                "m1_bar_time": int(m1_context["m1_bar_time"]),
                "atr": atr_value,
                "interactions": current,
                "source": source,
            })
        if interactions:
            self._ema_last_interactions[symbol] = interactions
        if observations:
            try:
                self.ema_journal.append_many(
                    symbol=symbol,
                    atr_value=assessment.atr,
                    observations=observations,
                )
            except OSError as exc:
                journal_errors.append({
                    "symbol": symbol,
                    "error": f"EMA_JOURNAL_WRITE_FAILED: {exc}",
                })

        feed: dict[str, Any] = {
            "status": status,
            "ticks_received": received,
            "ticks_processed": processed,
            "ticks_skipped_no_m1_context": skipped_no_m1_context,
            "batch_limit_reached": truncated,
            "last_tick_time_msc": self._ema_tick_cursor_msc.get(symbol),
            "error": history_error,
        }
        return interactions, feed, tick_dynamics, journal_errors, observations


    @staticmethod
    def _scenario_quote_observation(
        tick: dict[str, Any] | None,
    ) -> tuple[str, float] | None:
        """Bind a scenario snapshot to the timestamp of its actual broker quote."""
        if tick is None:
            return None
        try:
            time_msc = int(tick.get("time_msc") or 0)
            bid = float(tick.get("bid") or 0.0)
            ask = float(tick.get("ask") or 0.0)
        except (TypeError, ValueError, OverflowError):
            return None
        if (
            time_msc <= 0 or not isfinite(bid) or not isfinite(ask)
            or bid <= 0 or ask <= bid
        ):
            return None
        observed_at = datetime.fromtimestamp(
            time_msc / 1000.0, tz=UTC,
        ).isoformat()
        return observed_at, (bid + ask) / 2.0

    @staticmethod
    def _scenario_context_closed_at_quote(
        quote_observation: tuple[str, float] | None,
        m1_bars: list[dict[str, Any]],
        m5_bars: list[dict[str, Any]],
        m15_bars: list[dict[str, Any]],
    ) -> bool:
        """Require every source candle used by a scenario to have closed by its quote."""
        if quote_observation is None or not m1_bars or not m5_bars or not m15_bars:
            return False
        try:
            quote_time = datetime.fromisoformat(
                quote_observation[0].replace("Z", "+00:00")
            ).timestamp()
            close_times = (
                int(m1_bars[-1]["time"]) + 60,
                int(m5_bars[-1]["time"]) + 300,
                int(m15_bars[-1]["time"]) + 900,
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            return False
        return all(quote_time >= close_time for close_time in close_times)

    def scan(self) -> dict[str, Any]:
        account = self.adapter.account_snapshot()
        if account.get("trade_mode") != "DEMO":
            raise RuntimeError("M2 safety block: connected account is not DEMO.")
        visible_symbols = self.adapter.market_watch_symbols()
        symbols, asset_classes, rejected_symbols = filter_tradable_symbols(
            visible_symbols, self.adapter.symbol_info,
        )
        assessments: list[MarketAssessment] = []
        errors: list[dict[str, str]] = []
        history_quality: dict[str, dict[str, Any]] = {}
        ema_journal_errors: list[dict[str, str]] = []
        ema_tick_history_errors: list[dict[str, str]] = []
        context_errors: list[dict[str, str]] = []
        market_structure_errors: list[dict[str, str]] = []
        scenario_journal_errors: list[dict[str, str]] = []
        for symbol in symbols:
            try:
                info = self.adapter.symbol_info(symbol)
                tick = self.adapter.tick(symbol)
                quote_observation = self._scenario_quote_observation(tick)
                history = self.adapter.m1_rates(symbol, self.bars)
                history_quality[symbol] = audit_ohlc_history(history)
                m5_bars = self._context_rates(symbol, "M5")
                m15_bars = self._context_rates(symbol, "M15")
                assessment = assess_symbol(
                    symbol, info, tick, history,
                    higher_timeframe_bars=m5_bars,
                    max_spread_atr_fraction=self.max_spread_atr_fraction,
                    min_tick_age_seconds=self.min_tick_age_seconds,
                )
                asset_class = asset_classes[symbol]
                if assessment.direction in {"BUY", "SELL"} and not direction_permitted(
                    asset_class, assessment.direction,
                ):
                    assessment = replace(
                        assessment,
                        eligible=False,
                        setup=False,
                        score=0.0,
                        reason="DIRECTION_NOT_PERMITTED_FOR_ASSET",
                        stop_loss=0.0,
                        take_profit=0.0,
                    )
                if (info is not None and tick is not None
                        and assessment.atr > 0 and assessment.ema9 > 0):
                    (
                        interactions, tick_feed, tick_dynamics, journal_errors, _
                    ) = self._observe_ema_tick_batch(
                        symbol, info, tick, assessment, history,
                    )
                    assessment = replace(
                        assessment,
                        ema_interactions=interactions,
                        ema_tick_feed=tick_feed,
                        tick_dynamics=tick_dynamics,
                    )
                    ema_journal_errors.extend(journal_errors)
                    if tick_feed.get("error"):
                        ema_tick_history_errors.append({
                            "symbol": symbol,
                            "error": str(tick_feed["error"]),
                        })
                try:
                    m1_structure = analyze_market_structure(history, timeframe="M1")
                    m5_structure = analyze_market_structure(m5_bars, timeframe="M5")
                    if assessment.setup:
                        try:
                            structural_levels = market_structure_sl_tp(
                                m1_structure,
                                direction=assessment.direction,
                                entry_price=assessment.entry_price,
                            )
                        except ValueError as structure_exc:
                            # Keep observational MTF/scenario research available, but
                            # fail closed on entries when no confirmed protective swing
                            # exists for the M1 stop.
                            market_structure_errors.append({
                                "symbol": symbol,
                                "error": str(structure_exc),
                            })
                            assessment = replace(
                                assessment,
                                eligible=False,
                                score=0.0,
                                setup=False,
                                reason=str(structure_exc),
                                stop_loss=0.0,
                                take_profit=0.0,
                            )
                        else:
                            assessment = replace(
                                assessment,
                                stop_loss=float(structural_levels["stop_loss"]),
                                take_profit=float(structural_levels["take_profit"]),
                            )
                    m15_context = analyze_market_structure(m15_bars, timeframe="M15")
                    mtf_context = combine_multi_timeframe_context(
                        m15_context, m5_structure, assessment.direction,
                    )
                    scenario_analysis = build_scenario_hypotheses(
                        mtf_context, assessment.ema_interactions or [],
                    )
                    assessment = replace(
                        assessment,
                        multi_timeframe_context=mtf_context,
                        scenario_analysis=scenario_analysis,
                    )
                    try:
                        if (
                            m5_bars and m15_bars
                            and scenario_analysis.get("status") == "OBSERVATION_ONLY"
                            and assessment.signal_bar_time > 0
                            and quote_observation is not None
                            and self._scenario_context_closed_at_quote(
                                quote_observation, history, m5_bars, m15_bars,
                            )
                        ):
                            self.scenario_journal.append_snapshot(
                                symbol=symbol,
                                observed_at=quote_observation[0],
                                m1_bar_time=int(history[-1].get("time") or 0),
                                m5_bar_time=int(m5_bars[-1].get("time") or 0),
                                m15_bar_time=int(m15_bars[-1].get("time") or 0),
                                m1_close=float(history[-1].get("close") or 0.0),
                                quote_mid=quote_observation[1],
                                multi_timeframe_context=mtf_context,
                                scenario_analysis=scenario_analysis,
                                ema_interactions=assessment.ema_interactions,
                            )
                    except OSError as journal_exc:
                        scenario_journal_errors.append({
                            "symbol": symbol,
                            "error": f"SCENARIO_JOURNAL_WRITE_FAILED: {journal_exc}",
                        })
                except Exception as context_exc:
                    context_errors.append({
                        "symbol": symbol,
                        "error": f"TIMEFRAME_CONTEXT_UNAVAILABLE: {context_exc}",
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
            "higher_timeframe": "M5",
            "universe_count": len(symbols),
            "visible_symbol_count": len(visible_symbols),
            "rejected_symbols": rejected_symbols,
            "asset_classes": asset_classes,
            "assessed_count": len(assessments),
            "eligible_count": sum(item.eligible for item in assessments),
            "errors": errors,
            "history_quality": history_quality,
            "ema_journal_errors": ema_journal_errors,
            "ema_tick_history_errors": ema_tick_history_errors,
            "timeframe_context_errors": context_errors,
            "market_structure_errors": market_structure_errors,
            "scenario_journal_errors": scenario_journal_errors,
            "ranked": [item.to_dict() for item in ranked],
        }
