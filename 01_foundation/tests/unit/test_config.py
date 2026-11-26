"""Settings, URL guard and secrets (§2, §3, §16, G5, U-Q4).

Every test builds its own TOML and .env under tmp_path with fake keys. The real .env is never opened.
Expected limit values are copied by hand from the 01_foundation/CLAUDE.md "Config files" table.
"""

from __future__ import annotations

import json
import tomllib
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from deltabot.foundation.config import (
    ConfigError,
    DmsConfig,
    ExecutionConfig,
    Paths,
    RiskLimits,
    SafetyConfig,
    Settings,
    load_settings,
)

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]
DEMO_TOML = ROOT / "config" / "demo.toml"

FAKE_KEY = "fakeKeyAbc123XYZ"
FAKE_SECRET = "fakeSecretQ7w9E3r5T1y8U2i4O6p0"

REST = "https://cdn-ind.testnet.deltaex.org"
WS_PUB = "wss://socket-ind-pub.testnet.deltaex.org"
WS_PRIV = "wss://socket-ind.testnet.deltaex.org"
PROD_HOSTS = (
    "api.india.delta.exchange",
    "public-socket.india.delta.exchange",
    "socket.india.delta.exchange",
    "api.delta.exchange",
)


def _demo_text() -> str:
    return DEMO_TOML.read_text(encoding="utf-8")


def _project(
    tmp_path: Path, toml_text: str, name: str = "demo.toml", env: str | None = None
) -> tuple[Path, Path]:
    cfg = tmp_path / "config"
    cfg.mkdir(exist_ok=True)
    toml_path = cfg / name
    toml_path.write_text(toml_text, encoding="utf-8")
    env_path = tmp_path / "fake.env"
    env_path.write_text(
        env if env is not None else f"DELTA_API_KEY={FAKE_KEY}\nDELTA_API_SECRET={FAKE_SECRET}\n",
        encoding="utf-8",
    )
    return toml_path, env_path


def _with_urls(text: str, rest: str = REST, pub: str = WS_PUB, priv: str = WS_PRIV, env: str = "demo") -> str:
    out = []
    repl = {"env": env, "rest_url": rest, "ws_public_url": pub, "ws_private_url": priv}
    for line in text.splitlines():
        key = line.split(" =", 1)[0]
        out.append(f'{key} = "{repl[key]}"' if key in repl and " =" in line else line)
    return "\n".join(out) + "\n"


def _load(tmp_path: Path, text: str, **kw: Any) -> Settings:
    toml_path, env_path = _project(tmp_path, text, name=kw.pop("name", "demo.toml"))
    return load_settings(toml_path, env_path, **kw)


# ---------------------------------------------------------------- happy path


def test_demo_toml_loads_with_fake_env(tmp_path: Path) -> None:
    s = _load(tmp_path, _demo_text())
    assert s.env == "demo"
    assert (s.rest_url, s.ws_public_url, s.ws_private_url) == (REST, WS_PUB, WS_PRIV)
    assert s.api_key.get_secret_value() == FAKE_KEY
    assert s.api_secret.get_secret_value() == FAKE_SECRET
    assert s.bot_tag.isalnum() and len(s.bot_tag) == 3
    assert s.symbols == ("BTCUSD", "ETHUSD")
    assert s.exerciser_symbol == "SOLUSD"
    assert s.user_agent == "deltabot/0.1"
    # relative paths resolve against the project root (parent of config/)
    assert s.strategy_params_path == tmp_path / "config" / "strategies" / "s1.toml"
    assert s.error_codes_path == tmp_path / "config" / "error_codes.toml"
    assert s.paths.var_dir == tmp_path / "var"
    assert s.paths.log_dir.is_relative_to(tmp_path)


def test_repo_config_files_exist() -> None:
    assert DEMO_TOML.is_file()
    assert (ROOT / "config" / "strategies" / "s1.toml").is_file()
    codes = tomllib.loads((ROOT / "config" / "error_codes.toml").read_text(encoding="utf-8"))
    assert codes.get("codes", {}) == {}  # starts empty (A11)


