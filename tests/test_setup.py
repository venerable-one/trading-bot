"""Milestone 0 smoke tests: the project is set up the way PLAN.md says."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def test_config_has_expected_defaults():
    config = yaml.safe_load((ROOT / "config.yaml").read_text())

    assert config["symbols"] == ["BTC/USDT", "ETH/USDT"]
    assert config["timeframe"] == "1h"
    assert config["fee_rate"] == 0.001        # 0.1% per side
    assert config["slippage_rate"] == 0.0005  # 0.05%
    assert config["starting_cash"] == 10000


def test_gitignore_covers_secrets_and_state():
    # Hard rule 5: these must never end up in the repo.
    ignored = (ROOT / ".gitignore").read_text().splitlines()
    for pattern in [".env", "data/", "*.db", "state/"]:
        assert pattern in ignored, f"{pattern} missing from .gitignore"
