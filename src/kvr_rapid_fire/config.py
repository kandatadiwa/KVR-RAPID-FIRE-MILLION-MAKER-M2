import re
from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    account_mode: str = "DEMO"
    trading_enabled: bool = True
    execution_armed: bool = True
    bot_version_id: str = "M5M15_V1"
    magic_number: int = Field(default=26120505, ge=1, le=2_147_483_647)
    risk_per_trade: float = Field(default=4.0, gt=0, le=10)
    positions_per_setup: int = Field(default=3, ge=1, le=3)
    max_total_open_risk: float = Field(default=15.0, gt=0, le=20)
    max_positions_per_asset: int = Field(default=0, ge=0, le=1000)
    trailing_enabled: bool = False
    trailing_activation_r: float = Field(default=1.0, gt=0, le=5)
    trailing_atr_multiple: float = Field(default=1.5, gt=0, le=10)
    virtual_capital_usd: float = Field(default=100.0, gt=0)
    basket_profit_target_usd: float = Field(default=30.0, gt=0, le=1000)
    max_basket_loss_usd: float = Field(default=20.0, gt=0, le=1000)
    m1_bars: int = Field(default=300, ge=100, le=5000)
    max_spread_atr_fraction: float = Field(default=0.15, gt=0, le=1)
    min_tick_age_seconds: int = Field(default=120, ge=1, le=3600)
    mt5_path: str = ""
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8765, ge=1024, le=65535)
    scan_interval_seconds: int = Field(default=1, ge=1, le=300)

    @field_validator("bot_version_id")
    @classmethod
    def normalize_bot_version_id(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,31}", normalized):
            raise ValueError("BOT_VERSION_ID must be 1-32 letters, digits, underscores or hyphens")
        return normalized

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
