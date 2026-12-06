"""P5 verification probes (tasks 81-100). Fixtures only, no network.
Run with the project venv from ~/workspace/mittified_monitor.
Writes nothing outside temp dirs. Prints PASS/FAIL per check.
"""
import json, os, sys, tempfile
from datetime import datetime, timedelta, timezone

ROOT = os.path.expanduser("~/workspace/mittified_monitor")
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.join(ROOT, "slices"))

from mittified_monitor.core.models import (AssetPacket, Cluster, Lead,
                                           TriageDecision, to_dict)
from mittified_monitor.core.store import JsonlStore

fails, passes = [], []
def check(name, cond, detail=""):
    (passes if cond else fails).append(name)
    print(("PASS " if cond else "FAIL ") + name + (f" :: {detail}" if detail else ""))

NOW = datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)
def ts(dt): return dt.isoformat(timespec="seconds")
def mklead(lid, score=50.0, temp="outrage", plats=("youtube", "x"),
           created=NOW - timedelta(hours=5), receipt=NOW - timedelta(hours=5),
           status="new", blocked="", snr=2.0, missing=None):
    return Lead(lead_id=lid, title=f"Story {lid}", entities=["creator_alpha", "creator_beta"],
                platforms=list(plats), earliest_receipt_at=ts(receipt),
                earliest_receipt_url=f"https://example.invalid/{lid}",
                score=score, signal_to_noise=snr, temperature=temp,
                status=status, blocked_reason=blocked,
                missing_evidence=missing or [], created_at=ts(created))

def write_leads(base, leads):
    s = JsonlStore("leads", base=base)
    for l in leads: s.append(to_dict(l))

# ---------- 81/82 queue + flash ----------
from s09_triage.queue import (build_morning_queue, detect_flash, load_velocity_readings,
                              SHORTLIST_SIZE, REVIEW_BUDGET_SECONDS)
from s09_triage.queue import VelocityReading
tmp = tempfile.mkdtemp(prefix="p5q_")
leads = [mklead(f"L{i}", score=90 - i * 5) for i in range(7)]
write_leads(tmp, leads)
vr = [
    VelocityReading("L0", "youtube", 3500, 1000, 60, ts(NOW - timedelta(minutes=30))),
    VelocityReading("L0", "x", 4000, 1000, 45, ts(NOW - timedelta(minutes=20))),
    VelocityReading("L1", "youtube", 9000, 1000, 60, ts(NOW - timedelta(minutes=10))),  # 1 surface only
    VelocityReading("L2", "youtube", 3200, 1000, 60, ts(NOW - timedelta(hours=3))),     # stale
    VelocityReading("L2", "x", 3100, 1000, 60, ts(NOW - timedelta(hours=3))),
    VelocityReading("L3", "youtube", 2990, 1000, 60, ts(NOW - timedelta(minutes=10))),  # 2.99x
    VelocityReading("L3", "x", 3100, 1000, 60, ts(NOW - timedelta(minutes=10))),
]
s = JsonlStore("velocity", base=tmp)
for r in vr: s.append({"lead_id": r.lead_id, "surface": r.surface, "views_per_hour": r.views_per_hour,
                       "baseline_rate": r.baseline_rate, "window_minutes": r.window_minutes,
                       "measured_at": r.measured_at})
q = build_morning_queue(base=tmp, now=NOW)
check("81 queue: 5-lead shortlist sorted by score desc",
      [l.lead_id for l in q.shortlist] == ["L0", "L1", "L2", "L3", "L4"],
      f"got {[l.lead_id for l in q.shortlist]}")
check("82 flash fires on >=3x on 2 surfaces in <=2h", q.flash is not None and q.flash.lead_id == "L0",
      f"flash={q.flash.lead_id if q.flash else None} reason={q.flash_reason}")
check("82 flash reason names surfaces/velocity", "youtube" in q.flash_reason and "x" in q.flash_reason,
      q.flash_reason)
check("82 review budget <= 180s", q.estimated_review_seconds <= REVIEW_BUDGET_SECONDS and q.review_budget_ok,
      f"{q.estimated_review_seconds}s")
q2 = build_morning_queue(base=tmp, now=NOW)
check("82 max 1 flash/day: second build same day has no flash", q2.flash is None,
      q2.flash_reason)
