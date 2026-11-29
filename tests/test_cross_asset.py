from __future__ import annotations

import pytest

from kvr_rapid_fire.cross_asset import build_cross_asset_intelligence


def _item(symbol: str, validation_return: float, trades: list[dict]) -> dict:
    return {
        "symbol": symbol,
        "status": "COMPLETED",
        "report": {
            "status": "RESEARCH_CANDIDATE",
            "validation": {
                "threshold_candidates": [{
                    "confidence_threshold": 0.60,
                    "trade_count": 12,
                    "net_mean_return": validation_return,
                    "net_compounded_return": 0.1,
                    "net_win_rate": 0.6,
                }]
            },
            "test": {"trades": trades},
        },
    }


def test_ranking_uses_validation_only_and_ignores_test_outcomes() -> None:
    positive = [{"signal_time": i * 60, "net_forward_return": 0.5} for i in range(1, 25)]
    negative = [{"signal_time": i * 60, "net_forward_return": -0.9} for i in range(1, 25)]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.002, positive), _item("BBB", 0.001, negative),
    ])
    assert [row["symbol"] for row in report["ranking"]] == ["AAA", "BBB"]
    assert report["ranking"][0]["ranking_basis"] == "VALIDATION_ONLY"
    assert report["portfolio_status"] == "RESEARCH_ONLY_NOT_EXECUTION_AUTHORIZED"


def test_test_redundancy_uses_exact_timestamp_union_and_zero_fill() -> None:
    a = [{"signal_time": i * 60, "net_forward_return": float(i)} for i in range(1, 25)]
    b = [{"signal_time": i * 60, "net_forward_return": float(i) * 2} for i in range(1, 25)]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, a), _item("BBB", 0.002, b),
    ])
    pair = report["test_period_redundancy"]["pairs"][0]
    assert pair["aligned_test_timestamps"] == 24
    assert pair["test_return_correlation"] == pytest.approx(1.0)
    assert pair["redundant_at_threshold"] is True


def test_insufficient_overlap_is_not_reported_as_zero_correlation() -> None:
    a = [{"signal_time": i * 60, "net_forward_return": 0.01} for i in range(1, 5)]
    b = [{"signal_time": i * 60, "net_forward_return": 0.02} for i in range(1, 5)]
    report = build_cross_asset_intelligence([
        _item("AAA", 0.001, a), _item("BBB", 0.002, b),
    ], min_correlation_observations=20)
    pair = report["test_period_redundancy"]["pairs"][0]
    assert pair["test_return_correlation"] is None
    assert pair["redundant_at_threshold"] is None


def test_skipped_and_failed_symbols_are_excluded_from_ranking() -> None:
    report = build_cross_asset_intelligence([
        {"symbol": "SKIP", "status": "SKIPPED"},
        {"symbol": "FAIL", "status": "FAILED"},
        _item("AAA", 0.001, []),
    ])
    assert [row["symbol"] for row in report["ranking"]] == ["AAA"]
    assert report["test_period_redundancy"]["pairs"] == []


@pytest.mark.parametrize("kwargs", [
    {"redundancy_threshold": 0},
    {"redundancy_threshold": 1.1},
    {"min_correlation_observations": 2},
])
def test_invalid_redundancy_configuration_is_rejected(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        build_cross_asset_intelligence([], **kwargs)
