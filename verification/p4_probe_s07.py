"""Independent P4 verification probe — s07_gates (tasks 61-70 + no-bypass).
Fixtures only (fictional handles, example.test URLs). No network.
Prints PASS/FAIL per check; exit 0 only if every check passes.
"""
import inspect
import os
import sys
import tempfile

ROOT = "/home/hatch/workspace/mittified_monitor"
for p in (os.path.join(ROOT, "src"), os.path.join(ROOT, "slices")):
    sys.path.insert(0, p)

from mittified_monitor.core.models import AssetPacket, Cluster, Lead
from s07_gates.gates import (GATE_INVENTORY, GATES, GapFindings, GateContext,
                             admit_cluster, admit_lead, context_from_packets,
                             corroboration_gate, greenlit_feed,
                             khabri_gap_gate, quarantine_gate, run_all_gates,
                             single_clip_gate)
from s07_gates.clustering import (apply_receipt_stamp, cluster_packets,
                                  collapse_duplicates, earliest_receipt,
                                  transcript_overlap)
from s07_gates.normalize import (canonical_phrase, normalize_entity,
                                 normalize_text)
from s07_gates.credibility import CredibilityLedger
from s07_gates.skepticism import analyze_comments

FAILURES = []


def check(label, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + label + (f" :: {extra}" if extra else ""))
    if not cond:
        FAILURES.append(label)


def pkt(pid, text, entities=None, at="2026-12-01T10:00:00+00:00",
        platform="youtube", kind="post", handle="creatoralpha", metrics=None):
    m = {"entities": list(entities or [])}
    m.update(metrics or {})
    return AssetPacket(packet_id=pid, source_url=f"https://example.test/watch/{pid}",
                       captured_at=at, creator_handle=handle, platform=platform,
                       kind=kind, text=text, metrics=m)


# ---- Task 61: entity + time clustering, not keywords ----
p1 = pkt("a1", "creator alpha responds", ["creatoralpha"], at="2026-12-01T10:00:00+00:00")
p2 = pkt("a2", "creator alpha replies again", ["creatoralpha"], at="2026-12-01T11:00:00+00:00")
p3 = pkt("a3", "drama drama drama", ["creatorbeta"], at="2026-12-01T10:30:00+00:00")
p4 = pkt("a4", "creator alpha late", ["creatoralpha"], at="2026-12-04T12:00:00+00:00")  # 73h after p1, 73h after p2
p5 = pkt("a5", "no entities here", [], at="2026-12-01T10:15:00+00:00")
cls = cluster_packets([p1, p2, p3, p4, p5])
by_id = {frozenset(c.packet_ids): c for c in cls}
check("61 shared entity within window clusters", frozenset({"a1", "a2"}) in by_id)
check("61 shared keyword, no shared entity, stays split",
      frozenset({"a3"}) in by_id and frozenset({"a1", "a2", "a3"}) not in by_id)
check("61 same entity 73h apart stays split (72h window)",
      frozenset({"a4"}) in by_id)
check("61 entity-less packet is singleton", frozenset({"a5"}) in by_id)
p6 = pkt("a6", "creator alpha edge", ["creatoralpha"], at="2026-12-04T10:00:00+00:00")  # exactly 72h
cls2 = cluster_packets([p1, p6])
check("61 exactly-72h boundary clusters", len(cls2) == 1, f"got {len(cls2)} clusters")

# ---- Task 62: Roman-Urdu normalization ----
check("62 saboot/suboot fold", "suboot" in normalize_text("Saboot dikhao yaar"))
check("62 kia->kya + yaaaar->yaar", normalize_text("kia yaaaar") == "kya yaar",
      normalize_text("kia yaaaar"))
check("62 entity variants merge",
      normalize_entity("Ducky Bhai Official") == normalize_entity("ducky bhai") == "duckybhai")
check("62 phrase canonical equality",
      canonical_phrase("saboot dikhao") == canonical_phrase("suboot dikhao"))
urdu = normalize_text("ثبوت چاہیے")
check("62 Urdu-script NOT transliterated (documented limit)", "suboot" not in urdu, urdu)

