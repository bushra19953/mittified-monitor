"""Source-account relevance (Bushra, 2026-12-08).

The monitor watches the SOURCE ACCOUNTS (the roster creators), not the
generic internet. Measured 2026-12-08: only 89 of 356 admitted leads
named a roster creator in the title, and off-brief junk sat at 10.0 —
Jyoti Malhotra (an Indian YouTuber, twice), a US-Iran war episode, an
HIV documentary, an Asad Toor regime-collapse episode. The junk came
from broad nets: the "Pakistani YouTuber" news query, the "YouTuber
FIR Pakistan" and "Indian YouTuber arrested" queries, general
subreddits, and general podcast feeds.

Two halves of the fix live here (the news queries were dropped from
the config itself; this module is the admission half):

  - ``build_roster_entities``: the roster-entity set, built from the
    live sweep config (``[mirrors] instagram`` + ``[x] handles`` +
    ``[tiktok] handles`` + ``[facebook] pages``), the curated alias
    table (``s03_graph.curated_aliases`` — keys AND values), the
    curated display names, and the verified YouTube channel display
    names below. Everything is normalized with ``s07 normalize_entity``
    — the same normalizer lead entities already use — so 'Ducky Bhai',
    '@duckybhai' and 'duckybhai' are one key.
  - ``lead_roster_match``: the three-way tie check. A lead is on-brief
    when ANY of: (a) its entities intersect the roster set, (b) its
    normalized title contains a roster name/handle, (c) any of its
    packets carries a creator_handle in the roster set. The title
    check is what saves a lead whose entities are empty (e.g.
    lead-cluster-022: entities=[], title "Ducky Bhai's Father VERY
    ANGRY..."); the handle check is what saves a roster creator's own
    post whose title names nobody (e.g. a Soomro Says gaming clip).

What is NOT in the roster, deliberately:

  - Linked family (basilmaaz / kamilmaaz / sabamaaz): Maaz Safder's
    relatives, NOT Maaz Safder — the curated-aliases module says so,
    and they stay out here too.
  - Commenters, mention nodes, and one-off names from the store: the
    roster comes from config + the curated table + verified channel
    names only, never from mined store handles (the store's YouTube
    handles include 167 commenter accounts — deriving the roster from
    the store would let the junk vote itself in).

YouTube channel display names (``YOUTUBE_CHANNEL_NAMES``): the 12
roster channels, each verified live by RSS feed title in rounds 1-2
(2026-12-06/07) and recorded in the template comments of
``slices/s02_sweep/config.py``. No network is needed to read them:
they are transcribed here with that provenance. ``YOUTUBE_FIRST_TOKEN``
holds the bare first token of the three names whose second word is
generic ('KHABRI 2.0' -> 'khabri', 'Soomro Says' -> 'soomro',
'Awesamo Family' -> 'awesamo'): a title saying just "Khabri" or
"Soomro" still ties, and those tokens are distinctive enough that a
false tie needs a story about a police informer ('khabri' is also the
Urdu word for one) — accepted, and the evidence gates still apply.

No-config behaviour: ``roster_from_data_dir`` returns ``None`` when
``<base>/config.ini`` does not exist, and the relevance gate then does
NOT evaluate (``GateContext.roster_tie`` stays ``None`` and the gate
passes). Fixture-based tests run on throwaway dirs with no config and
no real handles, so they must keep the old behaviour; the live data
dir always has config.ini. A run with no roster is visible in the
stage result (``"relevance_roster": null``) — never silent.
"""

from __future__ import annotations

import configparser
import os

from s03_graph.curated_aliases import ALIAS_TO_CANONICAL, CURATED_GROUPS

from .normalize import normalize_entity

# Named refusal for the relevance gate (s07_gates.gates.relevance_gate).
RELEVANCE_BLOCKED_REASON = "off_brief_no_roster_entity"