# ---------------------------------------------------------------- URL guard

BAD_DEMO = {
    "lookalike": (
        "https://cdn-ind.testnet.deltaex.org.evil.com",
        "wss://socket-ind.testnet.deltaex.org.evil.com",
    ),
    "http": ("http://cdn-ind.testnet.deltaex.org", "ws://socket-ind.testnet.deltaex.org"),
    "production": ("https://api.india.delta.exchange", "wss://socket.india.delta.exchange"),
    "ip_literal": ("https://13.230.0.1", "wss://13.230.0.1"),
    "loopback": ("https://127.0.0.1:8443", "wss://localhost"),
}


@pytest.mark.parametrize("which", ["rest_url", "ws_public_url", "ws_private_url"])
@pytest.mark.parametrize("kind", sorted(BAD_DEMO))
def test_demo_rejects_non_testnet_url(tmp_path: Path, which: str, kind: str) -> None:
    rest_bad, ws_bad = BAD_DEMO[kind]
    urls = {"rest": REST, "pub": WS_PUB, "priv": WS_PRIV}
    key = {"rest_url": "rest", "ws_public_url": "pub", "ws_private_url": "priv"}[which]
    urls[key] = rest_bad if key == "rest" else ws_bad
    with pytest.raises(ConfigError, match=which):
        _load(tmp_path, _with_urls(_demo_text(), **urls))


@pytest.mark.parametrize(
    "rest",
    [
        "https://user@cdn-ind.testnet.deltaex.org",  # userinfo
        "https://cdn-ind.testnet.deltaex.org@evil.com",
        "https://cdn-ind.testnet.deltaex.org.",  # trailing dot
        "https://testnet.deltaex.org",  # bare parent domain
        "https://evil-testnet.deltaex.org",
        "https://cdn-ind.testnet.deltaex.org:8443",  # non-default port
        "https://cdn-ind.testnet.deltaex.org/v2?x=1",  # query
        "https://cdn-ind.testnet.deltaex.org#frag",
        "https://[::1]",
        "wss://cdn-ind.testnet.deltaex.org",  # wrong scheme for REST
        "HTTPS://CDN-IND.TESTNET.DELTAEX.ORG.evil.com",
        "https://cdn ind.testnet.deltaex.org",
        "cdn-ind.testnet.deltaex.org",
        "",
    ],
)
def test_demo_rejects_tricky_urls(tmp_path: Path, rest: str) -> None:
    with pytest.raises(ConfigError, match="rest_url"):
        _load(tmp_path, _with_urls(_demo_text(), rest=rest))


def test_demo_rejects_ws_scheme_on_https(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="ws_public_url"):
        _load(tmp_path, _with_urls(_demo_text(), pub="https://socket-ind-pub.testnet.deltaex.org"))


def test_demo_accepts_trailing_slash_and_default_port(tmp_path: Path) -> None:
    s = _load(tmp_path, _with_urls(_demo_text(), rest=REST + "/", priv=WS_PRIV + ":443"))
    assert s.rest_url == REST + "/"


def test_demo_rejects_loopback(tmp_path: Path) -> None:
    for rest in ("http://127.0.0.1:8080", "https://127.0.0.1", "https://localhost", "https://[::1]:443"):
        with pytest.raises(ConfigError):
            _load(tmp_path, _with_urls(_demo_text(), rest=rest))


def test_sim_env_accepts_only_loopback(tmp_path: Path) -> None:
    ok = _with_urls(
        _demo_text(),
        rest="http://127.0.0.1:18080",
        pub="ws://127.0.0.1:18081",
        priv="ws://127.0.0.1:18082",
        env="sim",
    )
    s = _load(tmp_path, ok)
    assert s.env == "sim"
    bad_rests = [
        REST,
        "https://127.0.0.1:18080",  # sim is plain http on loopback
        "http://localhost:18080",
        "http://127.0.0.2:18080",
        "http://[::1]:18080",
        "http://127.0.0.1",  # port required
        "http://10.0.0.5:18080",
        "http://127.0.0.1:18080/x?y=1",
    ]
    for rest in bad_rests:
        with pytest.raises(ConfigError, match="rest_url"):
            _load(
                tmp_path,
                _with_urls(ok, rest=rest, pub="ws://127.0.0.1:3", priv="ws://127.0.0.1:4", env="sim"),
            )
    with pytest.raises(ConfigError, match="ws_private_url"):
        _load(
            tmp_path,
            _with_urls(
                ok, rest="http://127.0.0.1:1", pub="ws://127.0.0.1:3", priv="wss://127.0.0.1:2", env="sim"
            ),
        )