# boundary: exactly 3.0x on 2 surfaces, window exactly 120 min
tmp2 = tempfile.mkdtemp(prefix="p5q2_")
write_leads(tmp2, [mklead("B0")])
s2 = JsonlStore("velocity", base=tmp2)
for surf in ("youtube", "tiktok"):
    s2.append({"lead_id": "B0", "surface": surf, "views_per_hour": 3000, "baseline_rate": 1000,
               "window_minutes": 120, "measured_at": ts(NOW - timedelta(minutes=120))})
qb = build_morning_queue(base=tmp2, now=NOW)
check("82 boundary: exactly 3.0x / 120min / 2 surfaces fires", qb.flash is not None and qb.flash.lead_id == "B0",
      qb.flash_reason)
# empty data dir
tmp3 = tempfile.mkdtemp(prefix="p5q3_")
qe = build_morning_queue(base=tmp3, now=NOW)
check("81 empty data dir: queue builds, empty shortlist, no flash",
      qe.shortlist == [] and qe.flash is None, qe.flash_reason)

# ---------- 83/84 decide + autosave ----------
from s09_triage.decisions import decide, decided_action, read_triage_state
tmpd = tempfile.mkdtemp(prefix="p5d_")
d = decide(tmpd, "L0", "cover")
check("83 decide returns cover decision", d.action == "cover" and d.lead_id == "L0")
state_path = os.path.join(tmpd, "triage_state.json")
check("84 triage_state.json exists on disk after 1 click", os.path.exists(state_path))
with open(state_path) as f: st = json.load(f)
check("84 state file holds the click", st.get("L0", {}).get("action") == "cover", json.dumps(st))
dec_path = os.path.join(tmpd, "decisions.jsonl")
check("84 decisions.jsonl audit row written", os.path.exists(dec_path) and "cover" in open(dec_path).read())
check("84 decided_action reads back", decided_action(tmpd, "L0") == "cover")
decide(tmpd, "L0", "kill")
check("84 second click overwrites state", decided_action(tmpd, "L0") == "kill")
# queue excludes decided lead
write_leads(tmpd, [mklead("L0"), mklead("L1", score=10)])
qd = build_morning_queue(base=tmpd, now=NOW)
check("83/84 decided lead excluded from rebuilt queue",
      all(l.lead_id != "L0" for l in qd.shortlist), [l.lead_id for l in qd.shortlist])
# corrupt state fails safe
open(state_path, "w").write("{not json")
check("84 corrupt state reads as empty, never blocks", read_triage_state(tmpd) == {})
try:
    decide(tmpd, "L9", "bogus"); check("83 unknown action raises", False)
except ValueError: check("83 unknown action raises", True)

# ---------- 85/86 cards ----------
from s09_triage.cards import reality_check, package_lead, MAX_LINE_CHARS, MAX_CARD_CHARS
long_lead = Lead(lead_id="C0", title="x", entities=["creator_alpha_with_a_very_long_name"] * 3,
                 platforms=["youtube", "instagram", "x", "facebook", "tiktok", "news"],
                 earliest_receipt_at=ts(NOW), earliest_receipt_url="https://example.invalid/" + "r" * 200,
                 score=88, signal_to_noise=3.5, temperature="outrage", created_at=ts(NOW))
l1, l2, l3 = reality_check(long_lead)
check("85 three lines, each <=140 chars", all(len(x) <= MAX_LINE_CHARS for x in (l1, l2, l3)),
      f"lens={[len(l1), len(l2), len(l3)]}")
check("85 card total <=400 chars", len(l1) + len(l2) + len(l3) <= MAX_CARD_CHARS,
      str(len(l1) + len(l2) + len(l3)))
check("85 line1 names who, line2 names receipt", "creator_alpha" in l1 and "Receipt" in l2, f"{l1} || {l2}")
check("85 missing receipt flagged, never guessed",
      "[MISSING_EVIDENCE]" in reality_check(Lead(lead_id="C9", title="t", entities=["creator_alpha"]))[1])
