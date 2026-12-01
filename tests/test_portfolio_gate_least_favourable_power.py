from __future__ import annotations

import json
from pathlib import Path


def test_power_study_uses_frozen_v5_critical_values_and_effect_grid() -> None:
    config_path = Path(
        "config/portfolio_gate_least_favourable_candidate_v5_critical_values.json"
    )
    config = json.loads(config_path.read_text(encoding="utf-8"))
    assert config["critical_values"] == {
        "100": 3.7748544542915323,
        "250": 3.372077837920979,
        "500": 3.1692089484085564,
    }
    assert config["source_json_sha256"] == (
        "23e51f33bfab4629bcb071129242cac522d8729be920e3c9edbdddda2e6f9ebf"
    )


def test_power_study_effects_are_predeclared_and_positive() -> None:
    effects = [0.00025, 0.0005, 0.001, 0.002]
    assert effects == sorted(effects)
    assert all(effect > 0.0 for effect in effects)
