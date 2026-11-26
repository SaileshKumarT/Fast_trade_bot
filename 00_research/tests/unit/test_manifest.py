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