def test_live_requires_flag_and_live_toml(tmp_path: Path) -> None:
    live = _with_urls(
        _demo_text(),
        rest="https://api.india.delta.exchange",
        pub="wss://public-socket.india.delta.exchange",
        priv="wss://socket.india.delta.exchange",
        env="live",
    )
    with pytest.raises(ConfigError, match="live"):
        _load(tmp_path, live, name="live.toml")  # no flag
    with pytest.raises(ConfigError, match=r"live\.toml"):
        _load(tmp_path, live, name="demo.toml", live_flag=True)  # flag but wrong file
    s = _load(tmp_path, live, name="live.toml", live_flag=True)
    assert s.env == "live"
    with pytest.raises(ConfigError, match="rest_url"):  # live still refuses http and IP literals
        _load(
            tmp_path,
            _with_urls(live, rest="http://api.india.delta.exchange", env="live"),
            name="live.toml",
            live_flag=True,
        )
    with pytest.raises(ConfigError, match="live_flag"):  # the flag is only for env=live
        _load(tmp_path, _demo_text(), live_flag=True)


def test_unknown_env_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="env"):
        _load(tmp_path, _with_urls(_demo_text(), env="prod"))


# ---------------------------------------------------------------- models and secrets


def test_settings_frozen(tmp_path: Path) -> None:
    s = _load(tmp_path, _demo_text())
    with pytest.raises(ValidationError):
        s.env = "sim"
    with pytest.raises(ValidationError):
        s.risk.leverage = 50
    for model in (RiskLimits, SafetyConfig, DmsConfig, ExecutionConfig, Paths, Settings):
        assert model.model_config.get("frozen") is True
        assert model.model_config.get("extra") == "forbid"


def test_settings_constructed_directly_still_guarded(tmp_path: Path) -> None:
    s = _load(tmp_path, _demo_text())
    data = s.model_dump()
    data["rest_url"] = "https://api.india.delta.exchange"
    with pytest.raises(ConfigError, match="rest_url"):
        Settings(**data)


def test_secret_not_in_repr_str_dump_json(tmp_path: Path) -> None:
    s = _load(tmp_path, _demo_text())
    renderings = [
        repr(s),
        str(s),
        str(s.model_dump()),
        s.model_dump_json(),
        json.dumps(s.model_dump(mode="json")),
        repr(s.api_key),
        str(s.api_secret),
        f"{s.api_secret}",
    ]
    for text in renderings:
        assert FAKE_SECRET not in text
        assert FAKE_KEY not in text


def test_secrets_never_in_toml(tmp_path: Path) -> None:
    text = f'api_secret = "{FAKE_SECRET}"\n' + _demo_text()  # top level, before any [table]
    with pytest.raises(ConfigError) as ei:
        _load(tmp_path, text)
    assert FAKE_SECRET not in str(ei.value)
    assert "api_secret" in str(ei.value)


@pytest.mark.parametrize(
    "env_text",
    [
        f"DELTA_API_SECRET={FAKE_SECRET}\n",
        f"DELTA_API_KEY={FAKE_KEY}\n",
        f"DELTA_API_KEY=\nDELTA_API_SECRET={FAKE_SECRET}\n",
        f"DELTA_API_KEY={FAKE_KEY}\nDELTA_API_SECRET=  \n",
        f"DELTA_API_KEY=a b\nDELTA_API_SECRET={FAKE_SECRET}\n",
        "",
    ],
)
def test_missing_env_key_is_fatal_config(tmp_path: Path, env_text: str) -> None:
    toml_path, env_path = _project(tmp_path, _demo_text(), env=env_text)
    with pytest.raises(ConfigError, match=r"DELTA_API_(KEY|SECRET)") as ei:
        load_settings(toml_path, env_path)
    assert FAKE_SECRET not in str(ei.value)


