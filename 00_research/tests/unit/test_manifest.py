import pytest


@pytest.mark.unit
@pytest.mark.pre
def test_holdout_refuses_open_without_spec_hash(tmp_path, sealed):
    from deltabot.research.manifest import HoldoutLocked, open_holdout

    seal, log = sealed
    with pytest.raises(HoldoutLocked):
        open_holdout(seal, trials=log, open_flag=True, spec_hash=None)
    with pytest.raises(HoldoutLocked):
        open_holdout(seal, trials=log, open_flag=False, spec_hash="a" * 64)
    assert not [r for r in log.rows() if r["kind"] == "holdout_open"]


@pytest.mark.unit
def test_sha256_stable_across_runs_and_row_order(tmp_path):
    import pandas as pd

    from deltabot.research.download import read_series, write_series
    from deltabot.research.manifest import frame_sha256, manifest_for

    df = pd.DataFrame({"time": [3600 * i for i in range(10)], "open": [1.5] * 10, "high": [2.0] * 10,
                       "low": [1.0] * 10, "close": [1.25] * 10, "volume": [None] * 10})
    for c in ["open", "high", "low", "close", "volume"]:
        df[c + "_dec"] = [None if v is None or v != v else format(v, "f") for v in df[c]]
    a = frame_sha256(df)
    b = frame_sha256(df.sample(frac=1.0, random_state=3))
    assert a == b == frame_sha256(df.copy())
    write_series(df.sample(frac=1.0, random_state=5), tmp_path / "x.parquet")
    assert frame_sha256(read_series(tmp_path / "x.parquet")) == a
    m = manifest_for(df, series="BTCUSD", source="prod", res="1h")
    assert m.rows == 10 and m.start == 0 and m.end == 9 * 3600 and m.sha256 == a
    df2 = df.copy()
    df2.loc[3, "close_dec"] = "1.26"
    assert frame_sha256(df2) != a


@pytest.mark.unit
def test_holdout_open_writes_trials_entry(sealed):
    from deltabot.research.manifest import open_holdout

    seal, log = sealed
    frames = open_holdout(seal, trials=log, open_flag=True, spec_hash="a" * 64)
    rows = [r for r in log.rows() if r["kind"] == "holdout_open"]
    assert len(rows) == 1 and rows[0]["spec_hash"] == "a" * 64
    (df,) = frames.values()
    assert len(df) == 12 and df["time"].min() >= seal.cutoff_s
    log.verify()


@pytest.mark.unit
def test_holdout_second_open_with_different_spec_hash_raises_HoldoutSpent(sealed):
    from deltabot.research.manifest import HoldoutSpent, open_holdout

    seal, log = sealed
    open_holdout(seal, trials=log, open_flag=True, spec_hash="a" * 64)
    with pytest.raises(HoldoutSpent):
        open_holdout(seal, trials=log, open_flag=True, spec_hash="b" * 64)


@pytest.mark.unit
def test_holdout_files_hash_unchanged_since_R1(sealed):
    """Synthetic check of the mechanism, plus the real R1 seal when it exists (data/ is local-only)."""
    from deltabot.research.config import load_research_config
    from deltabot.research.manifest import HoldoutSeal, HoldoutTampered, verify_seal

    seal, _ = sealed
    verify_seal(seal)
    # in-sample files hold no holdout rows
    from pathlib import Path

    from deltabot.research.download import read_series

    ins = read_series(Path(seal.data_dir) / "prod" / "BTCUSD_1h.parquet")
    assert ins["time"].max() < seal.cutoff_s
    victim = Path(seal.data_dir) / next(iter(seal.files))
    victim.write_bytes(victim.read_bytes() + b"x")
    with pytest.raises(HoldoutTampered):
        verify_seal(seal)

    cfg = load_research_config()
    real = cfg.manifests_dir / "holdout_seal.json"
    if real.exists() and (cfg.data_dir / "prod" / "holdout").exists():
        verify_seal(HoldoutSeal.load(real, cfg.data_dir))
