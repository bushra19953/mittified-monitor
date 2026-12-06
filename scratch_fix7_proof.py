"""FIX 7 proof run (scratch only — never data_live).

1. run_gates_stage on scratch_fix7/ (current s07 code, FIX 2 fallback).
2. run_scoring_stage on the same scratch dir (fixed s08 linkage).
3. Report: FWICE lead score + full breakdown, how many admitted leads
   resolve to non-empty packet lists, and how many Gemini batches still
   export with no_packets_attached.
4. Tier-1 check: rebuild clusters.jsonl from the gated_stories audit
   rows, re-score from a clean leads.jsonl, and confirm the same scores.
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))
sys.path.insert(0, str(HERE / "slices"))

from mittified_monitor.core.models import AssetPacket, Lead, from_dict, to_dict
from mittified_monitor.core.store import JsonlStore
from s07_gates.gates import run_gates_stage
from s08_scoring.scoring import (
    _packets_for_lead,
    _resolve_lead_packets,
    derive_early_signals,
    run_scoring_stage,
    score_story,
)
from s08_scoring.evidence import classify_packet_evidence, evidence_counts

BASE = str(HERE / "scratch_fix7")


def latest_leads(base):
    latest = {}
    for row in JsonlStore("leads", base=base).read_all():
        latest[row["lead_id"]] = row
    return latest


def count_no_packets_batches(base):
    """Gemini batch items whose text is the no-packets reading request."""
    n_items = 0
    n_batches = 0
    batch_dir = Path(base) / "gemini_batches"
    for jf in sorted(batch_dir.glob("gemini-transcription-*.json")):
        batch = json.loads(jf.read_text(encoding="utf-8"))
        hits = sum(
            1 for it in batch.get("items", [])
            if "No packets are attached to this lead" in it.get("text", "")
        )
        if hits:
            n_batches += 1
            n_items += hits
    return n_items, n_batches


def analyze(tag):
    leads = latest_leads(BASE)
    admitted = {
        lid: row for lid, row in leads.items()
        if (row.get("status") or "") == "new" and not row.get("blocked_reason")
    }
    packet_rows = {}
    for row in JsonlStore("packets", base=BASE).read_all():
        packet_rows[row["packet_id"]] = row
    packets_by_id = {
        pid: from_dict(AssetPacket, rec) for pid, rec in packet_rows.items()
    }
    mapping = _resolve_lead_packets(BASE)
    resolved = 0
    for lid, row in admitted.items():
        lead = from_dict(Lead, row)
        if _packets_for_lead(lead, packets_by_id, mapping):
            resolved += 1
    no_pkt_items, no_pkt_batches = count_no_packets_batches(BASE)
    fwice = None
    for lid, row in admitted.items():
        if "fwice" in (row.get("title") or "").lower():
            fwice = (lid, row)
            break
    print(f"--- {tag} ---")
    print(f"total leads (latest rows): {len(leads)}")
    print(f"admitted leads: {len(admitted)}")
    print(f"admitted leads resolving to non-empty packet lists: "
          f"{resolved}/{len(admitted)}")
    print(f"gemini no_packets_attached items: {no_pkt_items} "
          f"in {no_pkt_batches} batch file(s)")
    if fwice is None:
        print("FWICE lead: NOT FOUND among admitted leads")
        return None
    lid, row = fwice
    lead = from_dict(Lead, row)
    packets = _packets_for_lead(lead, packets_by_id, mapping)
    print(f"FWICE lead: {lid}")
    print(f"  title: {row.get('title')}")
    print(f"  packets attached: {len(packets)}")
    print(f"  platforms: {sorted({p.platform for p in packets})}")
    print(f"  kinds: {sorted({p.kind for p in packets})}")
    print(f"  stage score: {row.get('score')} | snr: "
          f"{row.get('signal_to_noise')} | missing_evidence: "
          f"{row.get('missing_evidence')}")
    counts = evidence_counts(packets)
    print(f"  evidence counts: {counts}")
    print(f"  per-packet classes: "
          f"{[(p.packet_id, classify_packet_evidence(p)) for p in packets]}")
    bd = score_story(packets)
    print(f"  score_story breakdown (stage inputs): receipts={bd.receipts} "
          f"rumors={bd.rumors} snr={bd.signal_to_noise} "
          f"tiktok_penalty={bd.tiktok_penalty_applied} "
          f"friction_bonus={bd.friction_bonus} "
          f"pr_stunt={bd.pr_stunt_penalty_applied} "
          f"correlation={bd.correlation_bonus} velocity={bd.velocity_bonus} "
          f"phase={bd.phase_bonus} feud={bd.feud_penalty_applied} "
          f"credibility={bd.credibility_factor} final={bd.final_score}")
    early = derive_early_signals(packets)
    bd2 = score_story(packets, early=early)
    print(f"  with derived early signals (NOT applied by the stage): "
          f"surface_count={early.surface_count} phase={early.phase} "
          f"correlation={bd2.correlation_bonus} phase_bonus={bd2.phase_bonus} "
          f"final={bd2.final_score}")
    return row.get("score")


print("== gates stage ==")
print(json.dumps(run_gates_stage(base=BASE), indent=2))
print("== scoring stage (tier 2: gated_stories fallback) ==")
print(json.dumps(run_scoring_stage(base=BASE), indent=2))
score_t2 = analyze("AFTER SCORING (tier 2)")

# Tier-1 check: synthesize clusters.jsonl from the audit rows, re-score.
audit = JsonlStore("gated_stories", base=BASE).read_all()
with open(Path(BASE) / "clusters.jsonl", "w", encoding="utf-8") as f:
    for r in audit:
        f.write(json.dumps({
            "cluster_id": r["cluster_id"],
            "lead_id": r["lead_id"],
            "packet_ids": r["packet_ids"],
        }, ensure_ascii=False) + "\n")
os.remove(Path(BASE) / "leads.jsonl")
# Re-run gates to regenerate leads.jsonl, then score again.
print("== gates stage (tier-1 rerun) ==")
print(json.dumps(run_gates_stage(base=BASE), indent=2))
print("== scoring stage (tier 1: clusters.jsonl) ==")
print(json.dumps(run_scoring_stage(base=BASE), indent=2))
score_t1 = analyze("AFTER SCORING (tier 1)")
print(f"FWICE score tier2={score_t2} tier1={score_t1} match={score_t2 == score_t1}")
