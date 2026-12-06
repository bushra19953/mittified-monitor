"""Tests for normalize.py (SOP task 62)."""

from s07_gates.normalize import (
    canonical_phrase,
    normalize_entity,
    normalize_text,
    normalize_token,
    normalize_tokens,
)


def test_variant_spellings_fold_to_canonical():
    assert normalize_text("kia hua") == "kya hua"
    assert normalize_text("nhi pata") == "nahi pata"
    assert normalize_text("saboot do") == "suboot do"
    assert normalize_text("sabut chahiye") == "suboot chahiye"
    assert normalize_text("sabot kahan hai") == "suboot kahan hai"
    assert normalize_text("yeh fek hai") == "yeh fake hai"
    assert normalize_text("scriptd drama") == "scripted drama"


def test_repeated_letters_collapse():
    assert normalize_token("yaaaar") == "yaar"
    assert normalize_token("bhaaiii") == "bhai"
    # runs of 3+ collapse to 1, then the variant map applies if it matches
    assert normalize_text("views k liyeeee") == "views ke liye"


def test_k_lye_fold_to_ke_liye():
    assert normalize_text("views k liye") == "views ke liye"
    assert normalize_text("views k lye") == "views ke liye"


def test_case_and_punctuation_stripped():
    assert normalize_text("Proof? FULL Clip!") == "proof full clip"
    assert normalize_text("  Ducky   Bhai  ") == "ducky bhai"


def test_diacritics_stripped():
    assert normalize_text("café naïve") == "cafe naive"


def test_empty_and_blank():
    assert normalize_text("") == ""
    assert normalize_text("   ") == ""
    assert normalize_tokens("") == []


def test_normalize_entity_merges_spellings():
    assert normalize_entity("Creator Alpha") == normalize_entity("CreatorAlpha")
    assert normalize_entity("Creator Alpha") == normalize_entity("creator alpha")
    assert normalize_entity("Creator Alpha") == normalize_entity("@CreatorAlpha")
    assert normalize_entity("Creator Alpha Official") == normalize_entity("CreatorAlpha")
    assert normalize_entity("Creator Alpha YT") == normalize_entity("CreatorAlpha")
    assert normalize_entity("") == ""


def test_canonical_phrase_equality():
    assert canonical_phrase("proof?") == canonical_phrase("proof")
    assert canonical_phrase("Suboot do!") == canonical_phrase("suboot do")
    assert canonical_phrase("kia hua") == canonical_phrase("kya hua")


def test_underscore_is_a_separator():
    # Task 62 gap: handle-style and display-style names must merge.
    assert normalize_entity("creator_alpha") == normalize_entity("Creator Alpha")
    assert normalize_entity("creator_alpha") == "creatoralpha"
    assert normalize_text("creator_alpha") == "creator alpha"
    assert normalize_token("creator_alpha") == "creatoralpha"


def test_urdu_script_twins_merge_with_roman():
    # Task 62 gap: Urdu-script packets merge with their Roman-Urdu twin.
    assert normalize_text("ثبوت چاہیے") == "suboot chahiye"
    assert normalize_text("ثبوت چاہیے") == normalize_text("suboot chahiye")
    assert normalize_text("فیک ڈرامہ") == "fake drama"
    assert normalize_text("یہ فیک ہے") == "yeh fake hai"
    assert normalize_entity("ڈکی بھائی") == normalize_entity("Ducky Bhai")
    assert normalize_entity("ڈکی بھائی") == "duckybhai"
    # vocalised Urdu (harakat) and attached punctuation still merge
    assert normalize_text("ثَبوت") == "suboot"
    assert normalize_text("ثبوت!") == "suboot"


def test_devanagari_twins_merge_with_roman():
    # Task 62 gap: Devanagari packets merge with their Roman twin.
    assert normalize_text("सबूत चाहिए") == "suboot chahiye"
    assert normalize_text("सबूत चाहिए") == normalize_text("saboot chahiye")
    assert normalize_text("फेक ड्रामा") == "fake drama"
    assert normalize_text("फेक") == "fake"
    assert normalize_text("ड्रामा") == "drama"
    assert normalize_entity("डकी भाई") == normalize_entity("Ducky Bhai")


def test_script_fallback_transliteration():
    # Words outside the word map still transliterate via the char maps.
    assert normalize_text("پروف دو") == "proof do"
    assert normalize_text("ثبوت دو") == "suboot do"