# ---- Task 63: duplicate collapse by transcript overlap ----
origin = pkt("o1", "alpha says the full story here today", ["creatoralpha"],
             at="2026-12-01T10:00:00+00:00", kind="clip")
mirror = pkt("o2", "alpha says the full story here today", ["creatoralpha"],
             at="2026-12-01T12:00:00+00:00", kind="clip", handle="clip_channel_x")
other = pkt("o3", "completely different topic about gaming news", ["creatoralpha"],
            at="2026-12-01T13:00:00+00:00", kind="clip", handle="creator_beta")
d = collapse_duplicates([mirror, other, origin])  # shuffled input order
check("63 re-upload collapses to earliest origin",
      d.origin_packet_id == "o1" and d.duplicate_of.get("o2") == "o1", str(d))
check("63 low-overlap packet is not a duplicate", "o3" not in d.duplicate_of)
check("63 empty list origin blank", collapse_duplicates([]).origin_packet_id == "")
check("63 overlap metric sane",
      transcript_overlap("alpha says the full story", "alpha says the full story") == 1.0)

# ---- Task 64: earliest receipt stamp ----
lead = Lead(lead_id="L1", title="t")
apply_receipt_stamp(lead, [mirror, origin, other])
check("64 stamp points at origin not mirror",
      lead.earliest_receipt_at == "2026-12-01T10:00:00+00:00"
      and lead.earliest_receipt_url == "https://example.test/watch/o1",
      f"{lead.earliest_receipt_at} {lead.earliest_receipt_url}")

# ---- Task 65: Khabri gap gate — all 3 gap conditions + no-gap drop ----
v = khabri_gap_gate(GateContext(khabri_published=True, gap=None))
check("65 khabri published, no gap -> BLOCKED",
      not v.passed and v.blocked_reason == "khabri_already_published_no_gap", v.blocked_reason)
v = khabri_gap_gate(GateContext(khabri_published=True,
                                gap=GapFindings(unanswered_comment_gap=True,
                                                gap_phrases=["proof?", "biased"])))
check("65 gap 1: unanswered comment gap -> PASS",
      v.passed and "unanswered_comment_gap" in v.detail.get("gaps_found", []), str(v.detail))
v = khabri_gap_gate(GateContext(khabri_published=True,
                                gap=GapFindings(missing_primary_receipt=True)))
check("65 gap 2: missing primary receipt -> PASS",
      v.passed and "missing_primary_receipt" in v.detail.get("gaps_found", []))
v = khabri_gap_gate(GateContext(khabri_published=True,
                                gap=GapFindings(skipped_upstream_origin=True)))
check("65 gap 3: skipped upstream origin -> PASS",
      v.passed and "skipped_upstream_origin" in v.detail.get("gaps_found", []))
check("65 not published -> PASS",
      khabri_gap_gate(GateContext(khabri_published=False)).passed)
ld = Lead(lead_id="L65", title="t")
# context passes quarantine + single-clip so the Khabri gate is the decider
admit_lead(ld, GateContext(khabri_published=True, gap=GapFindings(),
                           has_primary_receipt=True, packet_count=3, platform_count=2))
check("65 admit_lead applies named refusal to lead",
      ld.blocked_reason == "khabri_already_published_no_gap", ld.blocked_reason)

# ---- Task 66: corroboration gate ----
v = corroboration_gate(GateContext(claim_kind="arrest", self_claim_only=True, corroboration=[]))
check("66 arrest self-claim, no corroboration -> BLOCKED",
      not v.passed and v.blocked_reason == "unverified_self_claim_needs_corroboration")
for kind in ("witness", "news", "fir", "third_party_receipt"):
    check(f"66 arrest self-claim + {kind} -> PASS",
          corroboration_gate(GateContext(claim_kind="arrest", self_claim_only=True,
                                         corroboration=[kind])).passed)
v = corroboration_gate(GateContext(claim_kind="boycott", self_claim_only=True,
                                   corroboration=["rumor"]))
