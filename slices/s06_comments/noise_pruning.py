"""Comment noise pruning (SOP task 55).

Human attention should only see comments that name rivals, demand proof,
cite timestamps, carry an accusation phrase, or ask a genuine question
(the question class is what task 58 reads curiosity from). Generic praise
and bot spam are dropped.

Classification labels (one per comment):
- "rival"      — names a rival creator / @handle from the entity list
- "proof"      — demands proof / a receipt / the full clip
- "timestamp"  — cites a timestamp (``2:34``) or a minute mark
- "accusation" — shared accusation phrase ("fake", "views k liye", ...)
- "question"   — a genuine question (``?`` + a question word); kept because
  task 58 reads curiosity from questions without accusation
- "praise"     — generic praise, dropped
- "spam"       — bot spam / promo / link-bait, dropped
- "other"      — everything else, dropped from the triage view

``prune_comments`` keeps only rival / proof / timestamp / accusation /
question. Everything it drops carries a reason so the prune is auditable.
"""

from __future__ import annotations

import re

from .comment_models import Comment

# --- Phrase sets (Roman-Urdu + English, from SOP tasks 49/55/65) --------
PROOF_PHRASES = (
    "suboot", "saboot", "sabot", "proof", "receipt", "evidence",
    "clip dikhao", "full video", "full clip", "poora video", "pura video",
    "dikhao", "show proof", "show the proof", "source", "link do",
    "screenshot", "ss dikhao", "video kahan", "kahan hai",
    "proof do", "saboot do", "suboot do", "receipts",
)

ACCUSATION_PHRASES = (
    "views k liye", "views ke liye", "views k liye hai",
    "fake", "scripted", "drama", "clout", "paise k liye",
    "jhoot", "jhoota", "jhooti", "lie", "liar", "exposed",
    "scam", "fraud", "staged", "acting", "naatak", "natak",
    "clickbait", "views ke liye", "fame k liye",
)

# Generic praise: matches only when the comment is (nearly) nothing else.
# A long comment that happens to contain "nice" is NOT praise-dropped.
PRAISE_TOKENS = (
    "nice", "great video", "love it", "love you", "amazing", "awesome",
    "best", "mashallah", "beautiful", "good video", "great", "superb",
    "wah", "kya baat", "zabardast", "bohat acha",
    "bohot acha", "nice video", "well done",
)

SPAM_PHRASES = (
    "subscribe", "check my channel", "earn money", "free followers",
    "make money", "click the link", "visit my", "promo code",
    "buy followers", "get rich", "dm me for", "whatsapp me",
    "investment", "double your money", "crypto signals",
)

