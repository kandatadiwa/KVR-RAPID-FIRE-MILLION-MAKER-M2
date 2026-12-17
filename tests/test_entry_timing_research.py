from __future__ import annotations

import pytest

import kvr_rapid_fire.entry_timing_research as research


def rising_bars(count: int = 100) -> list[dict[str, float | int]]:
    bars: list[dict[str, float | int]] = []
    for index in range(count):
        close = 100.0 + index * 0.1
        bars.append({
            "time": index + 1,
            "open": close - 0.04,
            "high": close + 0.06,
            "low": close - 0.06,
            "close": close,
        })
    return bars


def test_reclaim_candidate_does_not_require_previous_high_break(monkeypatch: pytest.MonkeyPatch):
    bars = rising_bars()
    # The prior candle reaches the EMA pullback zone. The current candle
    # reclaims above the previous close but remains below the previous high.
    bars[-2]["low"] = float(bars[-2]["close"]) - 0.55
    bars[-2]["high"] = float(bars[-2]["close"]) + 0.15
    bars[-1]["open"] = float(bars[-1]["close"]) - 0.08
    bars[-1]["high"] = float(bars[-1]["close"]) + 0.03
    bars[-1]["low"] = float(bars[-1]["open"]) - 0.03
    monkeypatch.setattr(research, "_atr_value", lambda _bars, _period: 1.0)

    result = research.assess_early_pullback_reclaim(
        bars, max_entry_extension_atr=1.0, max_signal_range_atr=1.0
    )

    assert float(bars[-1]["close"]) < float(bars[-2]["high"])
    assert result.direction == "BUY"
    assert result.setup is True
    assert result.reason == "RESEARCH_EARLY_PULLBACK_RECLAIM_CANDIDATE"
    assert result.stop_loss < result.reference_entry < result.take_profit


def test_research_candidate_rejects_large_extension(monkeypatch: pytest.MonkeyPatch):
    bars = rising_bars()
    bars[-2]["low"] = float(bars[-2]["close"]) - 0.55
    bars[-1]["open"] = float(bars[-1]["close"]) - 0.08
    bars[-1]["high"] = float(bars[-1]["close"]) + 0.03
    bars[-1]["low"] = float(bars[-1]["open"]) - 0.03
    monkeypatch.setattr(research, "_atr_value", lambda _bars, _period: 0.05)

    result = research.assess_early_pullback_reclaim(
        bars, max_entry_extension_atr=0.05, max_signal_range_atr=10.0
    )
    assert result.setup is False
    assert result.reason in {"ENTRY_TOO_EXTENDED_FROM_EMA9", "NO_ALIGNED_EMA_TREND"}


def test_research_candidate_requires_sufficient_history():
    result = research.assess_early_pullback_reclaim(rising_bars(30))
    assert result.setup is False
    assert result.reason == "INSUFFICIENT_M1_HISTORY"


def test_research_candidate_rejects_invalid_parameters():
    with pytest.raises(ValueError):
        research.assess_early_pullback_reclaim(rising_bars(), touch_lookback=0)
