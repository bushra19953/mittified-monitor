"""Tests: narrative phase detection (task 72)."""

from mittified_monitor.core.models import Cluster

from s08_scoring.phases import apply_to_cluster, current_phase, detect_phases
from tests.helpers import clip, packet, rumor_post


def _claim(at="2026-12-01T10:00:00+00:00"):
    return rumor_post("p-claim", handle="creator_alpha", at=at, text="my side of the story")


def test_single_packet_is_claim():
    transitions = detect_phases([_claim()])
    assert [t.phase for t in transitions] == ["claim"]
    assert current_phase([_claim()]) == "claim"


def test_empty_is_claim():
    assert detect_phases([]) == []
    assert current_phase([]) == "claim"


def test_reply_moves_to_response():
    packets = [
        _claim(),
        rumor_post("p-reply", handle="creator_beta", at="2026-12-01T11:00:00+00:00", text="that is not true"),
    ]
    phases = [t.phase for t in detect_phases(packets)]
    assert phases == ["claim", "response"]


def test_primary_receipt_after_response_is_counter_receipt():
    packets = [
        _claim(),
        rumor_post("p-reply", handle="creator_beta", at="2026-12-01T11:00:00+00:00"),
        clip("p-proof", handle="creator_alpha", at="2026-12-01T12:00:00+00:00",
             url="https://example.invalid/proof"),
    ]
    assert [t.phase for t in detect_phases(packets)] == ["claim", "response", "counter-receipt"]


def test_receipt_before_any_response_is_not_counter_receipt():
    packets = [
        _claim(),
        clip("p-proof", handle="creator_beta", at="2026-12-01T11:00:00+00:00",
             url="https://example.invalid/proof"),
    ]
    # A primary receipt from another creator first counts as a response.
    assert [t.phase for t in detect_phases(packets)] == ["claim", "response"]


def test_news_packet_is_institutional():
    packets = [
        _claim(),
        packet("p-news", platform="news", kind="post", text="police file FIR",
               url="https://example.invalid/news", at="2026-12-01T12:00:00+00:00"),
    ]
    assert [t.phase for t in detect_phases(packets)] == ["claim", "institutional"]


def test_fir_keyword_is_institutional():
    packets = [
        _claim(),
        packet("p-fir", handle="creator_beta", kind="post", text="FIR registered at thana",
               at="2026-12-01T12:00:00+00:00"),
    ]
    assert current_phase(packets) == "institutional"


def test_phases_never_move_backwards():
    packets = [
        _claim(),
        packet("p-news", platform="news", kind="post", text="court hearing",
               url="https://example.invalid/news", at="2026-12-01T11:00:00+00:00"),
        rumor_post("p-late", handle="creator_alpha", at="2026-12-01T12:00:00+00:00"),
    ]
    assert [t.phase for t in detect_phases(packets)] == ["claim", "institutional"]
    assert current_phase(packets) == "institutional"


def test_transition_records_packet_and_reason():
    packets = [_claim(),
               rumor_post("p-reply", handle="creator_beta", at="2026-12-01T11:00:00+00:00")]
    transition = detect_phases(packets)[1]
    assert transition.packet_id == "p-reply"
    assert transition.at == "2026-12-01T11:00:00+00:00"
    assert transition.reason


def test_apply_to_cluster_stamps_phase():
    cluster = Cluster(cluster_id="c1")
    packets = [_claim(),
               rumor_post("p-reply", handle="creator_beta", at="2026-12-01T11:00:00+00:00")]
    apply_to_cluster(cluster, packets)
    assert cluster.phase == "response"
