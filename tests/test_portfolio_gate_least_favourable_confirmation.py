from __future__ import annotations

import json
from pathlib import Path


def test_confirmation_configuration_freezes_development_critical_values() -> None:
    config_path = Path(
        "config/portfolio_gate_least_favourable_candidate_v5_critical_values.json"
    )
    config = json.loads(config_path.read_text(encoding="utf-8"))

    assert config["source_json_sha256"] == (
        "23e51f33bfab4629bcb071129242cac522d8729be920e3c9edbdddda2e6f9ebf"
    )
    assert {
        int(key): float(value) for key, value in config["critical_values"].items()
    } == {
        100: 3.7748544542915323,
        250: 3.372077837920979,
        500: 3.1692089484085564,
    }
    assert config["confirmation_seed"] == 3030303
    assert config["confirmation_simulations_per_scenario"] == 5000
    assert config["one_sided_alpha"] == 0.025
    assert "Bonferroni-adjusted" in config["confirmation_familywise_interval"]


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