def test_missing_env_file_is_fatal_config(tmp_path: Path) -> None:
    toml_path, _ = _project(tmp_path, _demo_text())
    with pytest.raises(ConfigError, match="env file"):
        load_settings(toml_path, tmp_path / "nope.env")


def test_env_file_none_reads_process_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    toml_path, _ = _project(tmp_path, _demo_text())
    monkeypatch.setenv("DELTA_API_KEY", FAKE_KEY)
    monkeypatch.setenv("DELTA_API_SECRET", FAKE_SECRET)
    assert load_settings(toml_path, None).api_key.get_secret_value() == FAKE_KEY
    monkeypatch.delenv("DELTA_API_SECRET")
    with pytest.raises(ConfigError, match="DELTA_API_SECRET"):
        load_settings(toml_path, None)


def test_env_file_cannot_override_urls(tmp_path: Path) -> None:
    env = f"DELTA_API_KEY={FAKE_KEY}\nDELTA_API_SECRET={FAKE_SECRET}\nDELTA_REST_URL=https://api.india.delta.exchange\n"
    toml_path, env_path = _project(tmp_path, _demo_text(), env=env)
    assert load_settings(toml_path, env_path).rest_url == REST


def test_bad_toml_and_missing_file_are_config_errors(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_settings(tmp_path / "missing.toml", None)
    toml_path, env_path = _project(tmp_path, "env = \n")
    with pytest.raises(ConfigError, match="TOML"):
        load_settings(toml_path, env_path)


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ('bot_tag = "dbt"', 'bot_tag = "db"', "bot_tag"),
        ('bot_tag = "dbt"', 'bot_tag = "d-t"', "bot_tag"),
        ('exerciser_symbol = "SOLUSD"', 'exerciser_symbol = "BTCUSD"', "exerciser_symbol"),
        ("leverage = 5\n", "leverage = 5.0\n", "leverage"),
        ("risk_per_trade = 0.0075", 'risk_per_trade = "abc"', "risk_per_trade"),
        ("max_contracts_per_position = 1", "max_contracts_per_position = 21", "max_contracts_per_position"),
        ("skew_warn_s = 1", "skew_warn_s = 3", "skew_warn_s"),
        ("daily_stop = -0.025", "daily_stop = -0.05", "daily_stop"),
        ('policy = "off"', 'policy = "sometimes"', "policy"),
        ('entry_tactic = "ioc_at_cap"', 'entry_tactic = "yolo"', "entry_tactic"),
        ("auto_topup = false", "auto_topup = true", "auto_topup"),
    ],
)
def test_invalid_values_are_config_errors(tmp_path: Path, old: str, new: str, field: str) -> None:
    text = _demo_text()
    assert old in text, old
    with pytest.raises(ConfigError, match=field):
        _load(tmp_path, text.replace(old, new, 1))


def _walk_numbers(model: BaseModel, prefix: str = "") -> dict[str, object]:
    out: dict[str, object] = {}
    for name in type(model).model_fields:
        value = getattr(model, name)
        if isinstance(value, BaseModel):
            out.update(_walk_numbers(value, f"{prefix}{name}."))
        elif isinstance(value, tuple):
            for i, v in enumerate(value):
                out[f"{prefix}{name}[{i}]"] = v
        else:
            out[f"{prefix}{name}"] = value
    return out