check("66 unknown corroboration kind does NOT count", not v.passed)
check("66 non-stakes claim passes",
      corroboration_gate(GateContext(claim_kind="other", self_claim_only=True)).passed)
check("66 third-party claim passes without corroboration",
      corroboration_gate(GateContext(claim_kind="arrest", self_claim_only=False)).passed)

# ---- Task 67: credibility ledger ----
with tempfile.TemporaryDirectory() as td:
    led = CredibilityLedger(base=td)
    check("67 fresh entity factor 1.0", led.downrank_factor("creatoralpha") == 1.0)
    led.record_outcome("Creator Alpha", "staged_prank", ended_in="thumbnail_reveal")
    check("67 one staged prank halves",  abs(led.downrank_factor("creatoralpha") - 0.5) < 1e-9)
    led.record_outcome("creator alpha", "staged_prank", ended_in="music_drop")
    check("67 repeat offender halves again", led.downrank_factor("creatoralpha") == 0.25)
    check("67 repeat offender flag at threshold 2",
          led.is_repeat_offender("creatoralpha"))
    led.record_outcome("creatoralpha", "genuine", ended_in="verified_event")
    check("67 genuine outcome buys back one halving",
           abs(led.downrank_factor("creatoralpha") - 0.5) < 1e-9)
    for _ in range(6):
        led.record_outcome("creatoralpha", "staged_prank")
    check("67 floor 0.10, never zeroed",
          led.downrank_factor("creatoralpha") == 0.10)
    score, detail = led.apply_to_score(["creatoralpha", "creator_beta"], 10.0)
    check("67 apply_to_score uses worst offender",
          score == 1.0 and detail.get("creatoralpha") == 0.10, f"{score} {detail}")
    try:
        led.record_outcome("creatoralpha", "bogus")
        check("67 invalid outcome rejected", False)
    except ValueError:
        check("67 invalid outcome rejected", True)
    led2 = CredibilityLedger(base=td)
    check("67 ledger persists across instances (JSONL)",
          led2.counts("creatoralpha")[0] == 8, str(led2.counts("creatoralpha")))

# ---- Task 68: skepticism weighting ----
rep = analyze_comments(["fake video", "scripted drama", "fake", "staged prank",
                        "fake acting", "scripted", "fake", "paid drama",
                        "nice video", "love it"], views=200_000)
check("68 dominant skepticism + view spike = manufactured bait",
      rep.manufactured_bait and rep.skepticism_share == 0.8 and abs(rep.weight - 0.2) < 1e-9,
      f"bait={rep.manufactured_bait} share={rep.skepticism_share} w={rep.weight}")
rep = analyze_comments(["fake", "fake", "fake", "fake", "fake",
                        "fake", "fake", "fake", "ok", "ok"], views=10_000)
check("68 skepticism without spike downweights but not bait",
      not rep.manufactured_bait and abs(rep.weight - 0.2) < 1e-9)
rep = analyze_comments(["great video", "love it"], views=500_000)
check("68 no skepticism full weight", rep.weight == 1.0 and not rep.manufactured_bait)
rep = analyze_comments(["suboot dikhao", "full clip please", "proof?", "nice"],
                        views=1000)
check("68 proof demands counted separately",
      rep.proof_demand_share == 0.75, f"share={rep.proof_demand_share}")
rep = analyze_comments([], views=999_999)
check("68 empty comments neutral", rep.weight == 1.0 and not rep.manufactured_bait)

# ---- Task 69: single-clip filter ----
v = single_clip_gate(GateContext(packet_count=1, platform_count=1, spillover=[]))
check("69 isolated single clip -> BLOCKED",
      not v.passed and v.blocked_reason == "isolated_single_clip_no_spillover")
for sig in ("deleted_upload", "sponsor_action", "legal_action", "multi_creator_response"):
    check(f"69 single clip + spillover {sig} -> PASS",
          single_clip_gate(GateContext(packet_count=1, platform_count=1,
                                       spillover=[sig])).passed)
