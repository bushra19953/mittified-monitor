"""Tests for task 37 — downranking recycled loops, fresh-shock mutation."""

from fixtures import NOW, ts
from recruitment.loops import apply_loop_downrank, record_loop, shock_mutates_loop
from recruitment.models import LoopRecord, Shock


def _loop(pair=("n1", "n2"), count=3):
    return LoopRecord(pair=frozenset(pair), loop_count=count)


def _shock(kind="fir", entities=("n1",), days_ago=1.0):
    return Shock(kind=kind, entity_ids=list(entities), detected_at=ts(days_ago))


def test_recycled_loop_without_shock_is_downranked():
    out = apply_loop_downrank([_loop()], [], NOW)
    assert out[0].status == "downranked"
    assert out[0].rank_multiplier == 0.5


def test_downrank_compounds_but_floors_at_tenth():
    loop = _loop()
    for _ in range(5):
        loop = apply_loop_downrank([loop], [], NOW)[0]
    assert loop.rank_multiplier == 0.1
    assert loop.status == "downranked"


def test_fresh_fir_shock_restores_loop():
    loop = LoopRecord(
        pair=frozenset(("n1", "n2")), loop_count=5, rank_multiplier=0.25,
        status="downranked",
    )
    out = apply_loop_downrank([loop], [_shock("fir")], NOW)
    assert out[0].rank_multiplier == 1.0
    assert out[0].status == "mutated"
    assert out[0].last_shock_at == ts(1.0)


def test_stale_shock_does_not_restore():
    loop = _loop()
    out = apply_loop_downrank([loop], [_shock("fir", days_ago=45)], NOW)
    assert out[0].status == "downranked"


def test_shock_touching_neither_entity_is_ignored():
    loop = _loop()
    out = apply_loop_downrank([loop], [_shock("fir", entities=("n9",))], NOW)
    assert out[0].status == "downranked"


def test_first_time_loop_without_shock_is_untouched():
    loop = _loop(count=1)
    out = apply_loop_downrank([loop], [], NOW)
    assert out[0].rank_multiplier == 1.0
    assert out[0].status == "active"


def test_non_mutating_shock_kind_is_ignored():
    loop = _loop()
    shock = Shock(kind="rumour", entity_ids=["n1"], detected_at=ts(1))
    assert shock_mutates_loop(shock, loop, NOW) is False
    out = apply_loop_downrank([loop], [shock], NOW)
    assert out[0].status == "downranked"


def test_all_shock_kinds_mutate():
    loop = _loop()
    for kind in ("fir", "leaked_receipt", "rising_challenger", "legal_notice", "new_receipt"):
        assert shock_mutates_loop(_shock(kind), loop, NOW) is True


def test_inputs_are_not_mutated():
    loop = _loop()
    original_multiplier = loop.rank_multiplier
    apply_loop_downrank([loop], [], NOW)
    assert loop.rank_multiplier == original_multiplier
    assert loop.status == "active"


def test_record_loop_bumps_count_and_stores_shock():
    loops: dict = {}
    rec = record_loop(loops, ("n1", "n2"), ts(0))
    assert rec.loop_count == 1
    rec = record_loop(loops, ("n2", "n1"), ts(0), shock=_shock("fir"))
    assert rec.loop_count == 2
    assert rec.last_shock_at == ts(1.0)
    assert len(loops) == 1  # pair order does not matter
