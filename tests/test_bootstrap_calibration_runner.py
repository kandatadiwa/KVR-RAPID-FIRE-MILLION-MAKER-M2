from __future__ import annotations

import argparse
import csv

import pytest

from scripts.run_bootstrap_calibration import _floats, _integers, _strings, _write_csv


def test_calibration_runner_parses_parameter_lists() -> None:
    assert _integers("20, 50,100") == (20, 50, 100)
    assert _floats("0, 0.5,-0.7") == (0.0, 0.5, -0.7)
    assert _strings("gaussian, student_t5") == ("GAUSSIAN", "STUDENT_T5")


@pytest.mark.parametrize(
    ("parser", "value"),
    [(_integers, "x,2"), (_floats, "0.1,nope"), (_strings, " , ")],
)
def test_calibration_runner_rejects_invalid_lists(parser, value: str) -> None:
    with pytest.raises(argparse.ArgumentTypeError):
        parser(value)


def test_calibration_runner_writes_flat_csv(tmp_path) -> None:
    rows = [
        {"method": "RAW", "rate": 0.05},
        {"method": "HAC", "rate": 0.06},
    ]
    output = tmp_path / "calibration.csv"
    _write_csv(output, rows)
    with output.open(encoding="utf-8", newline="") as handle:
        parsed = list(csv.DictReader(handle))
    assert parsed == [
        {"method": "RAW", "rate": "0.05"},
        {"method": "HAC", "rate": "0.06"},
    ]


def test_calibration_runner_rejects_empty_csv(tmp_path) -> None:
    with pytest.raises(ValueError, match="no scenario rows"):
        _write_csv(tmp_path / "empty.csv", [])