# Hand-copied from 01_foundation/CLAUDE.md "Config files" (J§3, §4 10_risk / 11_safety). Oracle, not code.
EXPECTED_LIMITS: dict[str, object] = {
    "risk.risk_per_trade": Decimal("0.0075"),
    "risk.cost_hurdle_r": Decimal("0.15"),
    "risk.entry_band": Decimal("0.02"),
    "risk.hard_limit_band": Decimal("0.05"),
    "risk.stop_band": Decimal("0.15"),
    "risk.leverage": 5,
    "risk.margin_mode": "isolated",
    "risk.auto_topup": False,
    "risk.liquidation_buffer": Decimal("3"),
    "risk.max_gross_exposure": Decimal("3"),
    "risk.max_symbol_exposure": Decimal("2"),
    "risk.max_correlated_risk_r": Decimal("1.5"),
    "risk.daily_stop": Decimal("-0.025"),
    "risk.flatten_at": Decimal("-0.04"),
    "risk.drawdown_lock": Decimal("-0.12"),
    "risk.loss_streak_len": 6,
    "risk.loss_streak_multiplier": Decimal("0.5"),
    "risk.max_contracts_per_position": 1,
    "risk.max_contracts_hard_ceiling": 20,
    "risk.reference_equity_usd": Decimal("10000"),
    "safety.runaway_max_placements_per_min": 10,
    "safety.runaway_max_identical_rejects": 3,
    "safety.mark_max_age_s": Decimal("6"),
    "safety.ob_l1_max_age_s": Decimal("10"),
    "safety.ws_heartbeat_max_age_s": Decimal("15"),
    "safety.reconcile_max_age_s": Decimal("120"),
    "safety.skew_warn_s": Decimal("1"),
    "safety.skew_block_s": Decimal("2"),
    "safety.loop_lag_max_s": Decimal("2"),
    "safety.index_divergence": Decimal("0.01"),
    "safety.maintenance_lead_min": 30,
    "safety.post_auction_clean_bars": 2,
    "safety.funding_guard_min": 10,
    "safety.reconcile_interval_s": Decimal("45"),
    "safety.heartbeat_row_interval_s": Decimal("5"),
    "safety.naked_replace_after_s": Decimal("5"),
    "safety.naked_flatten_after_s": Decimal("15"),
    "safety.naked_flatten_attempts": 3,
    "safety.naked_flatten_interval_s": Decimal("2"),
    "safety.naked_flatten_band": Decimal("0.01"),
    "safety.unknown_code_cooloff_bars": 4,
    "safety.unknown_code_window_h": 24,
    "safety.unknown_code_max_in_window": 3,
    "safety.unknown_cancel_resolve_s": Decimal("60"),
    "safety.read_retry_backoff_s[0]": Decimal("0.5"),
    "safety.read_retry_backoff_s[1]": Decimal("1"),
    "safety.read_retry_backoff_s[2]": Decimal("2"),
    "safety.read_retry_backoff_s[3]": Decimal("4"),
    "safety.watchdog_poll_s": Decimal("10"),
    "safety.watchdog_bot_stale_s": Decimal("60"),
    "safety.watchdog_self_stale_s": Decimal("120"),
    "dms.policy": "off",
    "dms.armed_ack_interval_s": Decimal("10"),
    "dms.armed_ttl_s": Decimal("30"),
    "dms.armed_long_ack_interval_s": Decimal("30"),
    "dms.armed_long_ttl_s": Decimal("180"),
    "dms.liveness_max_age_s": Decimal("5"),
    "execution.entry_tactic": "ioc_at_cap",
    "execution.exit_first_band": Decimal("0.005"),
    "execution.exit_retry_band": Decimal("0.01"),
    "execution.exit_retry_attempts": 2,
    "execution.ioc_fallback_cancel_after_s": Decimal("3"),
    "execution.exerciser_attended_only": True,
}


def test_demo_toml_contains_every_limit_in_J3_J4(tmp_path: Path) -> None:
    s = _load(tmp_path, _demo_text())
    flat = _walk_numbers(s)
    for key, expected in EXPECTED_LIMITS.items():
        assert key in flat, f"missing limit {key}"
        got = flat[key]
        assert type(got) is type(expected), f"{key}: {type(got).__name__} != {type(expected).__name__}"
        assert got == expected, f"{key}: {got!r} != {expected!r}"
    # no float anywhere in runtime settings (Red flag: a float in any config money field)
    floats = {k: v for k, v in flat.items() if isinstance(v, float)}
    assert floats == {}
    # and every limit in the file is listed above, so nothing untested hides in demo.toml
    limit_keys = {k for k in flat if k.split(".")[0] in {"risk", "safety", "dms", "execution"}}
    exerciser_hours = {"execution.exerciser_hours_utc[0]", "execution.exerciser_hours_utc[1]"}
    assert limit_keys - exerciser_hours == set(EXPECTED_LIMITS)


