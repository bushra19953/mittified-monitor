"""Roman-Urdu / Hindi / English spelling-variant normalization (SOP task 62).

Runs BEFORE clustering so staggered spellings of the same creator, slang word,
or accusation phrase merge into one thread. Pure text munging — no network,
no AI calls, no paid services.

Rules, in order:
  1. lowercase
  2. strip diacritics (NFKD)
  3. underscore is a separator ("creator_alpha" -> "creator alpha";
     handle-style and display-style names merge)
  4. transliterate Urdu-script / Devanagari tokens to Roman (see below)
  5. collapse runs of 3+ repeated characters to 1 ("yaaaar" -> "yar",
     which the variant map then folds to "yaar"). Genuine doubles are
     kept: a 2-letter run is never collapsed, so "yaar" stays "yaar".
  6. fold curated variant spellings to one canonical token
     ("kia" -> "kya", "saboot" -> "suboot", "fek" -> "fake")
  7. collapse whitespace

Script transliteration (task 62, closed 2026-12-06): Urdu-script and
Devanagari tokens are converted to Roman BEFORE the variant fold, so a
script twin merges with its Roman twin ("ثبوت چاہیے" and "सबूत चाहिए"
both become "suboot chahiye"). Two layers, both offline, zero
dependency, no API/key:
  * a whole-token word map for the known variant vocabulary (exact:
    ثبوت -> suboot, چاہیے -> chahiye, ہے -> hai, فیک -> fake, ...);
  * a character-level transliteration fallback for anything else
    (Urdu alphabet incl. aspirate digraphs بھ/پھ/تھ/...; Devanagari
    consonants + vowel signs with inherent-'a' handling and the
    Hindi/Urdu schwa rule — a word-final *inherent* 'a' is dropped,
    a vowel-sign 'a' is kept, so फेक -> "phek" but ड्रामा -> "drama").
Transliterated output then runs through the same VARIANT_MAP, so
"sbut" (char-map fallback for ثبوت) still folds to "suboot".

What this does NOT do (documented limitation): the character maps are
approximate for words outside the known vocabulary — Urdu script does
not write short vowels, so the fallback guesses them (و -> "u" except
word-initial "w"; ع -> "a"), and Devanagari conjuncts/nukta beyond the
table fall back to their base consonant. A script twin of an *unknown*
word may transliterate to a near-miss rather than an exact merge; the
known vocabulary (proof/accusation/drama words, common function words,
creator-name patterns) merges exactly. That is the remaining boundary.

Library investigation (2026-12-06, scratch venv, real installs):
  * indic-transliteration 2.3.108 — installs and transliterates
    Devanagari (सबूत -> ITRANS "sabUta", चाहिए -> "chAhie"), but it
    has NO Urdu-script scheme at all, and its Devanagari output still
    needs the same roman fold (long-vowel + trailing-'a') the built-in
    map does in one step. Rejected as a dependency: it covers only
    half the scripts and buys nothing the built-in map does not do.
  * transliterate 1.10.2 — no Urdu or Hindi language pack
    (LanguagePackNotFound for 'ur' and 'hi'). Dead end.
  * urduhack and similar model-backed options were not adopted: they
    download pretrained models at runtime (not offline-first) and add
    a heavy dependency for what a mapping already covers.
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
    # transliteration outputs (task 62): the character-map fallback for a
    # script token lands on these spellings, which then fold to canonical.
    "sbut": "suboot",    # Urdu-script ثبوت via char map (word map is exact)
    "chahie": "chahiye",  # Urdu-script چاہیے via char map
    "fik": "fake",       # Urdu-script فیک via char map
    "phek": "fake",      # Devanagari फेक via char map (ph -> f)
    "dramah": "drama",   # Urdu-script ڈرامہ via char map (final ہ -> h)
    "daki": "ducky",     # Devanagari डकी / Urdu-script ڈکی for "ducky"
    "hain": "hai",       # Roman-Urdu variant of "hai"
    "pruf": "proof",     # Urdu-script پروف via char map
}

# Whole-token map for the known variant vocabulary in Urdu script.
# Checked before the character map: exact merge for the words the SOP
# cares about (proof / accusation / drama vocabulary + common function
# words). Keys are the Urdu-script token as written (diacritics already
# stripped by NFKD in normalize_text).
SCRIPT_WORD_MAP: dict[str, str] = {
    "ثبوت": "suboot",
    "چاہیے": "chahiye",
    "چاہئے": "chahiye",
    "ہے": "hai",
    "ہیں": "hai",
    "یہ": "yeh",
    "وہ": "woh",
    "کیا": "kya",
    "نہیں": "nahi",
    "فیک": "fake",
    "ڈرامہ": "drama",
    "ڈرامے": "drama",
    "بھائی": "bhai",
    "ڈکی": "ducky",
    "پروف": "proof",
    "دو": "do",
}

# Urdu-script (Perso-Arabic) alphabet -> Roman. Single characters; the
# aspirate digraphs below are checked first. و is "u" as a vowel and "w"
# word-initially; ہ is "h" everywhere (final-ہ words fold via
# VARIANT_MAP, e.g. "dramah" -> "drama"); ء/ئ are silent hamza carriers.
_URDU_CHARS: dict[str, str] = {
    "ا": "a", "آ": "aa", "ب": "b", "پ": "p", "ت": "t", "ٹ": "t",
    "ث": "s", "ج": "j", "چ": "ch", "ح": "h", "خ": "kh", "د": "d",
    "ڈ": "d", "ذ": "z", "ر": "r", "ڑ": "r", "ز": "z", "ژ": "zh",
    "س": "s", "ش": "sh", "ص": "s", "ض": "z", "ط": "t", "ظ": "z",
    "ع": "a", "غ": "gh", "ف": "f", "ق": "q", "ک": "k", "ك": "k",
    "گ": "g", "ل": "l", "م": "m", "ن": "n", "ں": "n", "و": "u",
    "ہ": "h", "ھ": "h", "ی": "i", "ي": "i", "ے": "e", "ۓ": "e",
    "ء": "", "ئ": "", "ۃ": "h", "ۀ": "h",
}
_URDU_ASPIRATES: dict[str, str] = {
    "بھ": "bh", "پھ": "ph", "تھ": "th", "ٹھ": "th", "جھ": "jh",
    "چھ": "chh", "دھ": "dh", "ڈھ": "dh", "کھ": "kh", "گھ": "gh",
    "رھ": "rh", "لھ": "lh", "مھ": "mh", "نھ": "nh",
}

# Devanagari -> Roman. Long vowels map to their short Roman form
# (ा -> "a", ू -> "u") so the output feeds the same VARIANT_MAP as
# Roman input ("sabut" -> "suboot"). Consonants carry an inherent "a"
# unless the next character is a virama or a vowel sign; a word-final
# *inherent* "a" is dropped (schwa rule), a vowel-sign "a" is kept.
_DEVANAGARI_CONSONANTS: dict[str, str] = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h",
    # Note: conjuncts (क्ष, त्र, ज्ञ) are NOT listed — they are three
    # code points (consonant + virama + consonant) and the virama path
    # below spells them out (क्ष -> "ksh", त्र -> "tr").
}
_DEVANAGARI_NUKTA: dict[str, str] = {  # base consonant + nukta (U+093C)
    "क": "q", "ख": "kh", "ग": "gh", "ज": "z", "फ": "f", "ड": "r", "ढ": "rh",
}
_DEVANAGARI_VOWELS: dict[str, str] = {
    "अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
    "ऑ": "o", "ऍ": "e",  # precomposed; NFKD splits them into ओ/ए + nukta
}
_DEVANAGARI_SIGNS: dict[str, str] = {
    "ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u",
    "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "n", "ः": "h", "ँ": "n",
}
_DEVANAGARI_VIRAMA = "्"
_DEVANAGARI_NUKTA_MARK = "़"

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")
_URDU_SCRIPT_RE = re.compile(r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]")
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


def _transliterate_urdu_token(token: str) -> str:
    """Urdu-script token -> Roman (char-level fallback, task 62).

    The whole-token SCRIPT_WORD_MAP is checked first (exact for the
    known vocabulary); anything else is spelled out letter by letter.
    Aspirate digraphs (consonant + ھ) are consumed as one unit. و is
    "w" word-initially and "u" elsewhere. Characters outside the map
    (e.g. ASCII letters in a mixed token) pass through unchanged.
    """
    if token in SCRIPT_WORD_MAP:
        return SCRIPT_WORD_MAP[token]
    out: list[str] = []
    i = 0
    while i < len(token):
        pair = token[i:i + 2]
        if pair in _URDU_ASPIRATES:
            out.append(_URDU_ASPIRATES[pair])
            i += 2
            continue
        ch = token[i]
        if ch == "و" and i == 0:
            out.append("w")
        elif ch in _URDU_CHARS:
            out.append(_URDU_CHARS[ch])
        elif ch.isascii():
            out.append(ch)
        # anything else (unmapped mark) is dropped, never invented
        i += 1
    return "".join(out)


def _transliterate_devanagari_token(token: str) -> str:
    """Devanagari token -> Roman (char-level, task 62).

    Walks the token left to right: a consonant takes its vowel sign if
    one follows, a virama if one follows (conjunct: no inherent "a"),
    otherwise its inherent "a". A word-final *inherent* "a" is dropped
    (schwa rule); a vowel-sign "a" is kept. Nukta consonants use the
    nukta table. ASCII letters pass through; unmapped marks drop.
    """
    out: list[str] = []
    last_was_inherent_a = False
    i = 0
    while i < len(token):
        ch = token[i]
        if ch in _DEVANAGARI_CONSONANTS:
            nxt = token[i + 1] if i + 1 < len(token) else ""
            if nxt == _DEVANAGARI_NUKTA_MARK:
                out.append(_DEVANAGARI_NUKTA.get(ch, _DEVANAGARI_CONSONANTS[ch]))
                i += 2
                last_was_inherent_a = False
                continue
            out.append(_DEVANAGARI_CONSONANTS[ch])
            if nxt == _DEVANAGARI_VIRAMA:
                i += 2  # conjunct: no vowel at all on this consonant
                last_was_inherent_a = False
                continue
            if nxt in _DEVANAGARI_SIGNS:
                out.append(_DEVANAGARI_SIGNS[nxt])
                i += 2
                last_was_inherent_a = False
                continue
            out.append("a")  # inherent vowel
            last_was_inherent_a = True
            i += 1
            continue
        if ch in _DEVANAGARI_VOWELS:
            out.append(_DEVANAGARI_VOWELS[ch])
            last_was_inherent_a = False
            i += 1
            continue
        if ch in _DEVANAGARI_SIGNS:
            out.append(_DEVANAGARI_SIGNS[ch])  # stray sign: keep its vowel
            last_was_inherent_a = False
            i += 1
            continue
        if ch in (_DEVANAGARI_VIRAMA, _DEVANAGARI_NUKTA_MARK):
            i += 1  # stray mark: drop
            continue
        if ch.isascii():
            out.append(ch)
            last_was_inherent_a = False
        i += 1
    if last_was_inherent_a and out and out[-1] == "a":
        out.pop()  # schwa rule: drop word-final inherent "a"
    return "".join(out)


def transliterate_token(token: str) -> str:
    """Roman form of one token: script tokens transliterate, others pass.

    Urdu-script and Devanagari tokens are converted to Roman; a token
    with no script characters is returned unchanged.
    """
    if _URDU_SCRIPT_RE.search(token):
        return _transliterate_urdu_token(token)
    if _DEVANAGARI_RE.search(token):
        return _transliterate_devanagari_token(token)
    return token


def normalize_token(token: str) -> str:
    """Normalize one token: lowercase, fold repeats, fold variant spelling.

    Underscore joins ("creator_alpha" -> "creatoralpha"), matching
    normalize_entity; script tokens transliterate first.
    """
    token = token.lower().replace("_", "")
    token = transliterate_token(token)
    token = _collapse_repeats(token)
    return VARIANT_MAP.get(token, token)


def normalize_text(text: str) -> str:
    """Normalize free text for clustering / phrase matching (task 62)."""
    if not text:
        return ""
    text = text.lower()
    text = text.replace("_", " ")
    # Transliterate script tokens FIRST, on the raw text: NFKD would
    # decompose script characters (ئ -> ی + hamza) and the combining
    # strip would eat Devanagari vowel signs, so neither may run before
    # this step. ASCII punctuation rides through the transliterator
    # untouched and is stripped by the steps below.
    tokens = [transliterate_token(tok) for tok in text.split()]
    text = _strip_diacritics(" ".join(tokens))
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
