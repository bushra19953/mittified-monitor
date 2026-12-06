"""Independent P4 verification probe — s08_scoring (tasks 71-80).
Fixtures only (fictional handles, example.test URLs). No network.
Prints PASS/FAIL per check; exit 0 only if every check passes.
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = "/home/hatch/workspace/mittified_monitor"
for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "slices")):
    sys.path.insert(0, p)

from mittified_monitor.core.models import AssetPacket, Cluster, Lead
from mittified_monitor.core.store import JsonlStore
from s08_scoring.evidence import (classify_packet_evidence, evidence_counts,
                                  flag_missing_evidence, missing_receipt_types)
from s08_scoring.scoring import (FrictionSignals, apply_to_lead, score_story,
                                 snr_band)
from s08_scoring.phases import apply_to_cluster, current_phase, detect_phases
from s08_scoring.hysteresis import AlertHysteresis, HysteresisState
from s08_scoring.feuds import (FeudRegistry, feud_fingerprint)
from s08_scoring.launch_card import build_launch_card, pick_exhibits
from s08_scoring.gemini_batch import (build_batches, batch_to_markdown,
                                      chunk_items, comment_gap_item,
                                      transcript_item, write_batch)
from s08_scoring.clip_prep import (ClipSegment, apply_plan, plan_trim,
                                   sha256_file, strip_clutter)

FAILURES = []


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + (f" :: {extra}" if extra else ""))
    if not cond:
        FAILURES.append(label)


def packet(pid, handle="creator_alpha", platform="youtube", kind="post", text="",
           url="", metrics=None, at="2026-12-01T10:00:00+00:00"):
    return AssetPacket(packet_id=pid, source_url=url, captured_at=at,
                       creator_handle=handle, platform=platform, kind=kind,
                       text=text, metrics=metrics or {})


# ---- Task 71: SNR = receipts / rumors ----
pk = [
    packet("s1", kind="clip", url="https://example.test/v1", at="2026-12-01T10:00:00+00:00"),
    packet("s2", kind="clip", url="https://example.test/v2", at="2026-12-01T10:01:00+00:00"),
    packet("s3", platform="news", kind="post", url="https://example.test/n1",
           at="2026-12-01T10:02:00+00:00"),
    packet("s4", kind="post", text="rumor talk", at="2026-12-01T10:03:00+00:00"),
    packet("s5", kind="post", text="more rumor", at="2026-12-01T10:04:00+00:00"),
    packet("s6", kind="comment_thread", text="chatter", at="2026-12-01T10:05:00+00:00"),
    packet("s7", kind="post", text="speculation", at="2026-12-01T10:06:00+00:00"),
]
b = score_story(pk)
check("71 SNR = receipts/rumors (3/4 = 0.75)",
      b.receipts == 3 and b.rumors == 4 and b.signal_to_noise == 0.75, str(b))
b0 = score_story([packet("z1", kind="clip", url="https://example.test/v9")])
check("71 zero rumors uses floor of 1 (SNR = receipts)",
      b0.signal_to_noise == 1.0, str(b0.signal_to_noise))
check("71 snr bands", snr_band(1.5) == "strong" and snr_band(0.7) == "weak"
      and snr_band(0.2) == "poor")
ld = Lead(lead_id="L71", title="t")
apply_to_lead(ld, pk)
check("71 apply_to_lead writes score fields",
      ld.signal_to_noise == 0.75 and ld.score == 0.75, f"{ld.signal_to_noise} {ld.score}")

# ---- Task 72: phase transitions ----
seq = [
    packet("p1", handle="creator_alpha", kind="post", text="my claim",
           at="2026-12-01T10:00:00+00:00"),
    packet("p2", handle="creator_beta", kind="post", text="reply to alpha",
           at="2026-12-01T10:10:00+00:00"),
    packet("p3", handle="creator_alpha", kind="clip", url="https://example.test/v3",
           text="receipt clip", at="2026-12-01T10:20:00+00:00"),
    packet("p4", handle="news_desk", platform="news", kind="post",
           url="https://example.test/n2", text="police fir filed",
           at="2026-12-01T10:30:00+00:00"),
]
trs = detect_phases(seq)
check("72 full phase ladder claim->response->counter-receipt->institutional",
      [t.phase for t in trs] == ["claim", "response", "counter-receipt", "institutional"],
      str([t.phase for t in trs]))
check("72 current_phase is institutional", current_phase(seq) == "institutional")
cl = Cluster(cluster_id="c1", packet_ids=["p1", "p2", "p3", "p4"])
apply_to_cluster(cl, seq)
check("72 apply_to_cluster stamps phase", cl.phase == "institutional")
early_receipt = [
    packet("q1", handle="creator_alpha", kind="clip", url="https://example.test/v4",
           at="2026-12-01T10:00:00+00:00"),
    packet("q2", handle="creator_beta", kind="post", text="reply",
           at="2026-12-01T10:10:00+00:00"),
]
check("72 receipt before any response is NOT counter-receipt",
      [t.phase for t in detect_phases(early_receipt)] == ["claim", "response"])
check("72 phases never move backwards",
      current_phase(seq + [packet("p5", handle="creator_beta", kind="post",
                                  text="late reply", at="2026-12-01T11:00:00+00:00")])
      == "institutional")
check("72 empty packet list is claim", current_phase([]) == "claim")

# ---- Task 73: hysteresis ----
h = AlertHysteresis(trigger=5.0, clear=2.0)
check("73 below trigger stays idle", h.update(3.0) == "idle")
check("73 at trigger fires", h.update(5.0) == "alerting")
check("73 holds between clear and trigger", h.update(4.0) == "alerting")
check("73 below clear goes idle", h.update(1.0) == "idle")
check("73 retrigger counts", h.update(9.0) == "alerting" and h.state.trigger_count == 2)
try:
    AlertHysteresis(trigger=2.0, clear=5.0)
    check("73 trigger<=clear refused", False)
except ValueError:
    check("73 trigger<=clear refused", True)
h2 = AlertHysteresis(trigger=5.0, clear=2.0,
                     state=HysteresisState.from_dict(h.state.to_dict()))
check("73 state round-trips through dict",
      h2.state.state == "alerting" and h2.state.trigger_count == 2)

# ---- Task 74: TikTok noise penalty ----
tt_only = [packet("t1", platform="tiktok", kind="clip", url="https://example.test/t1"),
           packet("t2", platform="tiktok", kind="clip", url="https://example.test/t2")]
b = score_story(tt_only)
check("74 TikTok-only penalised x0.5",
      b.tiktok_penalty_applied and b.final_score == 1.0, str(b))
tt_x = tt_only + [packet("t3", platform="x", kind="post", text="rumor repost")]
b = score_story(tt_x)
check("74 TikTok + X rumor post escapes penalty (GAP: X post is not corroboration)",
      not b.tiktok_penalty_applied, str(b))
tt_yt = tt_only + [packet("t4", platform="youtube", kind="post",
                          url="https://example.test/y1",
                          metrics={"evidence": "corroboration"})]
b = score_story(tt_yt)
check("74 TikTok + genuine corroboration not penalised", not b.tiktok_penalty_applied)

# ---- Task 75: friction reward / PR-stunt downrank ----
b = score_story(pk, FrictionSignals(sides_active=1, curiosity_gap=0.9))
check("75 one side = no friction bonus", b.friction_bonus == 0.0)
b = score_story(pk, FrictionSignals(sides_active=3, curiosity_gap=0.8))
check("75 two-sided friction + curiosity bonus (0.5 + 0.4)",
      b.friction_bonus == 0.9, str(b.friction_bonus))
b = score_story(pk, FrictionSignals(sides_active=10, curiosity_gap=1.0))
check("75 friction bonus capped at 1.0", b.friction_bonus == 1.0)
b = score_story(pk, FrictionSignals(is_recycled_pr_stunt=True, new_receipts=0))
check("75 recycled PR stunt, zero new receipts downranked x0.4",
      b.pr_stunt_penalty_applied and b.final_score == round(0.75 * 0.4, 3), str(b))
b = score_story(pk, FrictionSignals(is_recycled_pr_stunt=True, new_receipts=2))
check("75 PR stunt WITH new receipts not downranked", not b.pr_stunt_penalty_applied)

# ---- Task 76: feud fingerprints ----
f1 = feud_fingerprint("Creator Alpha", "Creator Beta", "2026-12-01T10:00:00+00:00")
f2 = feud_fingerprint("creator beta", "creator alpha", "2026-12-01T10:00:00+00:00")
check("76 fingerprint order-independent, same window", f1 == f2, f"{f1} vs {f2}")
f3 = feud_fingerprint("Creator Alpha", "Creator Beta", "2026-12-10T10:00:00+00:00")
check("76 fingerprint changes in a new window", f3 != f1)
f4 = feud_fingerprint("ducky bhai official", "Creator Beta", "2026-12-01T10:00:00+00:00")
f5 = feud_fingerprint("Ducky Bhai", "Creator Beta", "2026-12-01T10:00:00+00:00")
check("76 spelling-variant pair gives DIFFERENT fingerprint (GAP: no canonicalisation)",
      f4 != f5, f"{f4} vs {f5}")
with tempfile.TemporaryDirectory() as td:
    reg = FeudRegistry(store=JsonlStore("feud_registry", base=td))
    reg.register_outcome(f1, "rejected", entities=("creator_alpha", "creator_beta"))
    check("76 rejected feud is muted", reg.is_muted(f1))
    reg.register_outcome(f1, "watching", entities=("creator_alpha", "creator_beta"))
    check("76 watching is not muted", not reg.is_muted(f1))
    reg.register_outcome(f1, "covered", entities=("creator_alpha", "creator_beta"))
    check("76 covered feud is muted", reg.is_muted(f1))
    rumor = packet("r1", handle="creator_alpha", kind="post", text="talk")
    check("76 rumor does NOT reopen muted feud",
          not reg.new_proof_warrants_reopen(f1, rumor))
    new_clip = packet("r2", handle="creator_alpha", kind="clip",
                      url="https://example.test/newproof",
                      at="2026-12-02T10:00:00+00:00")
    check("76 new primary receipt with unseen URL reopens",
          reg.new_proof_warrants_reopen(f1, new_clip))
    reg.record_proof(f1, new_clip)
    check("76 same URL cannot reopen twice",
          not reg.new_proof_warrants_reopen(f1, new_clip))
    reply = packet("r3", handle="creator_beta", kind="post", text="my reply",
                   metrics={"reply_to": "r1"}, at="2026-12-02T11:00:00+00:00")
    check("76 direct reply from pair member reopens (consistent naming)",
          reg.new_proof_warrants_reopen(f1, reply))
    # GAP: same reply, but feud entities registered under DISPLAY names
    # ("Creator Beta") while the packet handle is underscore-style
    # ("creator_beta") — _normalize_name only lowercases/collapses spaces.
    reg3 = FeudRegistry()
    fp3 = feud_fingerprint("Creator Alpha", "Creator Beta", "2026-12-01T10:00:00+00:00")
    reg3.register_outcome(fp3, "rejected", entities=("Creator Alpha", "Creator Beta"))
    check("76 GAP: handle 'creator_beta' does NOT match display entity 'Creator Beta'",
          not reg3.new_proof_warrants_reopen(fp3, reply),
          "reopen missed: separator style ('_' vs ' ') is not normalized")
    outsider = packet("r4", handle="creator_gamma", kind="post", text="reply",
                      metrics={"reply_to": "r1"}, at="2026-12-02T11:00:00+00:00")
    check("76 reply from outsider does NOT reopen",
          not reg.new_proof_warrants_reopen(f1, outsider))
    reg2 = FeudRegistry(store=JsonlStore("feud_registry", base=td))
    reg2.load()
    check("76 registry persists via JSONL (muted after reload)", reg2.is_muted(f1))

# ---- Task 77: Launch Card shape ----
verbatim = "yeh suboot hai, full clip dekho\nline two as spoken"
card = build_launch_card(
    "L77", "Creator Alpha ka jhoota dawa expose",
    [{"url": "https://example.test/v1", "start_s": 1.0, "end_s": 5.0, "caption": "receipt"},
     {"url": "https://example.test/v2", "start_s": 0.0, "end_s": 4.5, "caption": "reply"},
     {"url": "https://example.test/v3", "start_s": 2.0, "end_s": 4.5, "caption": "fir"}],
    "proof?", verbatim)
check("77 valid card: 1 hook line, 3 exhibits <5s, gap angle, verbatim exact",
      card.hook_line == "Creator Alpha ka jhoota dawa expose"
      and len(card.exhibits) == 3
      and all(e["end_s"] - e["start_s"] < 5.0 for e in card.exhibits)
      and card.khabri_gap_angle == "proof?"
      and card.verbatim_text == verbatim)
for label, kwargs in [
    ("77 four exhibits refused", dict(exhibits=[{"url": "https://example.test/v", "start_s": 0, "end_s": 4.0}] * 4)),
    ("77 exactly-5s exhibit refused", dict(exhibits=[{"url": "https://example.test/v", "start_s": 0, "end_s": 5.0}])),
    ("77 zero exhibits refused", dict(exhibits=[])),
    ("77 multi-line hook refused", dict(hook_line="line one\nline two")),
    ("77 empty gap angle refused", dict(khabri_gap_angle="")),
    ("77 empty verbatim refused", dict(verbatim_text="  ")),
]:
    try:
        build_launch_card("L77", kwargs.get("hook_line", "hook"),
                          kwargs.get("exhibits", [{"url": "https://example.test/v", "start_s": 0, "end_s": 4.0}]),
                          kwargs.get("khabri_gap_angle", "proof?"),
                          kwargs.get("verbatim_text", "text"))
        check(label, False)
    except ValueError:
        check(label, True)
ex = pick_exhibits([
    packet("e1", kind="clip", url="https://example.test/v1", at="2026-12-01T10:00:00+00:00"),
    packet("e2", kind="clip", url="https://example.test/v2", at="2026-12-01T10:01:00+00:00"),
    packet("e3", kind="clip", url="https://example.test/v3", at="2026-12-01T10:02:00+00:00"),
    packet("e4", kind="clip", url="https://example.test/v4", at="2026-12-01T10:03:00+00:00"),
    packet("e5", kind="post", text="talk", at="2026-12-01T10:04:00+00:00"),
])
check("77 pick_exhibits: 3 earliest primary receipts, 4.5s windows",
      len(ex) == 3 and ex[0]["url"] == "https://example.test/v1"
      and all(x["end_s"] - x["start_s"] == 4.5 for x in ex), str(ex))
check("77 pick_exhibits empty without receipts",
      pick_exhibits([packet("e9", kind="post", text="talk")]) == [])

# ---- Task 78: Gemini Web batch export ----
items = [transcript_item(f"t{i}", f"transcript text {i}",
                         source_url=f"https://example.test/v{i}") for i in range(12)]
batches = build_batches(items, "transcription")
check("78 twelve items -> 3 batches of <=5",
      len(batches) == 3 and [len(b.items) for b in batches] == [5, 5, 2],
      str([len(b.items) for b in batches]))
try:
    chunk_items(items, size=6)
    check("78 chunk size 6 refused", False)
except ValueError:
    check("78 chunk size 6 refused", True)
gap_item = comment_gap_item("g1", [f"comment {i}" for i in range(60)],
                            source_url="https://example.test/v1")
check("78 comment-gap item caps at first 50 comments", len(gap_item["comments"]) == 50)
try:
    build_batches([{"item_id": "empty"}], "transcription")
    check("78 empty item refused", False)
except ValueError:
    check("78 empty item refused", True)
try:
    build_batches(items[:1], "bogus_kind")
    check("78 unknown batch kind refused", False)
except ValueError:
    check("78 unknown batch kind refused", True)
md = batch_to_markdown(batches[0])
check("78 markdown is paste-ready (ids, sources, text)",
      "## 1. t0" in md and "Source: https://example.test/v0" in md
      and "transcript text 0" in md)
with tempfile.TemporaryDirectory() as td:
    paths = write_batch(batches[0], td)
    check("78 write_batch writes .json + .md",
          os.path.exists(paths["json"]) and os.path.exists(paths["markdown"]))
    with open(paths["json"], encoding="utf-8") as fh:
        data = json.load(fh)
    check("78 written JSON parses with 5 items", len(data["items"]) == 5)
src_text = open(os.path.join(ROOT, "slices", "s08_scoring", "gemini_batch.py"),
                encoding="utf-8").read()
check("78 module performs no network I/O (no urllib/requests/socket/http)",
      not any(tok in src_text for tok in ("urllib", "requests", "socket", "http.client",
                                          "api_key", "openai", "google.generativeai")))
check("78 zero OCR: no OCR library/engine referenced in module",
      not any(tok in src_text for tok in ("tesseract", "easyocr", "paddleocr",
                                          "ocr_engine", "image_to_string")))

# ---- Task 79: clip prep (real ffmpeg trim) ----
with tempfile.TemporaryDirectory() as td:
    orig = os.path.join(td, "orig.mp4")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "testsrc=duration=10:size=320x240:rate=10",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", orig],
                       capture_output=True, text=True)
    check("79 test fixture video generated", r.returncode == 0 and os.path.exists(orig),
          r.stderr[-200:])
    segs = [ClipSegment(0, 3, "keep"), ClipSegment(3, 5, "clutter"),
            ClipSegment(5, 6, "silence"), ClipSegment(6, 10, "keep")]
    keep, removed = strip_clutter(segs)
    check("79 strip_clutter drops clutter/silence, keeps ranges",
          [(s.start_s, s.end_s) for s in keep] == [(0, 3), (6, 10)]
          and len(removed) == 2, f"keep={keep} removed={removed}")
    out = os.path.join(td, "working.mp4")
    before = sha256_file(orig)
    plan = plan_trim(orig, segs, out)
    res = apply_plan(plan)
    check("79 ffmpeg trim done, output exists, original sha unchanged",
          res["status"] == "done" and os.path.exists(out)
          and res["original_sha256_before"] == before
          and res["original_sha256_after"] == before
          and sha256_file(orig) == before, str(res))
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration", "-of", "csv=p=0", out],
                           capture_output=True, text=True)
    print(f"OBSERVE 79 output duration (kept 0-3s + 6-10s = 7s expected): "
          f"{probe.stdout.strip()}s (keyframe-aligned -c copy, see module docstring)")
    try:
        plan_trim(orig, segs, orig)
        check("79 out_path == original refused", False)
    except ValueError:
        check("79 out_path == original refused", True)
    try:
        plan_trim(orig, [ClipSegment(0, 10, "clutter")], os.path.join(td, "x.mp4"))
        check("79 all-clutter refused", False)
    except ValueError:
        check("79 all-clutter refused", True)
    plan2 = plan_trim(orig, segs, os.path.join(td, "w2.mp4"),
                      ffmpeg_path="definitely-not-ffmpeg")
    res2 = apply_plan(plan2)
    check("79 no-ffmpeg path writes command file, no fake output",
          res2["status"] == "planned" and os.path.exists(res2["cmd_path"])
          and not os.path.exists(os.path.join(td, "w2.mp4")), str(res2))
clip_src = open(os.path.join(ROOT, "slices", "s08_scoring", "clip_prep.py"),
                encoding="utf-8").read()
check("79 GAP: no automatic silence/clutter DETECTION (labels are caller-supplied)",
      "silencedetect" not in clip_src and "librosa" not in clip_src
      and "detect" not in clip_src.lower().replace("detected", ""))

# ---- Task 80: missing-evidence flags ----
ld = Lead(lead_id="L80", title="t")
flag_missing_evidence(ld, [packet("m1", kind="post", text="rumor")])
check("80 rumor-only packet flags all three receipt types",
      ld.missing_evidence == ["[MISSING_EVIDENCE] news_report",
                              "[MISSING_EVIDENCE] primary_video",
                              "[MISSING_EVIDENCE] screenshot"],
      str(ld.missing_evidence))
full = [packet("m2", kind="clip", url="https://example.test/v1"),
        packet("m3", kind="post", url="https://example.test/img",
               metrics={"has_image": True}),
        packet("m4", platform="news", kind="post", url="https://example.test/n1")]
check("80 complete evidence -> no missing types",
      missing_receipt_types(full) == [])
ld2 = Lead(lead_id="L80b", title="t",
           missing_evidence=["[MISSING_EVIDENCE] screenshot"])
flag_missing_evidence(ld2, [packet("m5", kind="post", text="rumor")])
check("80 flags dedupe and keep existing",
      ld2.missing_evidence.count("[MISSING_EVIDENCE] screenshot") == 1
      and len(ld2.missing_evidence) == 3, str(ld2.missing_evidence))
check("80 evidence classification: clip+URL primary, news corroboration, post rumor",
      classify_packet_evidence(packet("c1", kind="clip", url="https://example.test/v")) == "primary"
      and classify_packet_evidence(packet("c2", platform="news", kind="post",
                                          url="https://example.test/n")) == "corroboration"
      and classify_packet_evidence(packet("c3", kind="post", text="x")) == "rumor"
      and classify_packet_evidence(packet("c4", kind="count_snapshot")) == "ignored")

print()
print(f"FAILURES: {len(FAILURES)}")
for f in FAILURES:
    print(" - " + f)
sys.exit(1 if FAILURES else 0)