pkts = [
    AssetPacket("p1", "https://example.invalid/c1", ts(NOW - timedelta(hours=4)), "creator_alpha", "youtube", "clip", text="creator_alpha vs creator_beta"),
    AssetPacket("p2", "https://example.invalid/c2", ts(NOW - timedelta(hours=2)), "creator_alpha", "youtube", "clip", text="creator_alpha again"),
    AssetPacket("p3", "https://example.invalid/c3", ts(NOW - timedelta(hours=1)), "creator_beta", "x", "comment_thread", text="heated", metrics={"heat": 9.5}),
    AssetPacket("p4", "https://example.invalid/c4", ts(NOW - timedelta(minutes=30)), "creator_beta", "x", "comment_thread", text="hotter", metrics={"heat": 42.0}),
    AssetPacket("p5", "https://example.invalid/c5", ts(NOW - timedelta(hours=3)), "creator_alpha", "news", "post", text="creator_alpha news"),
]
pkg = package_lead(mklead("C0"), pkts)
check("86 primary = earliest clip/post", pkg.primary is not None and pkg.primary.packet_id == "p1",
      pkg.primary.packet_id if pkg.primary else None)
check("86 comments ranked by heat desc", [c.packet_id for c in pkg.comments] == ["p4", "p3"],
      [c.packet_id for c in pkg.comments])
check("86 prior mentions present, primary excluded", "p1" not in [p.packet_id for p in pkg.prior_mentions]
      and len(pkg.prior_mentions) > 0, [p.packet_id for p in pkg.prior_mentions])

# ---------- 87 feud context ----------
from s09_triage.context import feud_context
lead87 = mklead("F0")
cl = [Cluster("cl1", ["p1"], ["creator_alpha"], "response", ts(NOW - timedelta(days=2))),
      Cluster("cl2", ["p2"], ["creator_alpha"], "claim", ts(NOW - timedelta(days=5)))]
cov = [Lead(lead_id="OLD1", title="old", entities=["creator_alpha", "creator_beta"], status="covered",
            created_at=ts(NOW - timedelta(days=9)))]
ctx = feud_context(lead87, cl, cov)
check("87 advanced feud -> escalation", ctx.verdict == "escalation", ctx.verdict)
check("87 prior coverage listed", len(ctx.prior_coverage) == 1 and ctx.prior_coverage[0]["lead_id"] == "OLD1")
ctx2 = feud_context(lead87, [Cluster("cl2", ["p2"], ["creator_alpha"], "claim", ts(NOW - timedelta(days=5)))], cov)
check("87 same entities covered, no advance -> recycled", ctx2.verdict == "recycled", ctx2.verdict)
ctx3 = feud_context(lead87, [], [])
check("87 no history -> new", ctx3.verdict == "new" and ctx3.prior_feuds == [] and ctx3.prior_coverage == [])

