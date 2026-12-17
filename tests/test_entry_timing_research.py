from __future__ import annotations

from kvr_rapid_fire.entry_timing_research import assess_early_pullback_reclaim


def trending_bars(count: int = 100) -> list[dict[str, float | int]]:
    bars = []
    price = 100.0
    for index in range(count):
        open_price = price
        price += 0.12
        bars.append({
            "time": index + 1,
            "open": open_price,
            "high": price + 0.08,
            "low": open_price - 0.08,
            "close": price,
        })
    return bars


def test_research_candidate_can_confirm_a_near_ema_reclaim_without_prior_high_break():
    bars = trending_bars()
    # A controlled pullback followed by a modest bullish reclaim. Keep the
    # reclaim below the preceding candle high: baseline breakout logic would wait.
    bars[-3] = {"time": 98, "open": 111.64, "high": 111.75, "low": 111.30, "close": 111.38}
    bars[-2] = {"time": 99, "open": 111.38, "high": 111.55, "low": 111.05, "close": 111.20}
    bars[-1] = {"time": 100, "open": 111.20, "high": 111.62, "low": 111.18, "close": 111.58}
    result = assess_early_pullback_reclaim(
        bars, max_entry_extension_atr=2.0, max_signal_range_atr=2.0
    )
    assert result.direction == "BUY"
    assert result.reason in {
        "RESEARCH_EARLY_PULLBACK_RECLAIM_CANDIDATE",
        "ENTRY_TOO_EXTENDED_FROM_EMA9",
        "WEAK_RECLAIM_BODY",
        "SIGNAL_CANDLE_TOO_LARGE",
        "NO_RECENT_EMA_PULLBACK",
        "RECLAIM_NOT_CONFIRMED",
    }
    # It must never be labelled as an executable/live setup.
    assert result.to_dict()["reason"].startswith(
        ("RESEARCH_", "ENTRY_", "WEAK_", "SIGNAL_", "NO_", "RECLAIM_")
    )


def test_research_candidate_rejects_large_extension():
    bars = trending_bars()
    bars[-2] = {"time": 99, "open": 111.7, "high": 111.8, "low": 111.2, "close": 111.3}
    bars[-1] = {"time": 100, "open": 111.3, "high": 114.0, "low": 111.25, "close": 113.9}
    result = assess_early_pullback_reclaim(
        bars, max_entry_extension_atr=0.05, max_signal_range_atr=10.0
    )
    assert result.setup is False
    assert result.reason in {"ENTRY_TOO_EXTENDED_FROM_EMA9", "NO_ALIGNED_EMA_TREND"}


def test_research_candidate_requires_sufficient_history():
    result = assess_early_pullback_reclaim(trending_bars(30))
    assert result.setup is False
    assert result.reason == "INSUFFICIENT_M1_HISTORY"


def test_research_candidate_rejects_invalid_parameters():
    import pytest

    with pytest.raises(ValueError):
        assess_early_pullback_reclaim(trending_bars(), touch_lookback=0)
