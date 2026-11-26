"""Runtime settings, the URL guard and secrets (§2, §3, §16; addendum G5; user decision U-Q4).

* ``load_settings`` is the **only** code that reads ``.env`` (python-dotenv, explicit path, never into
  ``os.environ``). Only ``DELTA_API_KEY`` and ``DELTA_API_SECRET`` are taken from it; URLs come from TOML.
* URL guard: ``env="demo"`` accepts only ``https``/``wss`` hosts under ``.testnet.deltaex.org``;
  ``env="sim"`` accepts only ``http``/``ws`` on ``127.0.0.1:<port>``; ``env="live"`` needs ``live_flag=True``
  and a file named ``live.toml`` (neither is used in this project).
* Every number is an ``int`` or a ``Decimal`` (TOML floats are parsed as ``Decimal``; a float never reaches a
  model). Secrets are ``SecretStr`` and never appear in ``repr``/``str``/dumps or in error messages.
* ``config/research.toml`` is never loaded here; only ``deltabot.research`` reads it.
"""

from __future__ import annotations

import ipaddress
import os
import re
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    SecretStr,
    StrictBool,
    StrictInt,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

__all__ = [
    "ConfigError",
    "DmsConfig",
    "ExecutionConfig",
    "Paths",
    "RiskLimits",
    "SafetyConfig",
    "Settings",
    "load_settings",
]

ENV_KEY = "DELTA_API_KEY"
ENV_SECRET = "DELTA_API_SECRET"
DEMO_HOST_SUFFIX = ".testnet.deltaex.org"
SIM_HOST = "127.0.0.1"
_HOST_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+")
_URL_FIELDS = ("rest_url", "ws_public_url", "ws_private_url")
_LIVE_CONTEXT_KEY = "live_ok"


class ConfigError(Exception):
    """Fatal configuration error (``FatalConfig`` in the domain taxonomy; 02 maps it).

    Deliberately not a ``ValueError``: raised inside a pydantic validator it propagates unchanged.
    """


def _decimal_no_float(v: object) -> object:
    if isinstance(v, bool | float):
        raise ValueError("must be an integer or Decimal, never a float or bool")
    if isinstance(v, int):
        return Decimal(v)
    return v


Dec = Annotated[Decimal, BeforeValidator(_decimal_no_float)]

_MODEL = ConfigDict(frozen=True, extra="forbid", strict=False)


class RiskLimits(BaseModel):
    """J§3.7 / §4 ``10_risk``. Fractions are of equity unless named ``_r`` (multiples of 1R)."""

    model_config = _MODEL

    risk_per_trade: Dec
    cost_hurdle_r: Dec
    entry_band: Dec
    hard_limit_band: Dec
    stop_band: Dec
    leverage: StrictInt
    margin_mode: Literal["isolated"]
    auto_topup: Literal[False]
    liquidation_buffer: Dec
    max_gross_exposure: Dec
    max_symbol_exposure: Dec
    max_correlated_risk_r: Dec
    daily_stop: Dec
    flatten_at: Dec
    drawdown_lock: Dec
    loss_streak_len: StrictInt
    loss_streak_multiplier: Dec
    max_contracts_per_position: StrictInt
    max_contracts_hard_ceiling: StrictInt
    reference_equity_usd: Dec

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not 0 < self.risk_per_trade < Decimal("0.05"):
            raise ValueError("risk_per_trade must be in (0, 0.05)")
        if not self.entry_band < self.hard_limit_band < self.stop_band:
            raise ValueError("entry_band < hard_limit_band < stop_band is required")
        if not 0 > self.daily_stop > self.flatten_at > self.drawdown_lock:
            raise ValueError("0 > daily_stop > flatten_at > drawdown_lock is required")
        if not 1 <= self.leverage <= 10:
            raise ValueError("leverage must be in [1, 10]")
        if not 1 <= self.max_contracts_per_position <= self.max_contracts_hard_ceiling:
            raise ValueError("1 <= max_contracts_per_position <= max_contracts_hard_ceiling is required")
        if not 0 < self.loss_streak_multiplier <= 1:
            raise ValueError("loss_streak_multiplier must be in (0, 1]")
        return self


