"""Task 19 tests — dead-handle pruning after 3 zero-activity cycles."""

from handle_pruning import HandlePruner
from schedule import HandleState


def _state(handle, zero_cycles, mentions=0):
    return HandleState(handle=handle, surface="youtube",
                       consecutive_zero_cycles=zero_cycles,
                       mentions_in_window=mentions,
                       last_poll_at="2026-12-01T08:00:00+00:00")


def test_prunes_after_three_zero_cycles(tmp_path):
    pruner = HandlePruner(base=str(tmp_path))
    assert pruner.evaluate(_state("creator_alpha", 3)) == "prune"
    assert pruner.evaluate(_state("creator_alpha", 5)) == "prune"


def test_keeps_when_mentions_exist(tmp_path):
    pruner = HandlePruner(base=str(tmp_path))
    # Zero activity but people still mention the handle: not dead.
    assert pruner.evaluate(_state("creator_alpha", 3, mentions=2)) == "keep"


def test_keeps_below_threshold(tmp_path):
    pruner = HandlePruner(base=str(tmp_path))
    assert pruner.evaluate(_state("creator_alpha", 2)) == "keep"


def test_prune_splits_and_logs_to_cold_storage(tmp_path):
    pruner = HandlePruner(base=str(tmp_path))
    states = [_state("creator_alpha", 3), _state("creator_beta", 1),
              _state("creator_gamma", 4, mentions=0)]
    kept, pruned = pruner.prune(states, now="2026-12-01T09:00:00+00:00")
    assert [s.handle for s in kept] == ["creator_beta"]
    assert [s.handle for s in pruned] == ["creator_alpha", "creator_gamma"]
    cold = pruner.cold_handles()
    assert len(cold) == 2
    assert cold[0]["handle"] == "creator_alpha"
    assert "3 consecutive zero-activity cycles" in cold[0]["reason"]
    assert cold[0]["pruned_at"] == "2026-12-01T09:00:00+00:00"
