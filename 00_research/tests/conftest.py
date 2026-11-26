import os

from hypothesis import HealthCheck, settings

settings.register_profile("dev", max_examples=100, suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("ci", max_examples=1000, suppress_health_check=[HealthCheck.too_slow])
settings.register_profile("gate", max_examples=10000, derandomize=True, suppress_health_check=[HealthCheck.too_slow])
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


import pytest  # noqa: E402


class _FakeGit:
    def head_sha(self):
        return "f" * 40

    def is_clean(self):
        return True

    def commit_paths(self, paths, message):
        pass


@pytest.fixture
def fake_git():
    return _FakeGit()


@pytest.fixture
def sealed(tmp_path, fake_git):
    """A tiny sealed dataset: 48 hourly bars, the last 12 go to the holdout."""
    import pandas as pd

    from deltabot.research.manifest import seal_holdout
    from deltabot.research.trials import TrialLog

    t0 = 1_700_000_000 - 1_700_000_000 % 3600
    df = pd.DataFrame({
        "time": [t0 + 3600 * i for i in range(48)],
        "open": [100.0 + i for i in range(48)], "high": [101.0 + i for i in range(48)],
        "low": [99.0 + i for i in range(48)], "close": [100.5 + i for i in range(48)],
        "volume": [10.0] * 48,
    })
    for c in ["open", "high", "low", "close", "volume"]:
        df[c + "_dec"] = df[c].map(lambda x: format(x, "f"))
    data_dir = tmp_path / "data"
    (data_dir / "prod").mkdir(parents=True)
    from deltabot.research.download import write_series

    write_series(df, data_dir / "prod" / "BTCUSD_1h.parquet")
    seal = seal_holdout(data_dir, cutoff_s=t0 + 36 * 3600, seal_path=tmp_path / "holdout_seal.json")
    log = TrialLog(tmp_path / "trials.jsonl", git=fake_git)
    return seal, log
