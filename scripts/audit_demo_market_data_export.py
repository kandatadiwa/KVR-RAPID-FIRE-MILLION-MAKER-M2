from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
from pathlib import Path
from typing import Any

REQUIRED_COLUMNS = (
    "time",
    "open",
    "high",
    "low",
    "close",
    "tick_volume",
    "spread",
    "real_volume",
)
GAP_THRESHOLD_SECONDS = 90


def _percentile(values: list[float], probability: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _parse_metadata(lines: list[str]) -> tuple[dict[str, str], int]:
    metadata: dict[str, str] = {}
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            key_value = stripped[1:].strip()
            if "=" in key_value:
                key, value = key_value.split("=", 1)
                metadata[key.strip()] = value.strip()
            continue
        return metadata, index
    raise ValueError("The export contains metadata but no CSV header or bar rows.")


def _metadata_json(metadata: dict[str, str], key: str) -> dict[str, Any] | None:
    value = metadata.get(key)
    if value is None:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Metadata field {key!r} is not valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"Metadata field {key!r} must contain a JSON object.")
    return parsed


def audit_market_data_export(path: Path) -> dict[str, Any]:
    """Independently audit an exported DEMO M1 CSV without repairing its contents."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    try:
        lines = raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError as exc:
        raise ValueError("The export must be UTF-8 or UTF-8 with a BOM.") from exc

    metadata, header_index = _parse_metadata(lines)
    reader = csv.DictReader(lines[header_index:])
    fieldnames = reader.fieldnames or []
    missing_columns = [column for column in REQUIRED_COLUMNS if column not in fieldnames]
    if missing_columns:
        raise ValueError(f"Export is missing required columns: {', '.join(missing_columns)}")

    row_count = 0
    malformed_rows = 0
    invalid_ohlc = 0
    invalid_spread_or_volume = 0
    duplicate_timestamps = 0
    out_of_order_timestamps = 0
    gaps: list[dict[str, int]] = []
    previous_timestamp: int | None = None
    timestamp_values: list[int] = []
    spread_points: list[float] = []

    for row in reader:
        row_count += 1
        try:
            timestamp = int(row["time"])
        except (KeyError, TypeError, ValueError, OverflowError):
            malformed_rows += 1
            out_of_order_timestamps += 1
            continue

        try:
            open_price = float(row["open"])
            high = float(row["high"])
            low = float(row["low"])
            close = float(row["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            invalid_ohlc += 1
            malformed_rows += 1
        else:
            prices = (open_price, high, low, close)
            if (
                any(not math.isfinite(value) or value <= 0 for value in prices)
                or high < low
                or high < max(open_price, close)
                or low > min(open_price, close)
            ):
                invalid_ohlc += 1

        try:
            tick_volume = int(row["tick_volume"])
            spread = int(row["spread"])
            real_volume = int(row["real_volume"])
        except (KeyError, TypeError, ValueError, OverflowError):
            malformed_rows += 1
            invalid_spread_or_volume += 1
        else:
            if spread < 0 or tick_volume < 0 or real_volume < 0:
                invalid_spread_or_volume += 1
            spread_points.append(float(spread))

        if timestamp <= 0:
            out_of_order_timestamps += 1
            continue
        if previous_timestamp is not None:
            delta = timestamp - previous_timestamp
            if delta == 0:
                duplicate_timestamps += 1
            elif delta < 0:
                out_of_order_timestamps += 1
            elif delta > GAP_THRESHOLD_SECONDS:
                gaps.append({
                    "from_time": previous_timestamp,
                    "to_time": timestamp,
                    "elapsed_seconds": delta,
                    "intervals_elapsed": max(1, round(delta / 60)),
                })
        timestamp_values.append(timestamp)
        previous_timestamp = timestamp

    exported_quality = _metadata_json(metadata, "history_quality")
    history_window = _metadata_json(metadata, "history_window")
    symbol_contract = _metadata_json(metadata, "symbol_contract")
    try:
        requested_bars = int(metadata["requested_bars"])
        declared_received_bars = int(metadata["received_bars"])
    except (KeyError, ValueError) as exc:
        raise ValueError(
            "Export must include integer requested_bars and received_bars metadata."
        ) from exc

    safety_errors = []
    if metadata.get("account_mode") != "DEMO":
        safety_errors.append("ACCOUNT_MODE_NOT_DEMO")
    if metadata.get("execution_mode") != "READ_ONLY":
        safety_errors.append("EXECUTION_MODE_NOT_READ_ONLY")
    if metadata.get("timeframe") != "M1":
        safety_errors.append("TIMEFRAME_NOT_M1")
    if metadata.get("commission_assumption") != "NOT_CAPTURED":
        safety_errors.append("COMMISSION_CAPTURE_STATUS_UNEXPECTED")
    if metadata.get("slippage_assumption") != "NOT_CAPTURED":
        safety_errors.append("SLIPPAGE_CAPTURE_STATUS_UNEXPECTED")

    computed_quality = {
        "bar_count": row_count,
        "timestamped_bar_count": len(timestamp_values),
        "invalid_ohlc_count": invalid_ohlc,
        "duplicate_timestamp_count": duplicate_timestamps,
        "out_of_order_timestamp_count": out_of_order_timestamps,
        "gap_count": len(gaps),
        "max_gap_seconds": max(
            (gap["elapsed_seconds"] for gap in gaps), default=0
        ),
        "gap_threshold_seconds": GAP_THRESHOLD_SECONDS,
        "calendar_adjustment_applied": False,
    }
    quality_comparison: dict[str, Any] = {}
    if exported_quality is not None:
        for key in (
            "bar_count",
            "timestamped_bar_count",
            "invalid_ohlc_count",
            "duplicate_timestamp_count",
            "out_of_order_timestamp_count",
            "gap_count",
            "max_gap_seconds",
        ):
            if key in exported_quality:
                quality_comparison[key] = {
                    "exported": exported_quality[key],
                    "recomputed": computed_quality[key],
                    "matches": exported_quality[key] == computed_quality[key],
                }

    integrity_errors = []
    if malformed_rows:
        integrity_errors.append("MALFORMED_ROWS_PRESENT")
    if invalid_ohlc:
        integrity_errors.append("INVALID_OHLC_PRESENT")
    if invalid_spread_or_volume:
        integrity_errors.append("INVALID_SPREAD_OR_VOLUME_PRESENT")
    if duplicate_timestamps:
        integrity_errors.append("DUPLICATE_TIMESTAMPS_PRESENT")
    if out_of_order_timestamps:
        integrity_errors.append("OUT_OF_ORDER_TIMESTAMPS_PRESENT")
    if row_count != declared_received_bars:
        integrity_errors.append("DECLARED_RECEIVED_BAR_COUNT_MISMATCH")
    if quality_comparison and any(
        not item["matches"] for item in quality_comparison.values()
    ):
        integrity_errors.append("EXPORTED_QUALITY_AUDIT_MISMATCH")

    if safety_errors:
        status = "REJECTED_SAFETY_METADATA"
    elif integrity_errors:
        status = "FAIL_INTEGRITY"
    elif gaps:
        status = "PASS_INTEGRITY_WITH_REVIEWABLE_TIME_GAPS"
    else:
        status = "PASS_INTEGRITY"

    spread_summary = {
        "unit": "broker-reported points per M1 bar",
        "count": len(spread_points),
        "minimum": min(spread_points) if spread_points else None,
        "median": statistics.median(spread_points) if spread_points else None,
        "p95": _percentile(spread_points, 0.95),
        "maximum": max(spread_points) if spread_points else None,
        "price_unit_conversion": (
            "multiply points by symbol_contract.point when that contract field is valid"
        ),
    }
    return {
        "status": status,
        "source_file": path.name,
        "source_sha256": digest,
        "metadata": {
            "symbol": metadata.get("symbol"),
            "timeframe": metadata.get("timeframe"),
            "account_mode": metadata.get("account_mode"),
            "execution_mode": metadata.get("execution_mode"),
            "server": metadata.get("server"),
            "company": metadata.get("company"),
            "currency": metadata.get("currency"),
            "generated_at": metadata.get("generated_at"),
            "requested_bars": requested_bars,
            "declared_received_bars": declared_received_bars,
            "commission_assumption": metadata.get("commission_assumption"),
            "slippage_assumption": metadata.get("slippage_assumption"),
            "spread_field": metadata.get("spread_field"),
        },
        "history_window_metadata": history_window,
        "symbol_contract_metadata": symbol_contract,
        "row_count": row_count,
        "first_row_timestamp": timestamp_values[0] if timestamp_values else None,
        "last_row_timestamp": timestamp_values[-1] if timestamp_values else None,
        "computed_quality": computed_quality,
        "exported_quality_comparison": quality_comparison,
        "malformed_row_count": malformed_rows,
        "invalid_spread_or_volume_count": invalid_spread_or_volume,
        "integrity_errors": integrity_errors,
        "safety_errors": safety_errors,
        "spread_summary": spread_summary,
        "gaps": gaps,
        "interpretation": (
            "No rows were repaired, filled, deduplicated, or reordered. Gaps greater "
            "than 90 seconds are elapsed-time observations only; weekends, sessions, "
            "holidays, and broker pauses are not inferred. Spread is retained in "
            "broker-reported points per M1 bar, not treated as a tick-level executable "
            "spread series. Commission and slippage remain uncaptured and must be "
            "measured or supplied separately before net-performance analysis."
        ),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Independently audit a raw KVR DEMO M1 market-data CSV export."
    )
    parser.add_argument("input", type=Path, help="Raw DEMO M1 CSV export")
    parser.add_argument(
        "--output",
        type=Path,
        help="Audit JSON destination (default: <input>.audit.json)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    report = audit_market_data_export(args.input)
    output = args.output or args.input.with_suffix(".audit.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Status: {report['status']}")
    print(f"Symbol: {report['metadata']['symbol']}")
    print(f"Bars: {report['row_count']}/{report['metadata']['requested_bars']} requested")
    print(f"SHA-256: {report['source_sha256']}")
    print(f"Audit JSON: {output}")
    print("Commission captured: NO")
    print("Slippage captured: NO")
    return 0 if report["status"].startswith("PASS_") else 2


if __name__ == "__main__":
    raise SystemExit(main())
