"""Tests: Gemini Web delta exporter + 1D Launch Card export (BLOCKER 5).

All fixtures are fictional (handles creator_alpha / creator_beta,
Khabri 2.0 as the competitor handle from the SOP). The store under test
is built fresh in tmp_path on every test — never the live store, never
the network.
"""

import hashlib
import json
from pathlib import Path

import pytest

from s08_scoring.gemini_batch import batch_to_markdown, build_batches
from s08_scoring.gemini_export import (
    KHABRI_2_HANDLE,
    MAX_COMMENTS_PER_STORY,
    build_launch_card_record,
    card_to_markdown,
    comment_id_of_packet,
    export_admitted_delta,
    gap_angle_for_story,
    khabri_comments_for_story,
    main,
    unanswered_gaps,
    video_id_of_url,
)
from tests.helpers import clip, packet

KHABRI_CLIP_URL = "https://www.youtube.com/watch?v=VIDKHABRI1"
OTHER_CLIP_URL = "https://www.youtube.com/watch?v=VIDOTHER1"


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
        encoding="utf-8",
    )


def _lead(lead_id, title="Fictional story", score=8.0, status="new",
          blocked="", entities=None):
    return {
        "lead_id": lead_id,
        "title": title,
        "entities": entities or [],
        "platforms": ["youtube"],
        "earliest_receipt_at": "2026-12-01T10:00:00+00:00",
        "earliest_receipt_url": KHABRI_CLIP_URL,
        "score": score,
        "signal_to_noise": 2.0,
        "temperature": "",
        "status": status,
        "blocked_reason": blocked,
        "missing_evidence": [],
        "created_at": "2026-12-01T10:00:00+00:00",
    }


def _comment(pid, video_id, text, likes=0, handle="@commenter",
              is_reply=False, parent=None):
    metrics = {
        "video_id": video_id,
        "is_reply": is_reply,
        "like_count": likes,
        "published": "2026-12-01T11:00:00+00:00",
        "author_id": "UCfictional",
    }
    if parent:
        metrics["parent_comment_id"] = parent
    return packet(pid, handle=handle, platform="youtube", kind="comment",
                  text=text, at="2026-12-01T11:00:00+00:00",
                  metrics=metrics)


def _khabri_clip(pid="c-khabri-1", url=KHABRI_CLIP_URL):
    return clip(pid, handle="KHABRI 2.0", url=url,
                at="2026-12-01T10:00:00+00:00",
                text="Khabri 2.0 covers the fictional story")


def _store(tmp_path, leads, packets, clusters):
    _write_jsonl(tmp_path / "leads.jsonl",
                 [l if isinstance(l, dict) else l.__dict__ for l in leads])
    _write_jsonl(tmp_path / "packets.jsonl",
                 [p if isinstance(p, dict) else p.__dict__ for p in packets])
    _write_jsonl(tmp_path / "clusters.jsonl", clusters)
    return tmp_path


def _story_store(tmp_path):
    """One admitted story: Khabri clip + 3 Khabri comments + 1 other-creator comment."""
    khabri = _khabri_clip()
    other_clip = clip("c-other-1", handle="creator_beta", url=OTHER_CLIP_URL,
                      at="2026-12-01T10:00:00+00:00",
                      text="creator_beta covers something else")
    gap = _comment("youtube-comment-VIDKHABRI1-CIDGAP01", "VIDKHABRI1",
                   "proof dikhao, full clip kahan hai?", likes=25)
    answered_gap = _comment("youtube-comment-VIDKHABRI1-CIDGAP02", "VIDKHABRI1",
                            "clip ka link do please", likes=10)
    reply = _comment("youtube-comment-VIDKHABRI1-CIDGAP02.REPLY1", "VIDKHABRI1",
                     "yeh raha link", likes=3, is_reply=True,
                     parent="CIDGAP02")
    plain = _comment("youtube-comment-VIDKHABRI1-CIDPLAIN", "VIDKHABRI1",
                     "great video bhai", likes=40)
    other_comment = _comment("youtube-comment-VIDOTHER1-CIDOTHER", "VIDOTHER1",
                             "proof dikhao!", likes=99)
    packets = [khabri, other_clip, gap, answered_gap, reply, plain, other_comment]
    clusters = [{"cluster_id": "cluster-1", "lead_id": "lead-1",
                 "packet_ids": [p.packet_id for p in packets]}]
    return _store(tmp_path, [_lead("lead-1")], packets, clusters), packets


# --- small pure helpers -----------------------------------------------------

