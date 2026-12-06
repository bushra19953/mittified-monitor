# Slice s07_gates — Pillar 4 signal-to-noise + anti-prank gates (SOP 61–70)

## Files

| File | SOP | What it does |
|---|---|---|
| `normalize.py` | 62 | Roman-Urdu/Hindi/English variant folding before clustering |
| `clustering.py` | 61, 63, 64 | Entity+time clustering, duplicate collapse, earliest-receipt stamp |
| `gates.py` | 65, 66, 69, 70 | Four gates + registry + enforced entry points |
| `credibility.py` | 67 | Append-only staged-prank ledger, down-rank factors |
| `skepticism.py` | 68 | Comment-skepticism weighting vs view spikes |
| `tests/` | — | 75 pytest tests, fixtures only (fictional handles, `example.test`) |

Run: `python -m pytest slices/s07_gates -q` from the project root.
75 passed (2026-12-06, Python 3.12, pytest 9.2.0).

## Gate inventory (enforced on every entry point)

| Gate | Blocks | Reads | Entry points |
|---|---|---|---|
| `quarantine_gate` | rumor with no primary video/screenshot/news report | `has_primary_receipt`, `receipt_kinds` | `admit_lead`, `admit_cluster`, `greenlit_feed` |
| `khabri_gap_gate` | story Khabri 2.0 already published, no gap | `khabri_published`, `gap` | all three |
| `corroboration_gate` | unverified high-stakes self-claim (arrest/boycott/breakup) | `claim_kind`, `self_claim_only`, `corroboration` | all three |
| `single_clip_gate` | isolated single-clip outrage, no spillover | `packet_count`, `platform_count`, `spillover` | all three |

`run_all_gates` iterates `GATES` in registry order; first failure wins and
returns a named `blocked_reason`. There is no `force`/`skip`/`bypass`
parameter anywhere — verified by test. `greenlit_feed` is fail-closed:
a lead with no gate context is excluded, never admitted.

## Real vs stubbed

- **Real:** normalization, union-find clustering, transcript-overlap dedupe,
  receipt stamping, all four gates, credibility ledger (JSONL-backed),
  skepticism weighting, gate-enforcement tests.
- **Human-side input, by design (SOP engine split):** `GapFindings`
  (task 65) and claim/corroboration details (task 66) arrive from the
  Gemini Web batch — a human reads the <= 5-item export in Gemini Web
  and the findings are entered. This code never calls any AI API.
- **Derived where possible, supplied where not:** `context_from_packets`
  derives packet/platform counts, multi-creator spillover, deleted-upload
  spillover, and receipt kinds from packets. Sponsor/legal spillover and
  claim details cannot be derived from packets and must be passed in;
  when absent they are treated as not present, never guessed.

## SOP items that cannot be built exactly as written

- **62 — closed 2026-12-06 (transliteration built).** `normalize.py`
  now converts Urdu-script and Devanagari tokens to Roman before the
  variant fold: a whole-token word map for the known vocabulary
  (ثبوت -> suboot, چاہیے -> chahiye, فیک -> fake, ...) plus
  character-level maps as fallback, and `_` is a separator so
  handle-style and display-style names merge. Remaining boundary: the
  character maps are approximate for words outside the known
  vocabulary (Urdu script does not write short vowels; Devanagari
  conjuncts beyond the table fall back to base consonants). Libraries
  evaluated and rejected: indic-transliteration (no Urdu scheme;
  Devanagari output needs the same fold anyway) and transliterate (no
  Urdu/Hindi pack).
- **63 — transcript overlap needs captured text.** Overlap is token
  Jaccard on the text the sweep captured (titles/captions/transcripts
  when present). A re-upload with no captured text scores 0 and will
  not collapse. True audio transcription is task 78 (s08 slice).
- **65 — the gap is found by Gemini Web, not by code.** The gate is
  fully implemented; the *finding* of an unanswered comment gap is a
  human-side Gemini Web step per the SOP's engine split, fed in as
  `GapFindings`.
- **66 — self-claim vs corroboration is a reading judgment.** The code
  cannot tell from a packet alone whether a claim is the creator's own
  vlog claim or what corroborates it; those are inputs.
- **69 — sponsor/legal spillover is not derivable from packets.**
  Deleted-upload and multi-creator signals are derived; sponsor and
  legal action must be supplied.
- **70 — screenshot receipts depend on upstream tagging.** A screenshot
  counts only when capture sets `metrics.has_screenshot`; a screenshot
  saved as a plain post without that flag is not recognised as a receipt.
- **61 — time window is a chosen default (72h).** The SOP says "time
  proximity" without a number; the window is a parameter, default 72h.