_TIMESTAMP_RE = re.compile(r"\b\d{1,2}:\d{2}\b")
_MINUTE_RE = re.compile(
    r"\b(?:minute|min|mint)\s*\d{1,2}\b|\b\d{1,2}\s*(?:minute|min|mint)\b",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://|www\.|\.com\b|\.pk\b|bit\.ly|t\.co", re.IGNORECASE)
_EMOJI_ONLY_RE = re.compile(r"^[\W_]+$", re.UNICODE)
_REPEAT_CHAR_RE = re.compile(r"(.)\1{7,}")
_HANDLE_RE = re.compile(r"@[\w.]{2,}")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _contains_any(normed: str, phrases) -> bool:
    return any(p in normed for p in phrases)


def names_rival(text: str, entities: list[str], *, strict: bool = False) -> bool:
    """True when the comment names a rival: @handle or an entity name.

    Loose mode (default): any @-mention counts — an @-mention in a
    comment section is signal. Strict mode: the @handle must match one
    of the given entities (used by the friction gate, where a random
    @-mention must not count as targeting a specific rival).
    """
    raw = text or ""
    if strict:
        handles = [h[1:].lower() for h in _HANDLE_RE.findall(raw)]
        wanted = [(e or "").strip().lower() for e in entities or []]
        if any(h in wanted or any(w and w in h for w in wanted)
               for h in handles):
            return True
    elif _HANDLE_RE.search(raw):
        return True
    normed = _norm(raw)
    for entity in entities or []:
        name = (entity or "").strip().lower()
        if name and len(name) >= 3 and name in normed:
            return True
    return False


def demands_proof(text: str) -> bool:
    return _contains_any(_norm(text), PROOF_PHRASES)


def cites_timestamp(text: str) -> bool:
    return bool(_TIMESTAMP_RE.search(text or "") or _MINUTE_RE.search(text or ""))


def has_accusation(text: str) -> bool:
    return _contains_any(_norm(text), ACCUSATION_PHRASES)


QUESTION_WORDS = (
    "what", "when", "where", "why", "how", "which", "who",
    "kya", "kab", "kahan", "kis", "kaun", "kyun", "kyon", "kidhar",
)


def is_question(text: str) -> bool:
    """A genuine question: a '?' plus a question word.

    "nice video?" is not a question; "what happened?" is. This is what
    task 58 reads curiosity from, so questions survive the prune.
    """
    raw = text or ""
    if "?" not in raw:
        return False
    words = set(re.findall(r"[a-z]+", raw.lower()))
    return bool(words & set(QUESTION_WORDS))


def is_bot_spam(text: str) -> bool:
    """Bot-spam signals: promo phrases, link-only, emoji-only, char runs."""
    raw = text or ""
    normed = _norm(raw)
    if not normed:
        return True  # empty comment carries no signal
    if _contains_any(normed, SPAM_PHRASES):
        return True
    if _URL_RE.search(raw):
        # A bare link (or link + a couple of words) is link-bait, not signal.
        words = normed.split()
        if len(words) <= 4:
            return True
    if _EMOJI_ONLY_RE.match(raw.strip()):
        return True
    if _REPEAT_CHAR_RE.search(raw):
        return True
    return False


def is_generic_praise(text: str) -> bool:
    """Generic praise: short comment made of (almost) only praise tokens."""
    raw = (text or "").strip()
    if not raw:
        return True
    normed = _norm(raw)
    words = normed.split()
    if len(words) > 6:
        return False  # long comments are never "generic praise"
    if _contains_any(normed, PRAISE_TOKENS):
        # Every content word must be praise / emoji / a filler for it to count.
        fillers = {"video", "bro", "bhai", "sir", "please", "plz", "yaar"}
        content = [w.strip("!.,") for w in words if w.strip("!.,") not in fillers]
        praise_words = set()
        for token in PRAISE_TOKENS:
            praise_words.update(token.split())
        if content and all(w in praise_words for w in content):
            return True
        if len(words) <= 3 and _contains_any(normed, PRAISE_TOKENS):
            return True
    return False


def classify_comment(comment: Comment, entities: list[str] | None = None) -> str:
    """Classify one comment. Order matters: spam/praise are checked last
    so a comment that both praises AND demands proof keeps its signal."""
    text = comment.text or ""
    ents = entities or []
    if is_bot_spam(text):
        return "spam"
    if names_rival(text, ents):
        return "rival"
    if demands_proof(text):
        return "proof"
    if cites_timestamp(text):
        return "timestamp"
    if has_accusation(text):
        return "accusation"
    if is_question(text):
        return "question"
    if is_generic_praise(text):
        return "praise"
    return "other"


KEPT_LABELS = frozenset({"rival", "proof", "timestamp", "accusation", "question"})


def prune_comments(comments, entities: list[str] | None = None):
    """Split comments into kept (signal) and dropped (noise).

    Returns ``(kept, dropped)`` where each dropped entry is
    ``(comment, label, reason)`` so the prune stays auditable.
    """
    kept, dropped = [], []
    for comment in comments or []:
        label = classify_comment(comment, entities)
        if label in KEPT_LABELS:
            kept.append((comment, label))
        else:
            dropped.append((comment, label, f"pruned as {label}: no rival, "
                             "proof demand, timestamp, or accusation signal"))
    return kept, dropped
