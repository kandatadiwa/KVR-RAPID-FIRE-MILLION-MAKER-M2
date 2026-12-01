from __future__ import annotations

import json
from pathlib import Path

from scripts.run_portfolio_gate_least_favourable_candidate_confirmation import (
    EXPECTED_CRITICAL_VALUES,
    EXPECTED_DEVELOPMENT_JSON_SHA256,
    _load_frozen_configuration,
)


def test_confirmation_configuration_freezes_development_critical_values() -> None:
    config = _load_frozen_configuration()
    assert config["source_json_sha256"] == EXPECTED_DEVELOPMENT_JSON_SHA256
    assert {
        int(key): float(value) for key, value in config["critical_values"].items()
    } == EXPECTED_CRITICAL_VALUES
    assert config["confirmation_seed"] == 3030303
    assert config["confirmation_simulations_per_scenario"] == 5000


def test_confirmation_configuration_contains_the_full_predeclared_grid() -> None:
    config_path = Path(
        "config/portfolio_gate_least_favourable_candidate_v5_critical_values.json"
    )
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert len(config["distributions"]) == 3
    assert len(config["processes"]) == 6
    assert config["sample_sizes"] == [100, 250, 500]
    assert len(config["distributions"]) * len(config["processes"]) * len(
        config["sample_sizes"]
    ) == 54