# The 12 roster YouTube channels, display names verified live by RSS
# feed title — Mittified + Khabri 2.0 + Soomro Says (2026-12-06),
# Awesamo Family = Raza Samo (2026-12-07), and the round-2 eight
# (Shahveer Jafry, Zulqarnain Sikandar, Ukhano, Rahim Pardesi, Maaz
# Safder World, Ali Gul Pir, Thugs of Pakistan, Ducky Bhai,
# 2026-12-07). Transcribed from the verification comments in
# slices/s02_sweep/config.py; add a name here only after the same
# live RSS verification, never a guess.
YOUTUBE_CHANNEL_NAMES: tuple[str, ...] = (
    "Mitti Fied",
    "KHABRI 2.0",
    "Soomro Says",
    "Awesamo Family",
    "Raza Samo",
    "Shahveer Jafry",
    "Zulqarnain Sikandar",
    "Ukhano",
    "Rahim Pardesi",
    "Maaz Safder World",
    "Ali Gul Pir",
    "Thugs of Pakistan",
    "Ducky Bhai",
)

# Bare first tokens of the channel names whose second word is generic
# and never appears in a title the same way ('2.0', 'Says', 'Family').
# See the module docstring for the accepted 'khabri' caveat.
YOUTUBE_FIRST_TOKENS: tuple[str, ...] = ("khabri", "soomro", "awesamo")


def _cfg_handles(cfg: configparser.ConfigParser, section: str, key: str) -> list[str]:
    """Comma-separated config values as a cleaned list (no creation)."""
    raw = cfg.get(section, key, fallback="")
    return [item.strip() for item in raw.split(",") if item.strip()]


def build_roster_entities(cfg: configparser.ConfigParser) -> set[str]:
    """Roster-entity set from a parsed sweep config + curated aliases.

    Sources, all normalized with ``normalize_entity``: the config's
    Instagram mirrors, X handles, TikTok handles and Facebook pages;
    every curated alias (keys AND canonical values) and curated display
    name; the verified YouTube channel display names and their bare
    first tokens. Blank entries are dropped. Linked family is never
    added (see the module docstring).
    """
    roster: set[str] = set()
    for raw in (
        _cfg_handles(cfg, "mirrors", "instagram")
        + _cfg_handles(cfg, "x", "handles")
        + _cfg_handles(cfg, "tiktok", "handles")
        + _cfg_handles(cfg, "facebook", "pages")
    ):
        key = normalize_entity(raw)
        if key:
            roster.add(key)
    for alias, canonical in ALIAS_TO_CANONICAL.items():
        roster.add(alias)
        roster.add(canonical)
    for group in CURATED_GROUPS:
        key = normalize_entity(group.display_name)
        if key:
            roster.add(key)
    for name in YOUTUBE_CHANNEL_NAMES:
        key = normalize_entity(name)
        if key:
            roster.add(key)
    for token in YOUTUBE_FIRST_TOKENS:
        roster.add(token)
    return roster


def roster_from_data_dir(base: str | None) -> set[str] | None:
    """Roster set for a data dir, or ``None`` when it has no config.

    Reads ``<base>/config.ini`` read-only (never creates it) and
    builds the roster from it. ``None`` means the relevance gate is
    not evaluated for this run — see the module docstring.
    """
    if not base:
        return None
    path = os.path.join(base, "config.ini")
    if not os.path.exists(path):
        return None
    cfg = configparser.ConfigParser()
    cfg.read(path, encoding="utf-8")
    return build_roster_entities(cfg)


def lead_roster_match(
    *,
    title: str = "",
    entities: list | None = None,
    packets: list | None = None,
    roster: set[str] | None = None,
) -> str:
    """Why a lead ties to a roster creator, or ``""`` when it does not.

    Checks, in order: (a) a normalized entity in the roster set,
    (b) a roster name/handle as a substring of the normalized title,
    (c) a packet whose normalized creator_handle is in the roster set.
    The returned string names the tie (``"entity:duckybhai"``,
    ``"title:rajabbutt"``, ``"handle:khabri20"``) for auditability;
    the gate itself only needs it to be non-empty. ``roster=None``
    means "no roster supplied" and never matches.
    """
    if not roster:
        return ""
    for entity in entities or []:
        key = normalize_entity(str(entity))
        if key and key in roster:
            return f"entity:{key}"
    title_norm = normalize_entity(title or "")
    if title_norm:
        for name in sorted(roster):
            if name and name in title_norm:
                return f"title:{name}"
    for packet in packets or []:
        key = normalize_entity(getattr(packet, "creator_handle", "") or "")
        if key and key in roster:
            return f"handle:{key}"
    return ""
