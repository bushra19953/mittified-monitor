"""Pillar-3 re-verify TAIL (recreated after /tmp wipe): real cricket topic,
task-53 deleted echoes on real packet ids, task-48 attention arithmetic."""
import json, sys
sys.path.insert(0, "/home/hatch/workspace/mittified_monitor/slices")
sys.path.insert(0, "/home/hatch/workspace/mittified_monitor/src")
from mittified_monitor.core.models import AssetPacket, from_dict

rows = [json.loads(l) for l in open("/home/hatch/workspace/mittified_monitor/data_live/packets.jsonl") if l.strip()]
packets = [from_dict(AssetPacket, r) for r in rows]

from s06_comments.broad_discovery import classify_topic
news = [p for p in packets if p.platform == "news"]
cric = next((p for p in news if "cricket" in (p.text or "").lower()), None)
print("real cricket news packet:", (cric.text or "")[:100] if cric else "NONE FOUND")
if cric:
    m = classify_topic(cric.text or "", platform="news")
    print("  -> classify_topic:", m.topic if m else None, "| non_creator:", m.is_non_creator if m else "-")

from s06_comments.comment_models import DeletedEcho
from s06_comments.deleted_echoes import detect_deleted_posts, orphan_echoes
posts = [{"post_id": p.packet_id, "post_url": p.source_url or ""} for p in packets
         if p.kind in ("post", "clip")][:20]
dropped = posts[5]
prior, current = posts, [p for p in posts if p["post_id"] != dropped["post_id"]]
echo = DeletedEcho(echo_id="e1", platform="x", source_url="https://x.com/fan/status/1",
                   text="screenshot of the deleted post, why did they delete it",
                   references_post_id=dropped["post_id"],
                   references_post_url=dropped["post_url"], kind="fan_page_post")
echo2 = DeletedEcho(echo_id="e2", platform="x", source_url="https://x.com/fan/status/2",
                    text="where did that post go", references_post_id="never-captured-123",
                    references_post_url="https://example.invalid/p9", kind="comment_demand")
found = detect_deleted_posts(prior, current, [echo, echo2])
print("detect_deleted_posts(real ids, 1 real echo + 1 orphan echo):",
      [(d.post_id, round(d.backlash_score, 2)) for d in found])
print("  -> dropped post detected:", any(d.post_id == dropped["post_id"] for d in found))
print("  -> orphan echoes:", [e.echo_id for e in orphan_echoes(prior, [echo, echo2])])
print("  -> NOTE: no live deletion has ever been observed in the store (0 real comments mention delete);",
      "prior/current sets here are real packet ids, the echoes are constructed from the real dropped id.")

from s05_spillover.attention import shift_attention
led = [{"platform": "tiktok", "first_break_at": "2026-12-05T10:00:00+00:00"},
       {"platform": "tiktok", "first_break_at": "2026-12-05T12:00:00+00:00"},
       {"platform": "tiktok", "first_break_at": "2026-12-06T09:00:00+00:00"},
       {"platform": "youtube", "first_break_at": "2026-12-06T09:00:00+00:00"}]
att = shift_attention(led)
print("shift_attention(3 tiktok breaks): tiktok poll_interval_min =",
      att["tiktok"]["poll_interval_min"], "| youtube =", att["youtube"]["poll_interval_min"],
      "| budget shares sum =", round(sum(v["budget_share"] for v in att.values()), 4))
print("DONE")