class SafetyConfig(BaseModel):
    """J§3.5, §3.6 A2, §3.7 and §4 ``11_safety``: freshness, guards, throttles, timers."""

    model_config = _MODEL

    runaway_max_placements_per_min: StrictInt
    runaway_max_identical_rejects: StrictInt
    mark_max_age_s: Dec
    ob_l1_max_age_s: Dec
    ws_heartbeat_max_age_s: Dec
    reconcile_max_age_s: Dec
    skew_warn_s: Dec
    skew_block_s: Dec
    loop_lag_max_s: Dec
    index_divergence: Dec
    maintenance_lead_min: StrictInt
    post_auction_clean_bars: StrictInt
    funding_guard_min: StrictInt
    reconcile_interval_s: Dec
    heartbeat_row_interval_s: Dec
    naked_replace_after_s: Dec
    naked_flatten_after_s: Dec
    naked_flatten_attempts: StrictInt
    naked_flatten_interval_s: Dec
    naked_flatten_band: Dec
    unknown_code_cooloff_bars: StrictInt
    unknown_code_window_h: StrictInt
    unknown_code_max_in_window: StrictInt
    unknown_cancel_resolve_s: Dec
    read_retry_backoff_s: tuple[Dec, ...]
    watchdog_poll_s: Dec
    watchdog_bot_stale_s: Dec
    watchdog_self_stale_s: Dec

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not 0 < self.skew_warn_s < self.skew_block_s:
            raise ValueError("0 < skew_warn_s < skew_block_s is required")
        if not 0 < self.naked_replace_after_s < self.naked_flatten_after_s:
            raise ValueError("0 < naked_replace_after_s < naked_flatten_after_s is required")
        if not self.reconcile_interval_s < self.reconcile_max_age_s:
            raise ValueError("reconcile_interval_s < reconcile_max_age_s is required")
        if not self.watchdog_poll_s < self.watchdog_bot_stale_s:
            raise ValueError("watchdog_poll_s < watchdog_bot_stale_s is required")
        return self


class DmsConfig(BaseModel):
    """J§3.1 and §4 ``11_safety`` dead man switch. Policy ``off`` for bracket-only strategies."""

    model_config = _MODEL

    policy: Literal["off", "armed", "armed_long"]
    armed_ack_interval_s: Dec
    armed_ttl_s: Dec
    armed_long_ack_interval_s: Dec
    armed_long_ttl_s: Dec
    liveness_max_age_s: Dec

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not (
            self.armed_ack_interval_s < self.armed_ttl_s
            and self.armed_long_ack_interval_s < self.armed_long_ttl_s
        ):
            raise ValueError("every DMS ack interval must be shorter than its ttl")
        return self


class ExecutionConfig(BaseModel):
    """J§3.2 entry tactic, §3.7 exit tactic, §3.6 A8 exerciser."""

    model_config = _MODEL

    entry_tactic: Literal["ioc_at_cap", "post_only_chase"]
    exit_first_band: Dec
    exit_retry_band: Dec
    exit_retry_attempts: StrictInt
    ioc_fallback_cancel_after_s: Dec
    exerciser_attended_only: StrictBool
    exerciser_hours_utc: tuple[StrictInt, StrictInt]

    @field_validator("exerciser_hours_utc")
    @classmethod
    def _hours(cls, v: tuple[int, int]) -> tuple[int, int]:
        if not 0 <= v[0] < v[1] <= 24:
            raise ValueError("exerciser_hours_utc must be [start, end) with 0 <= start < end <= 24")
        return v


class Paths(BaseModel):
    """Runtime directories. Relative paths in TOML resolve against the project root."""

    model_config = _MODEL

    var_dir: Path
    journal_dir: Path
    log_dir: Path
    reports_dir: Path


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def _check_url(field: str, url: str, env: str) -> None:
    def bad(reason: str) -> ConfigError:
        return ConfigError(f"{field}: {reason} (env={env}, url={url!r})")

    is_ws = field != "rest_url"
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise bad("malformed URL") from exc
    secure = "wss" if is_ws else "https"
    want = ("ws" if is_ws else "http") if env == "sim" else secure
    if parts.scheme != want:
        raise bad(f"scheme must be {want}://")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise bad("userinfo is not allowed")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise bad("a base URL has no path, query or fragment")
    host = parts.hostname or ""
    if env == "sim":
        if host != SIM_HOST or port is None:
            raise bad(f"sim accepts only {want}://{SIM_HOST}:<port>")
        return
    if port not in (None, 443):
        raise bad("non-default port")
    if not _HOST_RE.fullmatch(host) or _is_ip(host) or host == "localhost":
        raise bad("host must be a DNS name (no IP literal, no loopback)")
    if env == "demo" and not host.endswith(DEMO_HOST_SUFFIX):
        raise bad(f"demo host must end with {DEMO_HOST_SUFFIX}")


