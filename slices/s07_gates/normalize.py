"""Roman-Urdu / Hindi / English spelling-variant normalization (SOP task 62).

Runs BEFORE clustering so staggered spellings of the same creator, slang word,
or accusation phrase merge into one thread. Pure text munging — no network,
no AI calls, no paid services.

Rules, in order:
  1. lowercase
  2. strip diacritics (NFKD)
  3. collapse runs of 3+ repeated characters to 1 ("yaaaar" -> "yar",
     which the variant map then folds to "yaar"). Genuine doubles are
     kept: a 2-letter run is never collapsed, so "yaar" stays "yaar".
  4. fold curated variant spellings to one canonical token
     ("kia" -> "kya", "saboot" -> "suboot", "fek" -> "fake")
  5. collapse whitespace

What this does NOT do (documented limitation): it does not transliterate
Urdu-script text to Roman Urdu. A packet written in Urdu script keeps its
own tokens and will not merge with its Roman-Urdu twin unless an upstream
transliteration step supplies a Roman form. That step is out of scope for
this slice (it belongs to the Gemini Web batch, SOP task 78).
"""

from __future__ import annotations

import re
import unicodedata

# Canonical spelling for the variant spellings seen across Desi commentary.
# Keys are the variant, values the canonical form. Deliberately small and
# inspectable (SOP task 16: plain-text rules Zubair can override).
VARIANT_MAP: dict[str, str] = {
    # question / negation
    "kia": "kya",
    "kyaa": "kya",
    "nhi": "nahi",
    "nhe": "nahi",
    "nahin": "nahi",
    "ni": "nahi",
    # address / people
    "bhaai": "bhai",
    "bhaiya": "bhai",
    "bhae": "bhai",
    "yar": "yaar",
    "ladki": "larki",
    # verbs / auxiliaries
    "hae": "hai",
    "hy": "hai",
    "kay": "ke",
    "k": "ke",
    # proof / accusation vocabulary (SOP tasks 49, 51, 68)
    "saboot": "suboot",
    "sabot": "suboot",
    "subot": "suboot",
    "sabut": "suboot",
    "fek": "fake",
    "feik": "fake",
    "feke": "fake",
    "scriptd": "scripted",
    "skripted": "scripted",
    "lye": "liye",
    # drama vocabulary
    "dramay": "drama",
    "dramabazi": "drama",
    # interjections
    "aray": "arey",
    "arre": "arey",
}

# Tokens stripped from the END of an entity name before canonicalisation
# ("CreatorAlpha Official" and "CreatorAlpha" are the same creator).
ENTITY_SUFFIX_TOKENS = {"official", "yt", "tv", "pk"}

_REPEAT = re.compile(r"(.)\1{2,}")
_PUNCT = re.compile(r"[^\w@#\s]", re.UNICODE)
_WS = re.compile(r"\s+")


def _strip_diacritics(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _collapse_repeats(token: str) -> str:
    """Collapse runs of 3+ identical chars to 1 ('yaaaar' -> 'yar').

    A 3+ run is emphasis shouting, not spelling; genuine doubles (2)
    are preserved so 'yaar' never becomes 'yar' by this rule alone —
    the variant map then folds 'yar' -> 'yaar' anyway.
    """
    return _REPEAT.sub(r"\1", token)


def normalize_token(token: str) -> str:
    """Normalize one token: lowercase, fold repeats, fold variant spelling."""
    token = token.lower()
    token = _collapse_repeats(token)
    return VARIANT_MAP.get(token, token)


def normalize_text(text: str) -> str:
    """Normalize free text for clustering / phrase matching (task 62)."""
    if not text:
        return ""
    text = _strip_diacritics(text).lower()
    text = _PUNCT.sub(" ", text)
    tokens = [_collapse_repeats(tok) for tok in text.split()]
    tokens = [VARIANT_MAP.get(tok, tok) for tok in tokens]
    return _WS.sub(" ", " ".join(tokens)).strip()


def normalize_tokens(text: str) -> list[str]:
    """Normalized text as a token list (for overlap / phrase matching)."""
    return normalize_text(text).split()


def normalize_entity(name: str) -> str:
    """Canonical key for a creator/entity name.

    'Ducky Bhai', 'ducky bhai', 'DuckyBhai' and 'ducky bhai official'
    all fold to 'duckybhai'. Returns '' for a blank name.
    """
    if not name:
        return ""
    tokens = normalize_text(name).replace("@", "").replace("#", "").split()
    while tokens and tokens[-1] in ENTITY_SUFFIX_TOKENS:
        tokens.pop()
    return "".join(tokens)


def canonical_phrase(phrase: str) -> tuple[str, ...]:
    """A phrase as a canonical token tuple, for set/dict comparison."""
    return tuple(normalize_tokens(phrase))
