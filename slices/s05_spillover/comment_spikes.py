"""Task 49 — Comment-section spike detection for accusation phrases.

Scan comment sections for sudden spikes in shared accusation phrases
("views k liye", "suboot", "fake", rival handles) that expose hidden beef
before any creator responds. A spike is a rate jump against a baseline
window, not a raw count: ``current_rate / baseline_rate >= min_ratio``
with at least ``min_current`` matching comments in the current window.

Comments are plain dicts: ``{"author", "text", "at", "section_url",
"platform"}`` — the shape collectors emit (task 14 snapshots). Rival
handles are passed in by the caller (the graph owns them); the default
phrase list is the SOP's own set plus near-synonyms, overridable.

Phrase matching is variant-folded through s07's task-62 normaliser:
"\"saboot\" / \"sabot\" / \"subot\"" all fold to "\"suboot\"", "\"fek\"" to
"\"fake\"", so a Roman-Urdu spelling-variant flood spikes exactly like
the canonical-spelling flood. The reported ``phrase`` stays the
caller's original phrase string; only the matching is canonicalised.
"""

from __future__ import annotations

from .models import CommentSpike
from .textutil import contains_phrase

try:  # s07 task-62 normaliser: folds Roman-Urdu spelling variants
    # ("saboot"/"sabot" -> "suboot", "fek" -> "fake") so a variant flood
    # spikes exactly like the canonical-spelling flood. Precedent: s03
    # imports s07 the same way (slices/s03_graph/entities.py).
    from s07_gates.normalize import normalize_text as _fold_variants
except ImportError:  # pragma: no cover - s07 missing; local fallback
    # Minimal fold for the accusation vocabulary only, mirroring s07's
    # VARIANT_MAP for these tokens, so matching never silently degrades
    # to light normalisation alone.
    _FALLBACK_VARIANTS = {
        "saboot": "suboot", "sabot": "suboot", "subot": "suboot",
        "sabut": "suboot", "fek": "fake", "feik": "fake", "feke": "fake",
        "scriptd": "scripted", "skripted": "scripted", "lye": "liye",
        "dramay": "drama",
    }

    def _fold_variants(text: str) -> str:  # noqa: F811
        from .textutil import normalize_text as _light

        return " ".join(
            _FALLBACK_VARIANTS.get(tok, tok) for tok in _light(text).split()
        )


def _canonical(text: str) -> str:
    """Comment/phrase text with spelling variants folded to canonical form."""
    return _fold_variants(text or "")


def _contains_canonical(text: str, phrase: str) -> bool:
    """True when the canonical phrase occurs in the canonical text."""
    n_text = _canonical(text)
    n_phrase = _canonical(phrase)
    return bool(n_phrase) and n_phrase in n_text

ACCUSATION_PHRASES = (
    "views k liye",
    "suboot",
    "fake",
    "scripted",
    "proof",
    "jhoot",
    "drama",
)


def _phrase_rate(comments: list[dict], phrase: str) -> tuple[int, float]:
    # Variant-folded matching (task 49 fix): "saboot dikhao" counts toward
    # the "suboot" phrase, "fek" toward "fake", and so on — the phrase
    # label reported is still the caller's original phrase string.
    count = sum(1 for c in comments if _contains_canonical(c.get("text", ""), phrase))
    rate = count / len(comments) if comments else 0.0
    return count, rate


def detect_spikes(
    current_comments: list[dict],
    baseline_comments: list[dict],
    phrases: tuple[str, ...] = ACCUSATION_PHRASES,
    rival_handles: tuple[str, ...] = (),
    min_ratio: float = 3.0,
    min_current: int = 3,
    window_start: str = "",
    window_end: str = "",
) -> list[CommentSpike]:
    """Detect accusation-phrase spikes in one comment section.

    Rival handles are treated as phrases too (a handle flooding the
    section is itself a signal). A phrase with a zero baseline rate spikes
    only when its current count reaches ``min_current`` — a single stray
    comment is never a spike. Results are sorted by ratio, highest first.
    """
    all_phrases = list(phrases) + [h for h in rival_handles if h]
    platform = current_comments[0].get("platform", "") if current_comments else ""
    section = current_comments[0].get("section_url", "") if current_comments else ""
    spikes: list[CommentSpike] = []
    for phrase in all_phrases:
        cur_count, cur_rate = _phrase_rate(current_comments, phrase)
        if cur_count < min_current:
            continue
        base_count, base_rate = _phrase_rate(baseline_comments, phrase)
        if base_rate <= 0:
            # No baseline presence at all: a genuine emergence, not a ratio.
            ratio = float(cur_count)
        else:
            ratio = cur_rate / base_rate
        if ratio < min_ratio:
            continue
        spikes.append(
            CommentSpike(
                phrase=phrase,
                platform=platform,
                section_url=section,
                baseline_rate=round(base_rate, 4),
                current_rate=round(cur_rate, 4),
                ratio=round(ratio, 2),
                current_count=cur_count,
                window_start=window_start,
                window_end=window_end,
            )
        )
    spikes.sort(key=lambda s: s.ratio, reverse=True)
    return spikes


def scan_sections(
    comments_by_section: dict[str, list[dict]],
    baseline_by_section: dict[str, list[dict]],
    **kwargs,
) -> dict[str, list[CommentSpike]]:
    """Run :func:`detect_spikes` per comment section (one URL = one section)."""
    return {
        section: detect_spikes(comments, baseline_by_section.get(section, []), **kwargs)
        for section, comments in comments_by_section.items()
    }
