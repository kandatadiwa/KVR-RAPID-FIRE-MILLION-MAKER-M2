from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

_MODULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "audit_demo_market_data_export.py"
)
_MODULE_SPEC = importlib.util.spec_from_file_location(
    "audit_demo_market_data_export", _MODULE_PATH
)
if _MODULE_SPEC is None or _MODULE_SPEC.loader is None:
    raise RuntimeError("Could not load the DEMO M1 export audit script.")
_MODULE = importlib.util.module_from_spec(_MODULE_SPEC)
_MODULE_SPEC.loader.exec_module(_MODULE)
audit_market_data_export = _MODULE.audit_market_data_export


def _write_export(
    path: Path,
    bars: list[dict[str, Any]],
    *,
    account_mode: str = "DEMO",
    quality_override: dict[str, Any] | None = None,
) -> None:
    timestamps = [int(bar["time"]) for bar in bars if int(bar["time"]) > 0]
    gaps = [
        int(current["time"]) - int(previous["time"])
        for previous, current in zip(bars, bars[1:], strict=False)
        if int(current["time"]) - int(previous["time"]) > 90
    ]
    duplicates = sum(
        int(current["time"]) == int(previous["time"])
        for previous, current in zip(bars, bars[1:], strict=False)
    )
    out_of_order = sum(
        int(current["time"]) < int(previous["time"])
        for previous, current in zip(bars, bars[1:], strict=False)
    )
    invalid_ohlc = sum(
        float(bar["high"]) < max(float(bar["open"]), float(bar["close"]))
        or float(bar["low"]) > min(float(bar["open"]), float(bar["close"]))
        or float(bar["high"]) < float(bar["low"])
        for bar in bars
    )
    quality = {
        "bar_count": len(bars),
        "timestamped_bar_count": len(timestamps),
        "invalid_ohlc_count": invalid_ohlc,
        "duplicate_timestamp_count": duplicates,
        "out_of_order_timestamp_count": out_of_order,
        "gap_count": len(gaps),
        "max_gap_seconds": max(gaps, default=0),
    }
    if quality_override is not None:
        quality = quality_override

    metadata = [
        "# symbol=XAUUSD",
        "# timeframe=M1",
        f"# account_mode={account_mode}",
        "# execution_mode=READ_ONLY",
        "# server=Deriv-Demo",
        "# company=Deriv.com Limited",
        "# currency=USD",
        "# generated_at=2026-12-01T20:00:00+00:00",
        "# requested_bars=50000",
        f"# received_bars={len(bars)}",
        (
    history_window = {
        "first_bar_time": timestamps[0] if timestamps else None,
        "last_bar_time": timestamps[-1] if timestamps else None,
    }
            f"{json.dumps(history_window)}"
            f"{json.dumps({'first_bar_time': timestamps[0] if timestamps else None, 'last_bar_time': timestamps[-1] if timestamps else None})}"
        ),
        f"# history_quality={json.dumps(quality)}",
        (
            "# symbol_contract="
            f"{json.dumps({'digits': 2, 'point': 0.01, 'tick_size': 0.01})}"
        ),
        "# commission_assumption=NOT_CAPTURED",
        "# slippage_assumption=NOT_CAPTURED",
        "# spread_field=broker-reported points per M1 bar",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        handle.write("\n".join(metadata) + "\n")
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "time",
                "open",
                "high",
                "low",
                "close",
                "tick_volume",
                "spread",
                "real_volume",
            ],
        )
        writer.writeheader()
        writer.writerows(bars)


def _bars(timestamps: list[int]) -> list[dict[str, int | float]]:
    return [
        {
            "time": timestamp,
            "open": 2000.0 + index,
            "high": 2001.0 + index,
            "low": 1999.0 + index,
            "close": 2000.5 + index,
            "tick_volume": 100 + index,
            "spread": 12 + index,
            "real_volume": 0,
        }
        for index, timestamp in enumerate(timestamps)
    ]