# ---------- 88/89 previews ----------
from s09_triage.previews import build_preview, Preloader
import time as _t
tmpp = tempfile.mkdtemp(prefix="p5p_")
os.makedirs(os.path.join(tmpp, "previews"))
png_path = os.path.join(tmpp, "previews", "P0.png")
# minimal 1x1 PNG
open(png_path, "wb").write(bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000a49444154789c6360000000020001e221bc330000000049454e44ae426082"))
lead88 = mklead("P0")
prim = AssetPacket("pp", "https://example.invalid/pp", ts(NOW), "creator_alpha", "youtube", "clip", text="clip text here")
pv = build_preview(lead88, prim, base=tmpp)
check("88 cached still renders inline (kind=image, ready)", pv.kind == "image" and pv.ready and pv.local_path == png_path,
      f"{pv.kind} {pv.ready}")
pv2 = build_preview(lead88, prim, base=tempfile.mkdtemp(prefix="p5p2_"))
check("88 no local asset -> text excerpt kind=post with note", pv2.kind == "post" and pv2.ready and "no local clip" in pv2.note, pv2.note)
pv3 = build_preview(lead88, None, base=tempfile.mkdtemp(prefix="p5p3_"))
check("88 nothing captured -> kind=none, [MISSING_EVIDENCE]", pv3.kind == "none" and not pv3.ready
      and "[MISSING_EVIDENCE]" in pv3.note)
pre = Preloader(base=tmpp)
pre.prefetch(lead88, prim)
for _ in range(50):
    if lead88.lead_id in pre._cache: break
    _t.sleep(0.05)
check("89 background prefetch lands in cache", lead88.lead_id in pre._cache)
got = pre.get(lead88, prim)
check("89 get returns prefetched preview", got.kind == "image" and got.ready)
pre.stop()

# ---------- 90 expiry ----------
from s09_triage.expiry import is_expired, expired_leads
old = mklead("E0", created=NOW - timedelta(hours=49))
new = mklead("E1", created=NOW - timedelta(hours=10))
unknown = Lead(lead_id="E2", title="t", entities=["creator_alpha"], created_at="")
fresh_pkt = AssetPacket("fp", "https://example.invalid/fp", ts(NOW - timedelta(hours=1)), "creator_alpha", "youtube", "post", text="creator_alpha twist")
check("90 49h flat -> expired", is_expired(old, [], set(), NOW))
check("90 fresh twist revives", not is_expired(old, [fresh_pkt], set(), NOW))
check("90 young lead not expired", not is_expired(new, [], set(), NOW))
check("90 unknown created_at never expires", not is_expired(unknown, [], set(), NOW))
check("90 decided lead is not 'expired'", not is_expired(old, [], {"E0"}, NOW))
check("90 expired_leads lists only E0", expired_leads([old, new, unknown], [], set(), NOW) == ["E0"])

# ---------- 91/92 badges + shortlist ----------
from s10_learning.badges import priority_badge, badge_level
from s10_learning.shortlist import build_shortlist, is_ready_to_cut
check("91 1 surface -> no badge", priority_badge(mklead("B1", plats=("youtube",))) == "")
check("91 2 surfaces -> PRIORITY", priority_badge(mklead("B2", plats=("youtube", "x"))) == "PRIORITY")
check("91 3+ surfaces -> MULTI-SURFACE", priority_badge(mklead("B3", plats=("youtube", "x", "tiktok"))) == "PRIORITY · MULTI-SURFACE")
check("91 non-core platform ignored", badge_level(mklead("B4", plats=("youtube", "podcast"))) == 0)
ready = mklead("S0", score=80, snr=2.0)
blocked = mklead("S1", blocked="khabri gap")
no_receipt = Lead(lead_id="S2", title="t", entities=["creator_alpha"], score=80, signal_to_noise=2.0)
low_snr = mklead("S3", score=80, snr=0.5)
sl, ex = build_shortlist([ready, blocked, no_receipt, low_snr] + [mklead(f"S{i}", score=70 - i) for i in range(4, 16)])
check("92 only ready-to-cut lead shortlisted", [l.lead_id for l in sl] == ["S0"] or all(is_ready_to_cut(l) for l in sl),
      [l.lead_id for l in sl])
check("92 cap 10 enforced", len(sl) <= 10, str(len(sl)))
check("92 every exclusion names a reason", all(r for _, r in ex) and any("blocked" in r for _, r in ex),
      str(ex[:4]))

# ---------- 93 learning ----------
from s10_learning.learning import Weights
tmpw = tempfile.mkdtemp(prefix="p5w_")
w = Weights(path=os.path.join(tmpw, "weights.json"))
ch = w.apply_decision(mklead("W0", plats=("youtube", "x")), TriageDecision("d1", "W0", "cover"))
check("93 cover lifts platform/entity features x1.10", ch.get("platform:youtube") == (1.0, 1.1), str(ch))
check("93 weights persisted to weights.json on disk", os.path.exists(os.path.join(tmpw, "weights.json")))
w2 = Weights(path=os.path.join(tmpw, "weights.json"))
check("93 reloaded weights keep the lift", abs(w2.get("platform:youtube") - 1.1) < 1e-9, str(w2.get("platform:youtube")))
ch2 = w.apply_decision(mklead("W0", plats=("youtube", "x")), TriageDecision("d2", "W0", "kill"))
check("93 kill drops features x0.90", abs(ch2["platform:youtube"][1] - 0.99) < 1e-9, str(ch2["platform:youtube"]))
adj = w.adjusted_score(mklead("W0", score=100, plats=("youtube",)))
check("93 adjusted_score reflects learned weights", adj != 100.0, f"adjusted={adj}")

# ---------- 94 performance ----------
from s10_learning.performance import VideoPerformance, verdict, apply_performance
w94 = Weights(path=os.path.join(tempfile.mkdtemp(prefix="p5p94_"), "weights.json"))
hit = VideoPerformance("v1", "L1", "creator_alpha", "youtube", views_48h=9000, views_7d=12000, baseline_median_views=10000)
flop = VideoPerformance("v2", "L2", "creator_beta", "youtube", views_48h=3000, views_7d=4000, baseline_median_views=10000)
early = VideoPerformance("v3", "L3", "creator_alpha", "youtube", views_48h=4000, views_7d=None, baseline_median_views=10000)
pend = VideoPerformance("v4", "L4", "creator_alpha", "youtube", views_48h=9000, views_7d=None, baseline_median_views=10000)
check("94 hit/flop/early-warning/pending verdicts",
      verdict(hit) == "hit" and verdict(flop) == "flop" and verdict(early) == "early-flop-warning" and verdict(pend) == "pending",
      f"{verdict(hit)}/{verdict(flop)}/{verdict(early)}/{verdict(pend)}")
res = apply_performance(w94, flop)
check("94 flop drops platform+creator weights x0.85",
      res["verdict"] == "flop" and abs(res["changes"]["platform:youtube"][1] - 0.85) < 1e-9, str(res["changes"]))
res2 = apply_performance(w94, pend)
check("94 pending changes no weights", res2["changes"] == {})

# ---------- 95 race ----------
from s10_learning.race import RaceRecord, lead_minutes, win_loss, is_breakout, promote_first_surface
r_win = RaceRecord("st1", "Khabri 2.0", "2026-12-06T09:00:00+00:00", "2026-12-06T07:00:00+00:00",
                   mittified_views=15000, first_surface="youtube")
r_loss = RaceRecord("st2", "Soomro Says", "2026-12-06T07:00:00+00:00", "2026-12-06T07:30:00+00:00")
r_un = RaceRecord("st3", "Khabri 2.0", "", "2026-12-06T07:00:00+00:00")
r_pend = RaceRecord("st4", "Khabri 2.0", "2026-12-06T09:00:00+00:00", "")
check("95 lead_minutes +120 when we led 2h", lead_minutes(r_win) == 120.0, str(lead_minutes(r_win)))
check("95 lead_minutes -30 when competitor led", lead_minutes(r_loss) == -30.0, str(lead_minutes(r_loss)))
check("95 lead_minutes None when either ts missing", lead_minutes(r_un) is None and lead_minutes(r_pend) is None)
check("95 win/loss/uncontested/pending", win_loss(r_win) == "win" and win_loss(r_loss) == "loss"
      and win_loss(r_un) == "uncontested" and win_loss(r_pend) == "pending")
check("95 breakout at exactly 1.5x", is_breakout(r_win, 10000) is True and is_breakout(r_win, 10001) is False)
w95 = Weights(path=os.path.join(tempfile.mkdtemp(prefix="p5r_"), "weights.json"))
pr = promote_first_surface(w95, r_win)
check("95 win promotes first surface x1.10", pr.get("platform:youtube") == (1.0, 1.1), str(pr))
check("95 loss promotes nothing", promote_first_surface(w95, r_loss) == {})

# ---------- 96 gap mining ----------
from s10_learning.gap_mining import orphaned_demand, upload_gaps, build_gemini_batch, GapVideo
hits = orphaned_demand(["part 2 kab ayega?", "nice video", "please cover this topic", "video kab aayega bhai"])
check("96 orphaned-demand phrases hit (EN + Roman-Urdu)", len(hits) == 3, str(hits))
vids = [GapVideo("g1", "Khabri 2.0", "old", "2026-11-01T00:00:00+00:00"),
        GapVideo("g2", "Khabri 2.0", "recent", "2026-12-05T00:00:00+00:00"),
        GapVideo("g3", "Khabri 2.0", "followed", "2026-11-01T00:00:00+00:00", has_follow_up=True)]
gaps = upload_gaps(vids)
check("96 gap = old + no follow-up only", [g.video_id for g in gaps] == ["g1"], [g.video_id for g in gaps])
batches = build_gemini_batch(list(range(12)))
check("96 batches capped at <=5 items", all(len(b["items"]) <= 5 for b in batches) and len(batches) == 3,
      [len(b["items"]) for b in batches])
try:
    build_gemini_batch([1], batch_size=6); check("96 batch_size>5 raises", False)
except ValueError: check("96 batch_size>5 raises", True)

# ---------- 97 miss audit ----------
from s10_learning.miss_audit import PeerItem, audit_due, audit_misses, apply_miss_report
check("97 audit due: no last audit / 8 days ago / 3 days ago",
      audit_due("") and audit_due("2026-11-28T07:00:00+00:00", "2026-12-06T07:00:00+00:00")
      and not audit_due("2026-12-03T07:00:00+00:00", "2026-12-06T07:00:00+00:00"))
peers = [PeerItem("Khabri 2.0", "new star", ["creator_new"], ["naya slang"], "punjab"),
         PeerItem("Soomro Says", "same story", ["creator_alpha"], [], "")]
rep = audit_misses(["creator_alpha"], peers, ["creator_known"], ["old slang"])
check("97 miss = peer story with none of our entities", rep.missed_items == 1 and rep.missed_creators == ["creator_new"]
      and rep.missed_slang == ["naya slang"] and rep.missed_clusters == ["punjab"], str(rep))
tmpm = tempfile.mkdtemp(prefix="p5m_")
wm = Weights(path=os.path.join(tmpm, "weights.json"))
summ = apply_miss_report(wm, rep, candidate_store=JsonlStore("candidates", base=tmpm),
                         audit_store=JsonlStore("miss_audits", base=tmpm))
check("97 apply: slang boosted, creator to candidate pool, audit ledgered",
      summ["missed_creators"] == 1 and abs(wm.get("slang:naya slang") - 1.15) < 1e-9
      and os.path.exists(os.path.join(tmpm, "candidates.jsonl"))
      and os.path.exists(os.path.join(tmpm, "miss_audits.jsonl")), str(summ))

# ---------- 98 recalibration ----------
from s10_learning.recalibration import recalibrate
perfs = [VideoPerformance(f"v{i}", f"L{i}", "creator_alpha", "youtube", views_7d=int(10000 * r), baseline_median_views=10000)
         for i, r in enumerate([2.0, 2.2, 2.4, 2.6, 2.8])]
res = recalibrate(perfs, 1.5)
check("98 recalibrates from winning ratios (median 2.4 x 0.9 = 2.16)",
      res["changed"] and abs(res["threshold"] - 2.16) < 1e-9, str(res))
res2 = recalibrate(perfs[:2], 1.5)
check("98 <5 samples keeps threshold", not res2["changed"], str(res2))
res3 = recalibrate(perfs, 2.1)
check("98 sub-10% shift keeps threshold", not res3["changed"], str(res3))

# ---------- 99 judgment ----------
from s10_learning.judgment import audit_lead_card, is_judgment_only
full = {"who": "a", "receipt": "b", "why": "c", "primary_clip": "d", "top_comments": "e",
        "prior_mentions": "f", "actions": "g"}
check("99 complete card is judgment-only", is_judgment_only(full))
check("99 missing field flagged", audit_lead_card({k: v for k, v in full.items() if k != "receipt"}) == ["missing inline field: receipt"])
check("99 tab-hopping / copy-paste / scrolling flagged",
      len(audit_lead_card({**full, "requires_external_tabs": True, "requires_copy_paste": True,
                           "requires_manual_scroll": True})) == 3)

# ---------- 100 benchmarks ----------
from s10_learning.benchmarks import evaluate, load_fixture, run_benchmark
check("100 evaluate: perfect P/R/F1", evaluate(["a", "b"], {"a", "b"}) == {
    "true_positives": 2, "false_positives": 0, "false_negatives": 0,
    "precision": 1.0, "recall": 1.0, "f1": 1.0})
check("100 evaluate: empty prediction -> 0/0/0", evaluate([], {"a"})["f1"] == 0.0)
fix78 = load_fixture("benchmark_top78.json")
oracle = run_benchmark(lambda cid: 1.0 if cid in fix78["ground_truth_ids"] else 0.0, fix78, 0.5)
check("100 Top-78 oracle scorer: P=R=F1=1.0", oracle["f1"] == 1.0 and oracle["n_truth"] == 78, str(oracle))
fixr = load_fixture("rising_2023_2025.json")
weak = run_benchmark(lambda cid: 0.6 if cid in fixr["ground_truth_ids"][:5] else 0.4, fixr, 0.5)
print(f"    rising weak scorer: P={weak['precision']} R={weak['recall']} F1={weak['f1']} n_truth={weak['n_truth']} n_pred={weak['n_predicted']}")
check("100 rising fixture loads + weak scorer measured", weak["n_truth"] > 0 and weak["n_predicted"] == 5)
try:
    load_fixture("no_such.json"); check("100 missing fixture raises, never invents", False)
except FileNotFoundError: check("100 missing fixture raises, never invents", True)

print(f"\nTOTAL: {len(passes)} passed, {len(fails)} failed")
if fails:
    print("FAILED:", fails)
sys.exit(1 if fails else 0)