def test_runtime_settings_never_contain_production_host(tmp_path: Path) -> None:
    text = _demo_text()
    for host in PROD_HOSTS:
        assert host not in text
    s = _load(tmp_path, text)
    dumped = s.model_dump_json()
    for host in PROD_HOSTS:
        assert host not in dumped
    assert "history_base_url" not in dumped  # config/research.toml is never part of runtime Settings (U-Q4)
    with pytest.raises(ConfigError, match="history_base_url"):
        _load(tmp_path, 'history_base_url = "https://api.india.delta.exchange"\n' + text)


def _settings_kwargs(tmp_path: Path) -> dict[str, Any]:
    return dict(_load(tmp_path, _demo_text()).model_dump())


@pytest.mark.parametrize(
    ("group", "field", "value", "msg"),
    [
        ("risk", "risk_per_trade", Decimal("0.06"), "risk_per_trade"),
        ("risk", "entry_band", Decimal("0.2"), "entry_band"),
        ("risk", "leverage", 11, "leverage"),
        ("risk", "loss_streak_multiplier", Decimal("1.5"), "loss_streak_multiplier"),
        ("risk", "max_contracts_per_position", 0, "max_contracts_per_position"),
        ("safety", "naked_replace_after_s", Decimal("20"), "naked_replace_after_s"),
        ("safety", "reconcile_interval_s", Decimal("200"), "reconcile_interval_s"),
        ("safety", "watchdog_poll_s", Decimal("90"), "watchdog_poll_s"),
        ("dms", "armed_ack_interval_s", Decimal("31"), "ack interval"),
        ("execution", "exerciser_hours_utc", (16, 4), "exerciser_hours_utc"),
        ("risk", "reference_equity_usd", True, "float or bool"),
    ],
)
def test_sub_model_invariants(tmp_path: Path, group: str, field: str, value: object, msg: str) -> None:
    kw = _settings_kwargs(tmp_path)
    kw[group] = {**kw[group], field: value}
    with pytest.raises(ValidationError, match=msg):
        Settings(**kw)


def test_settings_direct_live_and_symbol_rules(tmp_path: Path) -> None:
    kw = _settings_kwargs(tmp_path)
    with pytest.raises(ConfigError, match="live"):
        Settings(**{**kw, "env": "live"})
    with pytest.raises(ConfigError, match="exerciser_symbol"):
        Settings(**{**kw, "symbols": ()})


def test_malformed_url_port(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="malformed"):
        _load(tmp_path, _with_urls(_demo_text(), rest="https://cdn-ind.testnet.deltaex.org:http"))


def test_absolute_paths_kept(tmp_path: Path) -> None:
    abs_codes = (tmp_path / "elsewhere" / "codes.toml").as_posix()
    text = _demo_text().replace(
        'error_codes_path = "config/error_codes.toml"', f'error_codes_path = "{abs_codes}"'
    )
    assert _load(tmp_path, text).error_codes_path == Path(abs_codes)


def test_missing_sections_and_non_string_paths(tmp_path: Path) -> None:
    text = _demo_text()
    no_paths = text[: text.index("[paths]")].replace('strategy_params_path = "config/strategies/s1.toml"', "")
    with pytest.raises(ConfigError) as ei:
        _load(tmp_path, no_paths)
    assert "paths" in str(ei.value)
    assert "strategy_params_path" in str(ei.value)
    with pytest.raises(ConfigError, match="error_codes_path"):
        _load(tmp_path, text.replace('error_codes_path = "config/error_codes.toml"', "error_codes_path = 5"))
