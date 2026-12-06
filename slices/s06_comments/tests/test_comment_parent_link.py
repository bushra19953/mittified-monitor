"""Tests for comment_parent_link (clustering fix 3).

All handles, URLs, and ids are FICTIONAL stand-ins. No network, no real
personal data, no real platform data.
"""

from mittified_monitor.core.models import AssetPacket, Cluster
from s06_comments.comment_parent_link import (
    attach_comments_to_parents,
    comment_parent_key,
    linkage_counts,
    merge_linked_comments_into_parent_clusters,
    parent_lookup_keys,
)


def _pkt(pid, *, kind="post", platform="youtube", url="", at="2026-12-01T10:00:00+00:00",
         metrics=None, text=""):
    return AssetPacket(
        packet_id=pid,
        source_url=url or f"https://example.test/watch/{pid}",
        captured_at=at,
        creator_handle="@alpha_creator",
        platform=platform,
        kind=kind,
        text=text,
        metrics=dict(metrics or {}),
    )


def _tiktok_clip():
    return _pkt(
        "tiktok-7709000000000000001",
        kind="clip",
        platform="tiktok",
        url="https://example.test/@alpha_creator/video/7709000000000000001",
        text="Alpha does a stunt",
    )


def _youtube_clip():
    return _pkt(
        "rss-0000000001",
        kind="clip",
        platform="youtube",
        url="https://example.test/watch?v=FAKEVID0001",
        text="Alpha responds to Beta",
    )


def _comment(pid, video_id, *, platform="youtube", at="2026-12-01T12:00:00+00:00"):
    return _pkt(
        pid,
        kind="comment",
        platform=platform,
        url=f"https://example.test/watch?v={video_id}&lc={pid}",
        at=at,
        metrics={"video_id": video_id},
        text="great clip",
    )


def test_tiktok_comment_links_via_packet_id_suffix():
    clip = _tiktok_clip()
    comment = _comment("tiktok-comment-1", "7709000000000000001", platform="tiktok")
    out = attach_comments_to_parents([clip, comment])
    assert out[1].metrics["parent_packet_id"] == clip.packet_id
    # Parent untouched, input not mutated.
    assert "parent_packet_id" not in clip.metrics
    assert "parent_packet_id" not in comment.metrics


def test_youtube_comment_links_via_source_url_video_id():
    clip = _youtube_clip()
    comment = _comment("youtube-comment-1", "FAKEVID0001")
    out = attach_comments_to_parents([clip, comment])
    assert out[1].metrics["parent_packet_id"] == clip.packet_id


def test_comment_with_unknown_parent_stays_standalone():
    comment = _comment("youtube-comment-1", "NOPEVID0009")
    out = attach_comments_to_parents([comment])
    assert "parent_packet_id" not in out[0].metrics
    assert linkage_counts(out)["unlinked_parent_missing"] == 1


def test_comment_with_no_parent_key_stays_standalone():
    comment = _pkt("reddit-comment-1", kind="comment", platform="reddit",
                   metrics={"score": 1}, text="a reply")
    assert comment_parent_key(comment) is None
    out = attach_comments_to_parents([comment])
    assert "parent_packet_id" not in out[0].metrics
    assert linkage_counts(out)["unlinked_no_key"] == 1


def test_reddit_comment_links_via_post_id():
    post = _pkt(
        "reddit-0000000001",
        kind="post",
        platform="reddit",
        url="https://example.test/r/alpha/comments/fakepost1/title/",
        text="Alpha asks a question",
    )
    comment = _pkt(
        "reddit-comment-1",
        kind="comment",
        platform="reddit",
        url="https://example.test/r/alpha/comments/fakepost1/title/c1/",
        metrics={"post_id": "fakepost1"},
        text="an answer",
    )
    out = attach_comments_to_parents([post, comment])
    assert out[1].metrics["parent_packet_id"] == post.packet_id


def test_comment_never_links_to_another_comment():
    parent_comment = _comment("youtube-comment-1", "FAKEVID0001")
    reply = _comment("youtube-comment-2", "FAKEVID0001")
    out = attach_comments_to_parents([parent_comment, reply])
    # No non-comment parent in the list: both stay standalone.
    assert all("parent_packet_id" not in p.metrics for p in out)


