from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    account_mode: str = "DEMO"
    trading_enabled: bool = False
    execution_armed: bool = True
    risk_per_trade: float = Field(default=4.0, gt=0, le=10)
    default_lot_size: float = Field(default=0.01, gt=0)
    max_total_open_risk: float = Field(default=15.0, gt=0)
    max_positions_per_asset: int = Field(default=2, ge=1)
    max_total_open_positions: int = Field(default=6, ge=1)
    virtual_capital_usd: float = Field(default=100.0, gt=0)
    m1_bars: int = Field(default=300, ge=100, le=5000)
    max_spread_atr_fraction: float = Field(default=0.15, gt=0, le=1)
    min_tick_age_seconds: int = Field(default=120, ge=1, le=3600)
    mt5_path: str = ""
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8765, ge=1024, le=65535)
    scan_interval_seconds: int = Field(default=3, ge=3, le=300)
    basket_poll_interval_seconds: float = Field(default=1.0, ge=0.25, le=10.0)
    journal_path: str = "data/execution_journal.jsonl"

    @property
    def effective_max_total_open_risk(self) -> float:
        return min(self.max_total_open_risk, 15.0)

    @property
    def effective_max_positions_per_asset(self) -> int:
        return min(self.max_positions_per_asset, 2)

    @property
    def effective_max_total_open_positions(self) -> int:
        return min(self.max_total_open_positions, 6)

    @property
    def configuration_warnings(self) -> list[dict[str, object]]:
        warnings: list[dict[str, object]] = []
        limits = (
            (
                "max_total_open_risk",
                self.max_total_open_risk,
                self.effective_max_total_open_risk,
            ),
            (
                "max_positions_per_asset",
                self.max_positions_per_asset,
                self.effective_max_positions_per_asset,
            ),
            (
                "max_total_open_positions",
                self.max_total_open_positions,
                self.effective_max_total_open_positions,
            ),
        )
        for name, requested, effective in limits:
            if requested != effective:
                warnings.append({
                    "setting": name,
                    "requested": requested,
                    "effective": effective,
                    "reason": (
                        "KVR safety ceiling enforced; requested value is retained "
                        "but not exceeded."
                    ),
                })
        return warnings

    @field_validator("account_mode")
    @classmethod
    def normalize_account_mode(cls, value: str) -> str:
        return value.strip().upper()

    @field_validator("log_level")
    @classmethod
    def normalize_log_level(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("Invalid log level")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