check("69 multi-packet passes",
      single_clip_gate(GateContext(packet_count=2, platform_count=1)).passed)
check("69 multi-platform passes",
      single_clip_gate(GateContext(packet_count=1, platform_count=2)).passed)

# ---- Task 70: rumor quarantine + fail-closed feed ----
v = quarantine_gate(GateContext(has_primary_receipt=False, receipt_kinds=[]))
check("70 no primary receipt -> BLOCKED",
      not v.passed and v.blocked_reason == "no_primary_receipt_quarantine")
check("70 with receipt -> PASS",
      quarantine_gate(GateContext(has_primary_receipt=True, receipt_kinds=["video"])).passed)
ld = Lead(lead_id="L70", title="t", score=9.9)
admit_lead(ld, GateContext(has_primary_receipt=False))
check("70 admit_lead quarantines + names reason",
      ld.status == "quarantined" and ld.blocked_reason == "no_primary_receipt_quarantine",
      f"{ld.status} {ld.blocked_reason}")
good = Lead(lead_id="good", title="g", score=5.0)
bad = Lead(lead_id="bad", title="b", score=9.9)
feed = greenlit_feed([good, bad], {
    "good": GateContext(has_primary_receipt=True, packet_count=3, platform_count=2),
    "bad": GateContext(has_primary_receipt=False, packet_count=1, platform_count=1),
})
check("70 greenlit feed excludes blocked despite high score",
      [x.lead_id for x in feed] == ["good"] and bad.status == "quarantined")
orphan = Lead(lead_id="orphan", title="o", score=9.9)
feed = greenlit_feed([orphan], {})
check("70 greenlit feed FAIL-CLOSED without context",
      feed == [] and orphan.blocked_reason == "no_gate_context_fail_closed",
      orphan.blocked_reason)
ctx = context_from_packets([pkt("c1", "just talk", kind="comment_thread")])
check("70 context_from_packets: comment-only has no receipt",
      not ctx.has_primary_receipt)
ctx = context_from_packets([pkt("c2", "clip", kind="clip", platform="youtube")])
check("70 context_from_packets: clip+URL is a video receipt",
      ctx.has_primary_receipt and "video" in ctx.receipt_kinds)
ctx = context_from_packets([pkt("c3", "news", kind="post", platform="news")])
check("70 context_from_packets: news post is a news_report receipt",
      "news_report" in ctx.receipt_kinds)

# ---- No-bypass rule: inspect signatures + call sites ----
BANNED = {"force", "skip", "bypass", "override", "ignore"}
funcs = {"admit_lead": admit_lead, "admit_cluster": admit_cluster,
         "greenlit_feed": greenlit_feed, "run_all_gates": run_all_gates,
         "quarantine_gate": quarantine_gate, "khabri_gap_gate": khabri_gap_gate,
         "corroboration_gate": corroboration_gate, "single_clip_gate": single_clip_gate}
for name, fn in funcs.items():
    params = set(inspect.signature(fn).parameters)
    check(f"no-bypass: {name} has no force/skip/bypass param",
          not (params & BANNED), str(sorted(params)))
for name, fn in (("admit_lead", admit_lead), ("admit_cluster", admit_cluster),
                 ("greenlit_feed", greenlit_feed)):
    check(f"no-bypass: {name} calls run_all_gates",
          "run_all_gates" in inspect.getsource(fn))
check("no-bypass: registry is exactly the 4 gates",
      [g.__name__ for g in GATES] == ["quarantine_gate", "khabri_gap_gate",
                                      "corroboration_gate", "single_clip_gate"])
check("no-bypass: inventory covers all 4 gates",
      set(GATE_INVENTORY) == {g.__name__ for g in GATES})
# admit_cluster returns verdict without applying it (caller must read it)
src = inspect.getsource(admit_cluster)
check("OBSERVE admit_cluster returns verdict unapplied (caller must act)",
      "return run_all_gates(ctx)" in src)

print()
print(f"FAILURES: {len(FAILURES)}")
for f in FAILURES:
    print(" - " + f)
sys.exit(1 if FAILURES else 0)