def test_earliest_parent_wins_on_key_collision():
    older = _pkt("rss-0000000001", kind="clip",
                 url="https://example.test/watch?v=FAKEVID0001",
                 at="2026-12-01T09:00:00+00:00")
    newer = _pkt("rss-0000000002", kind="clip",
                 url="https://example.test/watch?v=FAKEVID0001",
                 at="2026-12-01T11:00:00+00:00")
    comment = _comment("youtube-comment-1", "FAKEVID0001")
    out = attach_comments_to_parents([newer, older, comment])
    assert out[2].metrics["parent_packet_id"] == older.packet_id


def test_parent_lookup_keys_cover_packet_id_and_url():
    clip = _youtube_clip()
    keys = parent_lookup_keys(clip)
    assert "rss-0000000001" in keys
    assert "0000000001" in keys  # packet_id suffix after first '-'
    assert "FAKEVID0001" in keys  # watch?v= in source_url


def test_linkage_counts():
    packets = attach_comments_to_parents([
        _youtube_clip(),
        _comment("youtube-comment-1", "FAKEVID0001"),
        _comment("youtube-comment-2", "MISSINGVID1"),
        _pkt("reddit-comment-1", kind="comment", platform="reddit",
             metrics={"score": 1}),
    ])
    assert linkage_counts(packets) == {
        "comments": 3,
        "linked": 1,
        "unlinked": 2,
        "unlinked_no_key": 1,
        "unlinked_parent_missing": 1,
    }


def test_merge_folds_comment_cluster_into_parent_cluster():
    clip = _youtube_clip()
    c1 = _comment("youtube-comment-1", "FAKEVID0001")
    c2 = _comment("youtube-comment-2", "FAKEVID0001")
    orphan = _comment("youtube-comment-9", "MISSINGVID1")
    packets = attach_comments_to_parents([clip, c1, c2, orphan])
    clusters = [
        Cluster(cluster_id="cluster-001", packet_ids=[clip.packet_id],
                entities=["alpha"], first_seen_at="2026-12-01T10:00:00+00:00"),
        Cluster(cluster_id="cluster-002", packet_ids=[c1.packet_id],
                entities=[], first_seen_at="2026-12-01T12:00:00+00:00"),
        Cluster(cluster_id="cluster-003", packet_ids=[c2.packet_id],
                entities=[], first_seen_at="2026-12-01T12:00:00+00:00"),
        Cluster(cluster_id="cluster-004", packet_ids=[orphan.packet_id],
                entities=[], first_seen_at="2026-12-01T12:00:00+00:00"),
    ]
    merged = merge_linked_comments_into_parent_clusters(clusters, packets)
    assert len(merged) == 2
    main = merged[0]
    assert main.cluster_id == "cluster-001"
    assert main.packet_ids == [clip.packet_id, c1.packet_id, c2.packet_id]
    assert main.entities == ["alpha"]
    assert main.first_seen_at == "2026-12-01T10:00:00+00:00"
    # The orphan (parent missing) stays its own singleton cluster.
    assert merged[1].cluster_id == "cluster-004"
    assert merged[1].packet_ids == [orphan.packet_id]


def test_merge_is_noop_when_comment_already_with_parent():
    clip = _youtube_clip()
    c1 = _comment("youtube-comment-1", "FAKEVID0001")
    packets = attach_comments_to_parents([clip, c1])
    clusters = [
        Cluster(cluster_id="cluster-001",
                packet_ids=[clip.packet_id, c1.packet_id],
                entities=["alpha"], first_seen_at="2026-12-01T10:00:00+00:00"),
    ]
    merged = merge_linked_comments_into_parent_clusters(clusters, packets)
    assert merged == clusters


def test_merge_ignores_stale_parent_link():
    clip = _youtube_clip()
    c1 = _comment("youtube-comment-1", "FAKEVID0001")
    c1.metrics["parent_packet_id"] = "ghost-packet"
    clusters = [
        Cluster(cluster_id="cluster-001", packet_ids=[clip.packet_id]),
        Cluster(cluster_id="cluster-002", packet_ids=[c1.packet_id]),
    ]
    merged = merge_linked_comments_into_parent_clusters(clusters, [clip, c1])
    assert len(merged) == 2