def test_video_id_of_url():
    assert video_id_of_url("https://www.youtube.com/watch?v=abc123XYZ_0") == "abc123XYZ_0"
    assert video_id_of_url("https://youtu.be/abc123XYZ_0?t=5") == "abc123XYZ_0"
    assert video_id_of_url("https://www.youtube.com/shorts/abc123XYZ_0") == "abc123XYZ_0"
    assert video_id_of_url("https://example.invalid/no-video") is None
    assert video_id_of_url("") is None


def test_comment_id_of_packet():
    assert comment_id_of_packet(
        "youtube-comment-VIDKHABRI1-CIDGAP01") == "CIDGAP01"
    assert comment_id_of_packet(
        "youtube-comment-VIDKHABRI1-CIDGAP02.REPLY1") == "CIDGAP02"
    assert comment_id_of_packet("tiktok-comment-123") is None
    assert comment_id_of_packet("") is None


# --- Khabri 2.0 comments ----------------------------------------------------

def test_khabri_comments_ranked_by_likes_top_fifty(tmp_path):
    base, _ = _story_store(tmp_path)
    from mittified_monitor.core.models import from_dict, AssetPacket
    from mittified_monitor.core.store import JsonlStore
    packets = [from_dict(AssetPacket, r)
               for r in JsonlStore("packets", base=str(base)).read_all()]
    handles = {"VIDKHABRI1": KHABRI_2_HANDLE, "VIDOTHER1": "creator_beta"}
    comments = khabri_comments_for_story(packets, handles)
    # The 99-like comment on creator_beta's video is NOT substituted in.
    assert [c["likes"] for c in comments] == [40, 25, 10, 3]
    assert all(c["video_id"] == "VIDKHABRI1" for c in comments)
    assert comments[0]["packet_id"] == "youtube-comment-VIDKHABRI1-CIDPLAIN"


def test_unanswered_gaps_only_unreplied_gap_comments(tmp_path):
    base, _ = _story_store(tmp_path)
    from mittified_monitor.core.models import from_dict, AssetPacket
    from mittified_monitor.core.store import JsonlStore
    packets = [from_dict(AssetPacket, r)
               for r in JsonlStore("packets", base=str(base)).read_all()]
    handles = {"VIDKHABRI1": KHABRI_2_HANDLE, "VIDOTHER1": "creator_beta"}
    comments = khabri_comments_for_story(packets, handles)
    gaps = unanswered_gaps(comments)
    assert [g["packet_id"] for g in gaps] == [
        "youtube-comment-VIDKHABRI1-CIDGAP01"]
    # The answered gap comment is a gap but has a reply in the store.
    answered = next(c for c in comments
                    if c["packet_id"] == "youtube-comment-VIDKHABRI1-CIDGAP02")
    assert answered["is_gap"] is True and answered["answered"] is True


def test_gap_angle_names_unanswered_gap_and_packet(tmp_path):
    base, _ = _story_store(tmp_path)
    from mittified_monitor.core.models import from_dict, AssetPacket
    from mittified_monitor.core.store import JsonlStore
    packets = [from_dict(AssetPacket, r)
               for r in JsonlStore("packets", base=str(base)).read_all()]
    handles = {"VIDKHABRI1": KHABRI_2_HANDLE}
    comments = khabri_comments_for_story(packets, handles)
    angle = gap_angle_for_story(comments)
    assert "proof dikhao" in angle
    assert "youtube-comment-VIDKHABRI1-CIDGAP01" in angle
    assert "no reply in the store" in angle


def test_gap_angle_with_no_comments_says_so():
    angle = gap_angle_for_story([])
    assert "No Khabri 2.0 comments in the store" in angle
    assert "no unanswered" in angle


def test_comment_cap_is_fifty(tmp_path):
    khabri = _khabri_clip()
    comments = [
        _comment(f"youtube-comment-VIDKHABRI1-C{i:03d}", "VIDKHABRI1",
                 f"comment {i}", likes=i)
        for i in range(60)
    ]
    packets = [khabri] + comments
    clusters = [{"cluster_id": "cluster-1", "lead_id": "lead-1",
                 "packet_ids": [p.packet_id for p in packets]}]
    base = _store(tmp_path, [_lead("lead-1")], packets, clusters)
    summary = export_admitted_delta(base=str(base), out_dir=tmp_path / "out")
    assert summary["stories_exported"] == 1
    assert summary["khabri_comments_total"] == MAX_COMMENTS_PER_STORY
    card = json.loads((tmp_path / "out" / "cards" / "lc-lead-1.json")
                      .read_text(encoding="utf-8"))
    assert len(card["khabri_comments"]) == 50
    assert card["khabri_comments"][0]["likes"] == 59  # highest first