def test_export_audit_recomputes_integrity_and_spread_summary(tmp_path: Path) -> None:
    path = tmp_path / "XAUUSD.csv"
    _write_export(path, _bars([1_700_000_000, 1_700_000_060, 1_700_000_180]))

    report = audit_market_data_export(path)

    assert report["status"] == "PASS_INTEGRITY_WITH_REVIEWABLE_TIME_GAPS"
    assert report["row_count"] == 3
    assert report["metadata"]["account_mode"] == "DEMO"
    assert report["computed_quality"]["gap_count"] == 1
    assert report["computed_quality"]["max_gap_seconds"] == 120
    assert all(
        item["matches"]
        for item in report["exported_quality_comparison"].values()
    )
    assert report["spread_summary"]["count"] == 3
    assert report["spread_summary"]["median"] == 13
    assert len(report["source_sha256"]) == 64
    assert report["metadata"]["commission_assumption"] == "NOT_CAPTURED"
    assert report["metadata"]["slippage_assumption"] == "NOT_CAPTURED"


def test_export_audit_rejects_real_account_metadata(tmp_path: Path) -> None:
    path = tmp_path / "real.csv"
    _write_export(path, _bars([1_700_000_000, 1_700_000_060]), account_mode="REAL")

    report = audit_market_data_export(path)

    assert report["status"] == "REJECTED_SAFETY_METADATA"
    assert report["safety_errors"] == ["ACCOUNT_MODE_NOT_DEMO"]


def test_export_audit_fails_on_duplicate_and_out_of_order_timestamps(
    tmp_path: Path,
) -> None:
    path = tmp_path / "unordered.csv"
    _write_export(
        path,
        _bars([1_700_000_000, 1_700_000_000, 1_699_999_940]),
    )

    report = audit_market_data_export(path)

    assert report["status"] == "FAIL_INTEGRITY"
    assert report["computed_quality"]["duplicate_timestamp_count"] == 1
    assert report["computed_quality"]["out_of_order_timestamp_count"] == 1
    assert "DUPLICATE_TIMESTAMPS_PRESENT" in report["integrity_errors"]
    assert "OUT_OF_ORDER_TIMESTAMPS_PRESENT" in report["integrity_errors"]


def test_export_audit_fails_on_invalid_ohlc(tmp_path: Path) -> None:
    path = tmp_path / "invalid.csv"
    bars = _bars([1_700_000_000, 1_700_000_060])
    bars[1]["high"] = 1000.0
    _write_export(path, bars)

    report = audit_market_data_export(path)

    assert report["status"] == "FAIL_INTEGRITY"
    assert report["computed_quality"]["invalid_ohlc_count"] == 1
    assert "INVALID_OHLC_PRESENT" in report["integrity_errors"]


def test_export_audit_fails_when_exported_quality_does_not_match(
    tmp_path: Path,
) -> None:
    path = tmp_path / "mismatch.csv"
    _write_export(
        path,
        _bars([1_700_000_000, 1_700_000_180]),
        quality_override={
            "bar_count": 2,
            "timestamped_bar_count": 2,
            "invalid_ohlc_count": 0,
            "duplicate_timestamp_count": 0,
            "out_of_order_timestamp_count": 0,
            "gap_count": 0,
            "max_gap_seconds": 0,
        },
    )

    report = audit_market_data_export(path)

    assert report["status"] == "FAIL_INTEGRITY"
    assert "EXPORTED_QUALITY_AUDIT_MISMATCH" in report["integrity_errors"]


def test_export_audit_rejects_missing_required_columns(tmp_path: Path) -> None:
    path = tmp_path / "missing.csv"
    path.write_text(
        "# account_mode=DEMO\n# execution_mode=READ_ONLY\n"
        "# timeframe=M1\n# requested_bars=100\n# received_bars=0\n"
        "time,open,close\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="missing required columns"):
        audit_market_data_export(path)
