# Pillar 4 verification — SOP tasks 61–80

**Scope:** tasks 61–80 (Pillar 4: Signal-to-Noise, Anti-Prank & 1D Clip Readiness),
implemented in `slices/s07_gates/` (tasks 61–70) and `slices/s08_scoring/`
(tasks 71–80). Verified 2026-12-06 by independent testing — **not** by trusting
the build agents' claims.

**Method (per task):** (1) quote the SOP requirement; (2) cite implementing code
(file:line); (3) prove it by running the slice's own tests **and** an independent
live probe against the real modules (fixtures only — fictional handles,
`example.test` URLs, no network calls to real platforms, no real handles/phones);
(4) verdict. READ-ONLY verification: no source file was modified.

**Commands run (project venv, each slice in its own process):**

| Command | Result |
|---|---|
| `.venv/bin/python -m pytest slices/s07_gates -q` | **75 passed** |
| `.venv/bin/python -m pytest slices/s08_scoring -q` | **71 passed** |
| `.venv/bin/python /tmp/p4_probe_s07.py` (my probe, tasks 61–70 + no-bypass) | **72 checks, 0 failures** — saved as `p4_probe_s07.py` / `probe_s07_out.txt` |
| `.venv/bin/python /tmp/p4_probe_s08.py` (my probe, tasks 71–80, incl. a real ffmpeg trim) | **68 checks, 0 failures** — saved as `p4_probe_s08.py` / `probe_s08_out.txt` |

**Counts: TICK 16 · PARTIAL 4 · FAIL 0 · NOT-PROVABLE-HERE 0**
PARTIAL: 62, 74, 76, 79. No task failed outright; nothing in this range needs
Zubair's Windows machine, real platform data, or the missing corpus to judge —
the gaps found are all in code that runs here.

## Verdict table

