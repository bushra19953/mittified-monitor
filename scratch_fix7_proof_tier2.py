"""FIX 7 genuine tier-2 proof: gates writes clusters.jsonl, but this run
deletes it BEFORE scoring, so only the gated_stories.jsonl fallback can
resolve lead -> packets. Scratch only — never data_live.
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "src"))
sys.path.insert(0, str(HERE / "slices"))

from mittified_monitor.core.models import AssetPacket, Lead, from_dict
from mittified_monitor.core.store import JsonlStore
from s07_gates.gates import run_gates_stage
from s08_scoring.scoring import (
    _packets_for_lead,
    _resolve_lead_packets,
    run_scoring_stage,
)
from s08_scoring.evidence import evidence_counts

BASE = str(HERE / "scratch_fix7")

print("== gates stage ==")
print(json.dumps(run_gates_stage(base=BASE), indent=2))
os.remove(Path(BASE) / "clusters.jsonl")
assert not (Path(BASE) / "clusters.jsonl").exists()
print("clusters.jsonl DELETED before scoring — tier 2 only")
print("== scoring stage (tier 2 only) ==")
res = run_scoring_stage(base=BASE)
print(json.dumps({k: v for k, v in res.items()
                  if k != "gemini_batch_files"}, indent=2))

latest = {}
for row in JsonlStore("leads", base=BASE).read_all():
    latest[row["lead_id"]] = row
admitted = {lid: r for lid, r in latest.items()
            if (r.get("status") or "") == "new" and not r.get("blocked_reason")}
packets_by_id = {
    r["packet_id"]: from_dict(AssetPacket, r)
    for r in JsonlStore("packets", base=BASE).read_all()
}
mapping = _resolve_lead_packets(BASE)
resolved = sum(
    1 for lid, row in admitted.items()
    if _packets_for_lead(from_dict(Lead, row), packets_by_id, mapping)
)
print(f"admitted leads resolving to non-empty packet lists: "
      f"{resolved}/{len(admitted)}")
print(f"leads_with_no_packets (stage): {res['leads_with_no_packets']}")

fw = next((r for r in admitted.values()
           if "fwice" in (r.get("title") or "").lower()), None)
assert fw is not None, "FWICE lead missing"
lead = from_dict(Lead, fw)
packets = _packets_for_lead(lead, packets_by_id, mapping)
print(f"FWICE lead: {fw['lead_id']} | packets: {len(packets)} | "
      f"score: {fw['score']} | snr: {fw['signal_to_noise']} | "
      f"evidence: {evidence_counts(packets)}")
no_pkt = 0
for jf in sorted((Path(BASE) / "gemini_batches").glob("gemini-transcription-*.json")):
    batch = json.loads(jf.read_text(encoding="utf-8"))
    no_pkt += sum(1 for it in batch.get("items", [])
                  if "No packets are attached to this lead" in it.get("text", ""))
print(f"gemini no_packets_attached items: {no_pkt}")