# --- launch card ------------------------------------------------------------

def test_card_uses_store_only_hook_verbatim_and_missing_timestamp(tmp_path):
    base, _ = _story_store(tmp_path)
    summary = export_admitted_delta(base=str(base), out_dir=tmp_path / "out")
    assert summary["stories_exported"] == 1
    card = json.loads((tmp_path / "out" / "cards" / "lc-lead-1.json")
                      .read_text(encoding="utf-8"))
    assert card["card_id"] == "lc-lead-1"
    assert card["lead_id"] == "lead-1"
    assert card["hook_line"] == "Fictional story"  # lead title, verbatim
    assert card["verbatim_text"] == "Khabri 2.0 covers the fictional story"
    assert len(card["exhibits"]) == 2  # both story clips (Khabri + other)
    assert card["exhibits"][0]["url"] == KHABRI_CLIP_URL
    assert card["exhibits"][0]["timestamp"] == "missing"
    assert card["exhibits"][0]["start_s"] is None
    assert card["exhibits"][0]["end_s"] is None
    assert card["exhibits"][0]["packet_id"] == "c-khabri-1"
    assert "exhibit timestamp: missing" in " ".join(card["missing"])
    cited = set(card["packet_ids"])
    assert "youtube-comment-VIDKHABRI1-CIDGAP01" in cited
    assert "c-khabri-1" in cited
    md = (tmp_path / "out" / "cards" / "lc-lead-1.md").read_text(encoding="utf-8")
    assert "Timestamp: missing" in md
    assert KHABRI_CLIP_URL in md


def test_news_only_story_card_has_no_exhibits_and_says_so(tmp_path):
    news = packet("n1", handle="news_outlet", platform="news", kind="post",
                  text="Fictional news headline", url="https://example.invalid/n1",
                  at="2026-12-01T09:00:00+00:00")
    clusters = [{"cluster_id": "cluster-9", "lead_id": "lead-9",
                 "packet_ids": ["n1"]}]
    base = _store(tmp_path, [_lead("lead-9", title="News-only story")],
                  [news], clusters)
    summary = export_admitted_delta(base=str(base), out_dir=tmp_path / "out")
    assert summary["stories_exported"] == 1
    assert summary["stories_with_no_khabri_comments"] == 1
    assert summary["stories_with_no_exhibits"] == 1
    card = json.loads((tmp_path / "out" / "cards" / "lc-lead-9.json")
                      .read_text(encoding="utf-8"))
    assert card["exhibits"] == []
    assert any("no clip/reel packet" in m for m in card["missing"])
    assert any("khabri_2_comments" in m for m in card["missing"])
    assert "No Khabri 2.0 comments in the store" in card["khabri_gap_angle"]
    md = (tmp_path / "out" / "cards" / "lc-lead-9.md").read_text(encoding="utf-8")
    assert "no <5s exhibit can be cut" in md


def test_card_with_stored_trim_uses_it(tmp_path):
    timed = clip("c-timed", handle="creator_alpha",
                 url="https://example.invalid/timed",
                 at="2026-12-01T10:00:00+00:00", text="timed clip")
    timed.metrics = {"start_s": 12.0, "end_s": 16.0}
    clusters = [{"cluster_id": "cluster-1", "lead_id": "lead-1",
                 "packet_ids": ["c-timed"]}]
    base = _store(tmp_path, [_lead("lead-1")], [timed], clusters)
    summary = export_admitted_delta(base=str(base), out_dir=tmp_path / "out")
    assert summary["stories_exported"] == 1
    card = json.loads((tmp_path / "out" / "cards" / "lc-lead-1.json")
                      .read_text(encoding="utf-8"))
    assert card["exhibits"][0]["timestamp"] == "12s-16s"
    assert card["exhibits"][0]["start_s"] == 12.0
    assert card["exhibits"][0]["end_s"] == 16.0


def test_card_refuses_story_with_no_hook_or_verbatim(tmp_path):
    blank = packet("b1", handle="creator_alpha", platform="youtube",
                   kind="post", text="", url="",
                   at="2026-12-01T10:00:00+00:00")
    clusters = [{"cluster_id": "cluster-1", "lead_id": "lead-blank",
                 "packet_ids": ["b1"]}]
    base = _store(tmp_path,
                  [_lead("lead-blank", title="")], [blank], clusters)
    summary = export_admitted_delta(base=str(base), out_dir=tmp_path / "out")
    assert summary["stories_exported"] == 0
    assert summary["skipped"][0]["lead_id"] == "lead-blank"
    assert "cannot write a hook" in summary["skipped"][0]["reason"]