class Settings(BaseModel):
    """Runtime settings. Frozen; the URL guard runs on every construction."""

    model_config = _MODEL

    env: Literal["demo", "live", "sim"]
    rest_url: str
    ws_public_url: str
    ws_private_url: str
    api_key: SecretStr
    api_secret: SecretStr
    user_agent: str = "deltabot/0.1"
    bot_tag: str
    symbols: tuple[str, ...] = ("BTCUSD", "ETHUSD")
    exerciser_symbol: str = "SOLUSD"
    risk: RiskLimits
    safety: SafetyConfig
    dms: DmsConfig
    execution: ExecutionConfig
    paths: Paths
    strategy_params_path: Path
    error_codes_path: Path

    @field_validator("bot_tag")
    @classmethod
    def _bot_tag(cls, v: str) -> str:
        if len(v) != 3 or not (v.isascii() and v.isalnum()):
            raise ValueError("bot_tag must be exactly 3 ASCII alphanumeric characters")
        return v

    @model_validator(mode="after")
    def _guard(self, info: ValidationInfo) -> Self:
        if not self.symbols or self.exerciser_symbol in self.symbols:
            raise ConfigError(
                "exerciser_symbol must not be a traded symbol, and symbols must be non-empty (A8)"
            )
        if self.env == "live" and not (info.context or {}).get(_LIVE_CONTEXT_KEY, False):
            raise ConfigError("env=live requires live_flag=True and config/live.toml")
        for field in _URL_FIELDS:
            _check_url(field, getattr(self, field), self.env)
        return self


def _format_validation(exc: ValidationError) -> str:
    lines = []
    for err in exc.errors(include_input=False, include_url=False):
        loc = ".".join(str(p) for p in err["loc"]) or "settings"
        lines.append(f"{loc}: {err['msg']}")
    return "; ".join(lines)


def _read_keys(env_file: Path | None) -> dict[str, str | None]:
    if env_file is None:
        return {k: os.environ.get(k) for k in (ENV_KEY, ENV_SECRET)}
    if not env_file.is_file():
        raise ConfigError(f"env file not found: {env_file}")
    values = dotenv_values(env_file)
    return {k: values.get(k) for k in (ENV_KEY, ENV_SECRET)}


def _secret(name: str, value: str | None) -> SecretStr:
    if value is None or not value.strip():
        raise ConfigError(f"{name} is missing or empty")
    if any(c.isspace() for c in value):
        raise ConfigError(f"{name} must not contain whitespace")
    return SecretStr(value)


def _resolve(root: Path, value: object) -> object:
    if isinstance(value, str):
        p = Path(value)
        return p if p.is_absolute() else root / p
    return value


def _resolve_paths(raw: dict[str, Any], root: Path) -> None:
    for name in ("strategy_params_path", "error_codes_path"):
        if name in raw:
            raw[name] = _resolve(root, raw[name])
    if isinstance(raw.get("paths"), dict):
        raw["paths"] = {k: _resolve(root, v) for k, v in raw["paths"].items()}


def load_settings(toml_path: Path, env_file: Path | None, *, live_flag: bool = False) -> Settings:
    """Load ``toml_path`` plus the two API secrets from ``env_file`` (or the process env when ``None``).

    Relative paths in the TOML resolve against the project root, the parent of the TOML file's folder.
    Any problem raises ``ConfigError``; secret values never appear in its message.
    """
    if not toml_path.is_file():
        raise ConfigError(f"config file not found: {toml_path}")
    try:
        with toml_path.open("rb") as fh:
            raw: dict[str, Any] = tomllib.load(fh, parse_float=Decimal)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {toml_path}: {exc}") from exc

    for forbidden in ("api_key", "api_secret"):
        if forbidden in raw:
            raise ConfigError(f"{forbidden} must come from the .env file, never from TOML")

    env = raw.get("env")
    if env == "live":
        if not live_flag or toml_path.name != "live.toml":
            raise ConfigError("env=live requires live_flag=True and config/live.toml")
    elif live_flag:
        raise ConfigError("live_flag is only valid with env=live")

    keys = _read_keys(env_file)
    raw["api_key"] = _secret(ENV_KEY, keys[ENV_KEY])
    raw["api_secret"] = _secret(ENV_SECRET, keys[ENV_SECRET])

    _resolve_paths(raw, toml_path.resolve().parent.parent)

    try:
        return Settings.model_validate(raw, context={_LIVE_CONTEXT_KEY: env == "live"})
    except ValidationError as exc:
        raise ConfigError(f"invalid settings in {toml_path}: {_format_validation(exc)}") from None