| Task | SOP requirement (exact) | Verdict | Evidence — code (file:line) + proof I ran |
|---|---|---|---|
| 61 | "Group incoming posts, transcripts, and headlines into event clusters by shared entity co-occurrence and time proximity rather than brittle keyword lists." | **TICK** | `s07_gates/clustering.py:80` `cluster_packets` (union-find; `DEFAULT_TIME_WINDOW_HOURS = 72` at :28, `DEFAULT_MIN_SHARED_ENTITIES = 1` at :29). Probe: shared-entity packets 1h apart → 1 cluster; shared keyword but no shared entity → split; same entity 73h apart → split; exactly-72h boundary → clusters; entity-less packet → singleton. Suite: `test_shared_entity_within_window_clusters`, `test_no_shared_entity_never_clusters`, `test_same_entity_far_apart_in_time_stays_split`, `test_time_window_boundary` — all pass. Note: 72h is a chosen parameter (SOP gives no number); entity extraction is upstream (`metrics["entities"]` or a vocab, `clustering.py:54`). |
| 62 | "Normalize Roman-Urdu, Hindi, and English spelling variants before clustering so staggered spellings of the same creator or slang merge into one thread." | **PARTIAL** | `s07_gates/normalize.py:101` `normalize_text`, `:117` `normalize_entity`, 29-entry `VARIANT_MAP`. Probe: `saboot`/`suboot`, `kia`/`kya`, `yaaaar`→`yaar` fold; `normalize_entity("Ducky Bhai Official") == "duckybhai"`. Suite: `test_variant_spellings_fold_to_canonical`, `test_normalize_entity_merges_spellings` — pass. **Gap:** Urdu-script/Devanagari text is NOT transliterated (documented in the module docstring) — probe confirmed `normalize_text("ثبوت چاہیے")` contains no `suboot`, so script twins never merge. Also `_` is not treated as a separator: `normalize_entity("creator_alpha") == "creator_alpha"` ≠ `"creatoralpha"`, so handle-style and display-style names never merge. See gap section. |
| 63 | "Collapse duplicate re-uploads, clip channels, and reaction mirrors into their single origin cluster by matching transcript overlap and timestamps." | **TICK** | `s07_gates/clustering.py:154` `collapse_duplicates` (overlap threshold 0.6, `:30`; earliest packet is always the origin). Probe: identical-text re-upload → `duplicate_of` maps it to the earliest origin, shuffled input order; low-overlap packet stays a separate anchor; empty list → blank origin. Suite: `test_collapse_duplicates_keeps_earliest_origin`, `test_transcript_overlap` — pass. Note: overlap needs captured text — a re-upload with no text scores 0 and will not collapse. |
| 64 | "Stamp every merged story packet with the earliest primary receipt so copycat reaction channels never masquerade as fresh news." | **TICK** | `s07_gates/clustering.py:212` `apply_receipt_stamp`, `:188` `earliest_receipt` (runs dedupe first so the stamp points at the origin). Probe: lead stamped with the origin packet's timestamp + URL even when a later mirror packet is in the list. Suite: `test_earliest_receipt_picks_origin_not_mirror`, `test_apply_receipt_stamp_sets_lead_fields` — pass. |
| 65 | "Drop any story Khabri 2.0 already published unless Gemini Web finds an unanswered comment gap ("proof?", "full clip?", "biased"), a missing primary receipt, or an upstream origin they skipped." | **TICK** | `s07_gates/gates.py:117` `khabri_gap_gate`, `GapFindings` at `:67`. Probe ran all four branches: published + no gap → BLOCKED with `khabri_already_published_no_gap`; published + `unanswered_comment_gap` (phrases `["proof?", "biased"]`) → PASS; published + `missing_primary_receipt` → PASS; published + `skipped_upstream_origin` → PASS; not published → PASS; `admit_lead` applies the named refusal to the lead. Suite: `test_khabri_published_no_gap_blocked_with_named_reason`, all three `*_gap_passes` tests — pass. **Dependency (not a gap in the gate):** `khabri_published` and `GapFindings` have no producer anywhere in code (grep confirms) — they are operator/Gemini-Web inputs, per the SOP engine split. The gate enforces; it cannot itself find a gap. |
| 66 | "Gate every lead on external corroboration: a creator claiming arrest, boycott, or breakup in their own vlog stays unverified until witnesses, news/FIRs, or third-party receipts confirm stakes." | **TICK** | `s07_gates/gates.py:147` `corroboration_gate` (`HIGH_STAKES_CLAIMS` at `:59`, `CORROBORATION_KINDS` at `:60`). Probe: arrest/boycott/breakup self-claim with no corroboration → BLOCKED `unverified_self_claim_needs_corroboration`; each of witness/news/fir/third_party_receipt → PASS; unknown kind (`"rumor"`) does NOT count → BLOCKED; non-stakes claim → PASS; third-party claim (`self_claim_only=False`) → PASS. Suite: `test_self_claim_arrest_without_corroboration_blocked`, `test_self_claim_with_witness_fir_or_receipt_passes`, `test_unknown_corroboration_kind_does_not_count` — pass. Dependency: claim classification (`claim_kind`, `self_claim_only`) is an input, not derived by code. |
| 67 | "Maintain an auto-learning credibility ledger that down-ranks repeat staged-prank offenders whose past emergencies ended in thumbnail reveals, music drops, or promos." | **TICK** | `s07_gates/credibility.py:35` `CredibilityLedger` (append-only JSONL `credibility_ledger`, `STAGED_ENDINGS` at `:28`). Probe (tmp dir): fresh entity factor 1.0; 1 staged prank → 0.5; 2 staged → 0.25; genuine outcome buys back one halving → 0.5; 7+ net staged → floor 0.10 (never zeroed); `is_repeat_offender` at threshold 2; `apply_to_score` uses the worst offender (10.0 → 1.0); invalid outcome raises `ValueError`; a second ledger instance on the same dir reads the same counts (JSONL persistence). Suite: 10 credibility tests — pass. |
| 68 | "Weight comment skepticism against raw view spikes; high views paired with dominant audience pushback ("fake", "scripted") signal manufactured bait." | **TICK** | `s07_gates/skepticism.py:61` `analyze_comments` (weight `1 − skepticism_share`, floor 0.10; `manufactured_bait` = views ≥ 100k AND share ≥ 0.5). Probe: 8/10 skeptical comments + 200k views → bait `True`, share 0.8, weight 0.2; same comments at 10k views → bait `False`, weight still 0.2; no skepticism → weight 1.0; proof demands counted separately (share 0.75); empty comments → neutral. Suite: 8 skepticism tests — pass. |
| 69 | "Filter out isolated single-clip outrage unless it triggers measurable spillover such as deleted uploads, sponsor/legal action, or multi-creator responses." | **TICK** | `s07_gates/gates.py:173` `single_clip_gate` (`SPILLOVER_SIGNALS` at `:62`). Probe: 1 packet / 1 platform / no spillover → BLOCKED `isolated_single_clip_no_spillover`; each of `deleted_upload`, `sponsor_action`, `legal_action`, `multi_creator_response` → PASS; multi-packet or multi-platform → PASS. Suite: `test_isolated_single_clip_blocked`, `test_single_clip_with_spillover_passes`, `test_multi_packet_or_multi_platform_passes` — pass. Note: `context_from_packets` (`gates.py:263`) derives multi-creator + deleted-upload spillover from packets; sponsor/legal spillover must be passed explicitly, never guessed. |
| 70 | "Quarantine unverified rumors lacking a primary video, screenshot, or news report from the greenlit feed so zero time goes into chasing dead leads." | **TICK** | `s07_gates/gates.py:105` `quarantine_gate`, `:342` `greenlit_feed`. Probe: no receipt → BLOCKED `no_primary_receipt_quarantine`; `admit_lead` sets `status='quarantined'` + named reason; `greenlit_feed` excludes a score-9.9 blocked lead while admitting a score-5.0 passing lead; lead with **no gate context at all is excluded fail-closed** with `no_gate_context_fail_closed`; `context_from_packets` derives receipt presence (clip+URL → `video`, news post → `news_report`, `has_screenshot` metric → `screenshot`; comment-only → none). Suite: `test_quarantine_no_receipt_blocked`, `test_greenlit_feed_excludes_blocked_despite_high_score`, `test_greenlit_feed_fail_closed_without_context` — pass. |
| 71 | "Score every candidate story by signal-to-noise ratio: verifiable primary receipts divided by speculative rumor volume." | **TICK** | `s08_scoring/scoring.py:87` `score_story` (`snr = receipts / max(rumors, 1)`), `:121` `apply_to_lead`. Probe: 3 receipts / 4 rumors → SNR 0.75; zero rumors → floor of 1 (SNR = receipts); `apply_to_lead` writes `lead.signal_to_noise` and `lead.score`; bands strong ≥1 / weak 0.5–1 / poor <0.5. Suite: `test_snr_is_receipts_over_rumors`, `test_snr_with_zero_rumors_uses_floor_of_one`, `test_apply_to_lead_writes_score_fields` — pass. |
| 72 | "Detect narrative phase transitions inside a cluster automatically (claim, response, counter-receipt, police/institutional action) so status is clear at a glance." | **TICK** | `s08_scoring/phases.py:69` `detect_phases` (forward-only, `PHASES` at `:30`). Probe: claim → reply from another creator → primary receipt after response → news/FIR packet yields the full ladder `["claim", "response", "counter-receipt", "institutional"]`; receipt *before* any response is NOT a counter-receipt; a later reply never drags the phase backwards; empty list → `claim`; `apply_to_cluster` stamps `cluster.phase`. Suite: 10 phase tests — pass. Note: detection is rule-based (packet order + creator + evidence flags + institutional markers); semantic judgment ("is this reply really a rebuttal?") is Gemini Web's job by design — documented in the module. |
| 73 | "Apply hysteresis thresholds to alerts (high bar to trigger, lower bar to clear) so borderline drama does not spam notifications." | **TICK** | `s08_scoring/hysteresis.py:53` `AlertHysteresis` (constructor refuses `trigger <= clear`). Probe (trigger 5, clear 2): 3.0 → idle; 5.0 → alerting; 4.0 → **holds** alerting; 1.0 → idle; re-trigger counts a second firing; state round-trips through `to_dict`/`from_dict`. Suite: 5 hysteresis tests — pass. |
| 74 | "Penalize isolated single-source TikTok noise unless corroborated by YouTube, Instagram, X, Facebook, or News/Police channels." | **PARTIAL** | `s08_scoring/scoring.py:87` `score_story` — TikTok-only sets are multiplied by `TIKTOK_SINGLE_SOURCE_FACTOR = 0.5` (`:17`), `CORROBORATING_PLATFORMS` at `:34`. Probe: TikTok-only clips → penalty applied, score halved (2.0 → 1.0); TikTok + genuinely corroborating YouTube packet → no penalty. **Gap (proven by probe):** the penalty fires only when `platforms == {"tiktok"}` exactly (`_is_tiktok_only`, `:84`). A TikTok clip plus **one rumor repost on X** escapes the penalty even though the X packet is mere rumor chatter, not corroboration — the code never checks that the second platform actually corroborates. Edge quirk: a TikTok packet self-marked `metrics.evidence="corroboration"` also defeats the penalty. Suite: `test_tiktok_only_penalised`, `test_tiktok_corroborated_elsewhere_not_penalised` — pass (they don't cover the rumor-second-platform case). |
| 75 | "Reward stories with active two-sided friction and rising curiosity gaps while downranking recycled PR stunts with zero new receipts." | **TICK** | `s08_scoring/scoring.py:87` `score_story` + `FrictionSignals` at `:40`. Probe: 1 active side → bonus 0; 3 sides + 0.8 curiosity gap → bonus 0.9 (0.5 side + 0.4 curiosity); bonus caps at 1.0; recycled PR stunt + 0 new receipts → ×0.4; same stunt + 2 new receipts → no penalty. Suite: `test_friction_bonus_needs_two_sides`, `test_friction_bonus_capped`, `test_pr_stunt_downranked_only_with_zero_new_receipts` — pass. Dependency: `FrictionSignals` are human/Gemini-Web observations, not derived by code. |
| 76 | "Fingerprint recurring feuds by entity pair and event window so a rejected or covered story stays muted unless genuinely new proof or a direct reply drops." | **PARTIAL** | `s08_scoring/feuds.py:52` `feud_fingerprint` (sha256 of sorted pair + 7-day window, first 16 hex), `:88` `FeudRegistry`. Probe: fingerprint is order-independent and stable within a window, changes in a new window; rejected/covered mute, watching does not; rumor does NOT reopen; new primary receipt with an unseen URL reopens; the same URL cannot reopen twice; direct reply from a pair member reopens; outsider reply does not; registry persists via JSONL reload. Suite: 11 feud tests — pass. **Gap (proven by probe):** no separator/variant normalization at the feud boundary — `_normalize_name` (`feuds.py:49`) only lowercases and collapses whitespace. `feud_fingerprint("Ducky Bhai", …)` ≠ `feud_fingerprint("ducky bhai official", …)`, and a direct reply from handle `creator_beta` does **not** reopen a feud registered under display entity `Creator Beta`. Muting/reopen correctness therefore depends on callers passing names in exactly the same style, which nothing enforces. See gap section. |
| 77 | "Deliver 1D survivors as a 1-screen Launch Card (1 hook line, 3 timestamped < 5s exhibits, and the Khabri 2.0 comment-gap angle) paired with verbatim Roman-Urdu/English text." | **TICK** | `s08_scoring/launch_card.py:67` `build_launch_card` (strict validation naming the faulty field), `:97` `pick_exhibits`. Probe: valid card built — 1 hook line, 3 exhibits each <5s, gap angle `"proof?"`, verbatim text preserved **exactly** (newlines + Roman-Urdu intact); 4 exhibits, a exactly-5.0s exhibit, zero exhibits, multi-line hook, empty gap angle, and empty verbatim are all refused with `ValueError`; `pick_exhibits` returns the 3 earliest primary receipts as 4.5s windows, `[]` with no receipts. Suite: 8 launch-card tests — pass. Notes: the builder allows 1–3 exhibits where the SOP says "3" (pragmatic — a survivor with 1 receipt cannot show 3); `pick_exhibits` starts windows at 0.0s, exact trim points being clip-prep's/human's job (documented). |
| 78 | "Ensure 1D transcription and Khabri 2.0 first-50-comment gap mining run in free Gemini Web (<= 5 items per batch, zero OCR, zero paid APIs)." | **TICK** | `s08_scoring/gemini_batch.py:91` `build_batches` (`MAX_BATCH_ITEMS = 5` at `:30`), `:80` `chunk_items`, `:112` `batch_to_markdown`, `:127` `write_batch`. Probe: 12 items → 3 batches of 5/5/2; chunk size 6 refused; comment-gap item caps at the first 50 comments; empty items and unknown kinds refused; markdown is paste-ready (item ids, source URLs, text); `write_batch` writes valid `.json` + `.md`; grep of the module confirms no network I/O (`urllib`/`requests`/`socket`/API keys absent) and no OCR engine. Suite: 9 gemini-batch tests — pass. The Gemini Web *reading* itself is human-side by design (no code can invoke Gemini Web) — not provable here, but the export half is fully proven. |
| 79 | "Strip platform clutter and dead silence from 1D evidence clips during handoff while preserving the untouched original for verification." | **PARTIAL** | `s08_scoring/clip_prep.py:86` `strip_clutter`, `:115` `plan_trim`, `:160` `apply_plan`. Probe with a **real ffmpeg 8.1.2 trim** (generated 10s test video, kept 0–3s + 6–10s, dropped clutter 3–5s and silence 5–6s): `strip_clutter` returns exactly the keep ranges; `apply_plan` → `status: done`, output exists, measured output duration 7.2s (7s kept, +0.2s keyframe rounding on `-c copy`), original sha256 identical before/after; `out_path == original` refused; all-clutter refused; no-ffmpeg path writes an exact `.cmd.txt` and produces no fake output. Suite: 9 clip-prep tests incl. a live ffmpeg trim — pass. **Gap (proven by code read + probe):** there is **no automatic detection** of clutter or silence anywhere — `ClipSegment` labels (`keep`/`clutter`/`silence`) must arrive pre-labeled from a human or Gemini Web. The module strips labeled segments; it cannot find them. |
| 80 | "Flag missing primary receipts explicitly as [MISSING_EVIDENCE] inside the lead packet instead of letting downstream scripting guess or extrapolate." | **TICK** | `s08_scoring/evidence.py:95` `flag_missing_evidence`, `:83` `missing_receipt_types`, `MISSING_EVIDENCE_PREFIX` at `:28`. Probe: rumor-only packet → all three flags (`primary_video`, `screenshot`, `news_report`); clip + screenshot + news → no missing types; flags dedupe against existing ones and keep them; evidence classification itself verified (clip+URL → `primary`, news post → `corroboration`, plain post → `rumor`, count snapshot → `ignored`). Suite: 10 evidence tests — pass. |

## No-bypass rule (verified independently)

- Grepped both slices for `force|skip|bypass|override|ignore_gate`: the only
  matches are docstrings/comments **stating** that no bypass exists — no such
  parameter exists in any function.
- `inspect.signature` on all 8 gate/entry functions (`admit_lead`,
  `admit_cluster`, `greenlit_feed`, `run_all_gates`, and the 4 gates):
  parameter sets contain no `force`/`skip`/`bypass`/`override`/`ignore`.
- `inspect.getsource` confirms `admit_lead`, `admit_cluster`, and
  `greenlit_feed` all call `run_all_gates`; the `GATES` registry
  (`gates.py:203`) is exactly the 4 gates and `GATE_INVENTORY` covers all 4.
- Suite: `test_no_bypass_parameter_on_any_gate_path`,
  `test_blocked_record_refused_on_every_entry_point_with_named_reason`,
  `test_high_score_never_overrides_a_gate`,
  `test_quarantine_refused_on_every_entry_point` — all pass.
- **Observation (not a failure):** `admit_cluster` (`gates.py:313`) returns its
  verdict without applying it to anything — enforcement depends on the caller
  reading the return value. Its docstring says so ("callers must act on it").
  `admit_lead` and `greenlit_feed` apply the verdict themselves, so the
  mutating paths are safe; only a future caller that ignores `admit_cluster`'s
  return could silently bypass.

## PARTIAL / gap detail

### 62 — Roman-Urdu normalization (PARTIAL)
1. **No Urdu-script/Devanagari transliteration.** `normalize_text` strips
   diacritics and folds Roman variants, but Urdu-script tokens pass through
   untouched (probe: `normalize_text("ثبوت چاہیے")` contains no `suboot`). A
   packet written in Urdu script and its Roman-Urdu twin never merge. The
   module documents this as out of scope (Gemini Web batch's job), but the SOP
   says "Roman-Urdu, Hindi, and English spelling variants" — Hindi in
   Devanagari is in the same boat. What would prove it fixed: a
   transliteration step (or Gemini-Web-supplied Roman form) feeding the
   normalizer, plus a probe showing a script twin merging.
2. **Underscore is not a separator.** `normalize_entity("creator_alpha")`
   returns `"creator_alpha"`, while `normalize_entity("Creator Alpha")`
   returns `"creatoralpha"` — handle-style and display-style names never
   merge. This also bites task 76 (below). Fix: strip/replace `_` in
   `normalize_entity` (and in `feuds._normalize_name`).

### 74 — TikTok noise penalty (PARTIAL)
The penalty condition is `platforms == {"tiktok"}` (`scoring.py:84`), not
"no corroborating platform". Probe-proven: TikTok clip + one X **rumor**
repost escapes the penalty (`tiktok_penalty_applied == False`) even though
the X packet corroborates nothing. Fix: penalize unless at least one packet
is classified `corroboration` (or a platform in `CORROBORATING_PLATFORMS`
contributes a non-rumor packet), rather than exempting on any second
platform. Minor edge quirk in the same area: a TikTok packet self-marked
`metrics.evidence="corroboration"` also defeats the penalty.

### 76 — Feud fingerprints (PARTIAL)
Root cause is the same missing normalization as task 62, at the feud
boundary (`feuds.py:49` `_normalize_name` only lowercases + collapses
whitespace):
- `feud_fingerprint("Ducky Bhai", …)` ≠ `feud_fingerprint("ducky bhai official", …)`
  — spelling variants of the same pair are different feuds.
- A direct reply from handle `creator_beta` does **not** reopen a feud
  registered under display entity `Creator Beta` (probe-proven) — the SOP's
  "direct reply drops" reopen path silently misses when the reply arrives
  under a handle-style name.
Everything else about task 76 works (fingerprint stability, muting,
new-receipt reopen, same-URL guard, outsider rejection, JSONL persistence).
Fix: canonicalize pair names through `s07_gates.normalize.normalize_entity`
(or an underscore-tolerant normalizer) in both `feud_fingerprint` and
`new_proof_warrants_reopen`.

### 79 — Clip prep (PARTIAL)
- **No automatic clutter/silence detection.** `ClipSegment` labels must be
  supplied by the caller; grep confirms no `silencedetect`/`librosa`/any
  detection code in `clip_prep.py`. The module strips labeled segments
  correctly (proven live), but nothing in the system *finds* the clutter or
  silence to strip. What would prove it fixed: a silence/clutter detector
  (ffmpeg `silencedetect`, or Gemini-Web-supplied segment labels consumed by
  a documented step) feeding `plan_trim`.
- The trim itself is honest and proven: real ffmpeg run, 7.2s output for 7s
  kept, original sha256 unchanged, `-c copy` keyframe rounding disclosed in
  the module docstring (not hidden).

## Dependencies noted (not verdict drivers)

These are inputs the SOP's own engine split assigns to Gemini Web / the human
operator; the code enforces on them correctly, but nothing in code produces them:
- Task 65: `khabri_published` + `GapFindings` (no producer in code — grep verified).
- Task 66: `claim_kind` / `self_claim_only` / `corroboration` classification.
- Task 69: sponsor/legal spillover (only multi-creator + deleted-upload are derived).
- Task 72: semantic rebuttal judgment (rule-based detection only, by design).
- Task 75: `FrictionSignals` observations.
- Task 78: the actual Gemini Web reading (export is proven; the reading is human-side).

## Files produced by this verification

- `verification/p4_tasks_61-80.md` (this report)
- `verification/p4_probe_s07.py` + `verification/probe_s07_out.txt` (72 checks, 0 failures)
- `verification/p4_probe_s08.py` + `verification/probe_s08_out.txt` (68 checks, 0 failures)