# --- batching + delta watermark ----------------------------------------------

def test_batches_cap_at_five_and_delta_watermark(tmp_path):
    leads, packets, clusters = [], [], []
    for i in range(7):
        lid = f"lead-{i}"
        leads.append(_lead(lid, title=f"Story {i}", score=9.0 - i))
        pkt = clip(f"c-{i}", handle="creator_alpha",
                   url=f"https://example.invalid/{i}",
                   at="2026-12-01T10:00:00+00:00", text=f"clip {i}")
        packets.append(pkt)
        clusters.append({"cluster_id": f"cluster-{i}", "lead_id": lid,
                         "packet_ids": [f"c-{i}"]})
    base = _store(tmp_path, leads, packets, clusters)
    out = tmp_path / "out"
    first = export_admitted_delta(base=str(base), out_dir=out)
    assert first["stories_exported"] == 7
    assert first["batches"] == 2
    assert len(first["batch_files"]) == 4  # 2 batches x json+md
    assert len(first["card_files"]) == 14  # 7 cards x json+md
    batch = json.loads((out / "batches" / "gemini-delta-story-001.json")
                       .read_text(encoding="utf-8"))
    assert batch["kind"] == "story"
    assert len(batch["items"]) == 5
    assert batch["items"][0]["item_id"] == "lead-0"  # highest score first
    md = (out / "batches" / "gemini-delta-story-001.md").read_text(encoding="utf-8")
    assert "gemini-delta-story-001" in md
    # Second run: delta is empty — nothing re-exported.
    second = export_admitted_delta(base=str(base), out_dir=out)
    assert second["stories_exported"] == 0
    assert second["batches"] == 0
    # --all re-exports everything.
    third = export_admitted_delta(base=str(base), out_dir=out,
                                  include_exported=True)
    assert third["stories_exported"] == 7


def test_quarantined_and_blocked_leads_never_exported(tmp_path):
    ok = _lead("lead-ok", score=5.0)
    quar = _lead("lead-quar", score=10.0, status="quarantined")
    blocked = _lead("lead-blocked", score=10.0, blocked="single_clip")
    pkt = clip("c-ok", handle="creator_alpha",
               url="https://example.invalid/ok",
               at="2026-12-01T10:00:00+00:00", text="ok clip")
    clusters = [{"cluster_id": "cluster-ok", "lead_id": "lead-ok",
                 "packet_ids": ["c-ok"]}]
    base = _store(tmp_path, [ok, quar, blocked], [pkt], clusters)
    summary = export_admitted_delta(base=str(base), out_dir=tmp_path / "out")
    assert summary["exported_lead_ids"] == ["lead-ok"]


def test_explicit_lead_ids_must_be_admitted(tmp_path):
    base, _ = _story_store(tmp_path)
    summary = export_admitted_delta(
        base=str(base), out_dir=tmp_path / "out",
        lead_ids=["lead-1", "lead-missing", "lead-1"])
    assert summary["exported_lead_ids"] == ["lead-1"]
    assert any(s["lead_id"] == "lead-missing" for s in summary["skipped"])


def test_export_never_writes_the_store(tmp_path):
    base, _ = _story_store(tmp_path)
    before = {
        name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()
        for name in ("leads.jsonl", "packets.jsonl", "clusters.jsonl")
    }
    export_admitted_delta(base=str(base), out_dir=tmp_path / "out")
    after = {
        name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()
        for name in ("leads.jsonl", "packets.jsonl", "clusters.jsonl")
    }
    assert before == after


def test_story_batch_kind_accepted_by_build_batches():
    item = {"item_id": "lead-1", "kind": "story",
            "text": "reading brief", "source_url": KHABRI_CLIP_URL,
            "khabri_comments": [{"packet_id": "p1", "author": "@x",
                                  "text": "proof?", "likes": 5,
                                  "video_id": "V", "source_url": "",
                                  "is_reply": False, "is_gap": True,
                                  "answered": False}]}
    batches = build_batches([item], kind="story")
    assert len(batches) == 1 and batches[0].kind == "story"
    md = batch_to_markdown(batches[0])
    assert "[UNANSWERED proof/clip GAP]" in md
    assert "proof?" in md


def test_cli_main_exports_and_prints_summary(tmp_path, capsys):
    base, _ = _story_store(tmp_path)
    summary = main(["--base", str(base), "--out", str(tmp_path / "cli-out")])
    assert summary["stories_exported"] == 1
    assert "gemini-delta-story-001" in capsys.readouterr().out
    assert (tmp_path / "cli-out" / "export_state.json").exists()
