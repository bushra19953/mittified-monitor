"""Entity extraction for packets — FIX 1 (clustering root cause).

Root cause: 0 of the packets in the live store carried
``metrics["entities"]``, so ``s07_gates.clustering.cluster_packets``
(entity-first by design) could only ever produce singletons and the
morning queue stayed empty forever.

This module populates ``metrics["entities"]`` with normalized entity
keys, using the shared ``normalize_entity`` from s07 (imported, never
duplicated). Extraction is deterministic text parsing of already-captured
public text — no network, no paid services, no login.

Sources, in order:
  1. creator handle / outlet (``packet.creator_handle``) — a URL handle
     such as ``https://ascendants.in/`` is reduced to its host first.
     On ``news``/``podcasts`` platforms the handle names an outlet, not
     a creator, so ``enrich_packets`` does NOT emit it there (two
     unrelated articles from one outlet must never merge on it).
  2. @mentions and description-credit names (reuses ``discovery``).
  3. all-caps acronyms in the original text (``FWICE``, ``FIR``) —
     generic shout words (``TV``, ``LIVE``, ``BREAKING``) excluded.
  4. quoted phrases (``'Jo Bachay Hain Sang Samait Lo'``) — titles are
     Title Case, so capitalised-word runs are NOT used: in a headline
     every word is capitalised and the signal is worthless.
  5. recurring multi-word phrases mined across the packet list
     (``enrich_packets``): a bigram/trigram that recurs in >= 2 packets
     is a shared topic, e.g. ``pakistani shows`` across six outlets'
     FWICE articles.

SALIENCE FILTER (the lesson of the first proof run): without one, the
entity rule chains everything into a single mega-cluster — a shared
outlet handle, a wire-agency acronym (``ANI``, ``ABC``) or a formulaic
headline bigram (``arrested for``) is enough to fuse unrelated packets
inside the 72 h window, and union-find transitivity does the rest (the
first run put 1,216 of 1,601 packets in one cluster). So
``enrich_packets`` applies TWO uniform rules to every entity key,
whatever its source:
  (a) document frequency: a key survives only when at most
      ``MAX_DOC_FRACTION`` of the corpus carries it (40 of 1,601).
      Standing topics (``ducky bhai`` in 186, ``rajab butt`` in 135)
      drop out; real stories (FWICE in 5, ``jyoti malhotra`` in 36)
      stay.
  (b) handle concentration: a key carried by at most 2 distinct creator
      handles in >= 5 packets is source vocabulary, not a story — a
      show/host/outlet name (``shehzadghias``, ``tbtpodcast``,
      ``thetimesofindia``) recurs across one show's episodes about
      different topics, and merging on it fuses the whole show into one
      blob (measured: 277 packets from 2 podcast handles). A genuine
      small story (``bachay row`` in 2 packets, 2 handles) is below the
      5-packet floor and survives; a cross-source story (FWICE in 6
      outlets) clears the handle bar. Recurring phrases additionally
      need at least one token that is itself not wallpaper (token
      document frequency <= ceiling) and no preposition at either edge,
      so ``arrested for`` and ``after 100`` never become entities.

``extract_entities`` (per-packet, no corpus) still returns the complete
set — the filters live in ``enrich_packets``, where the corpus exists.

NOTE on the concurrent FIX 2: while this fix was being built, the s07
clustering module gained a text fallback (overlap >= 0.25 + >= 4 shared
content tokens, and a same-creator rule) that already merges some
packets with no entities at all. Entity clustering remains the primary
rule; the proof script therefore reports both the full
``cluster_packets`` result and the entity-rule-only clusters, so the
two fixes' contributions stay separable.

Entity keys are the ``normalize_entity`` join form (``"Ducky Bhai"`` ->
``"duckybhai"``), which is idempotent under s07's ``packet_entities``:
it re-normalizes each stored key and gets the same key back.

Pure functions only: ``enrich_packets`` returns NEW AssetPacket objects
and never mutates its inputs.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

from mittified_monitor.core.models import AssetPacket

from s07_gates.clustering import STOPWORDS
from s07_gates.normalize import normalize_entity, normalize_text, normalize_tokens

from .discovery import extract_description_credits, extract_mentions

# --- tunables -----------------------------------------------------------------
# A phrase must recur in at least this many packets to count as shared.
MIN_DOCS = 2
# ... and in no more than this fraction of the corpus, or it is standing
# wallpaper (a creator name, a feed query term) rather than one event.
MAX_DOC_FRACTION = 0.025
# Handle-concentration filter: an entity carried by at most this many
# distinct creator handles is source vocabulary, not a story, once it
# appears in at least CONCENTRATION_MIN_DOCS packets.
CONCENTRATION_MAX_HANDLES = 2
CONCENTRATION_MIN_DOCS = 5

# Tokens that mark a phrase as surface, not story: platform / feed words.
# Deliberately NOT "show"/"shows": "pakistani shows" is a real topic.
GENERIC_TOKENS = {
    "youtube", "youtuber", "youtubers", "instagram", "facebook", "tiktok",
    "twitter", "netflix", "google", "whatsapp", "telegram", "reddit",
    "video", "videos", "channel", "channels", "watch", "subscribe",
    "subscriber", "subscribers",
}

# Extra edge stopwords for phrase mining, beyond s07's STOPWORDS:
# prepositions / connectives. A phrase may not START or END on one, so
# "arrested for" and "after 100" never become entities.
PHRASE_EDGE_STOPWORDS = STOPWORDS | {
    "for", "from", "with", "by", "at", "as", "into", "over", "under",
    "after", "before", "between", "against", "amid", "via", "per",
    "than", "then", "when", "while", "upon", "among", "without",
}

# All-caps tokens that are headline shouting, not entities.
ACRONYM_EXCLUDE = {
    "TV", "LIVE", "NEWS", "VIDEO", "WATCH", "BREAKING", "EXCLUSIVE",
    "UPDATE", "UPDATES", "FULL", "HD", "AM", "PM",
}

_ACRONYM_RE = re.compile(r"\b[A-Z]{3,}\b")
_QUOTE_RE = re.compile(r"""["'\u2018\u2019\u201c\u201d]([^"'\u2018\u2019\u201c\u201d]{3,120})["'\u2018\u2019\u201c\u201d]""")


def _handle_key(handle: str) -> str:
    """Normalized entity key for a creator handle / outlet name.

    URL handles (``https://ascendants.in/``) reduce to their host first,
    so the key is ``ascendantsin`` rather than ``httpsascendantsin``.
    """
    handle = (handle or "").strip()
    if not handle:
        return ""
    if "://" in handle:
        host = urlparse(handle).netloc or handle
        host = host.removeprefix("www.")
        return normalize_entity(host.replace(".", " "))
    return normalize_entity(handle)


def _quoted_phrases(text: str) -> list[str]:
    """Quoted multi-word phrases as entity keys."""
    out: list[str] = []
    for m in _QUOTE_RE.finditer(text or ""):
        tokens = normalize_tokens(m.group(1))
        if len(tokens) < 2:
            continue
        if tokens[0] in PHRASE_EDGE_STOPWORDS or tokens[-1] in PHRASE_EDGE_STOPWORDS:
            continue
        key = "".join(tokens)
        if key and key not in out:
            out.append(key)
    return out


def _acronyms(text: str) -> list[str]:
    """All-caps tokens (>= 3 letters) as entity keys, shouting excluded."""
    out: list[str] = []
    for tok in _ACRONYM_RE.findall(text or ""):
        if tok in ACRONYM_EXCLUDE:
            continue
        key = normalize_entity(tok)
        if key and key not in out:
            out.append(key)
    return out


def extract_entities(text: str = "", creator_handle: str = "",
                     description: str = "", include_handle: bool = True) -> list[str]:
    """Normalized entity keys for one packet (per-packet sources only).

    Covers the handle/outlet, @mentions, description credits, acronyms
    and quoted phrases. Recurring-phrase mining needs the whole corpus
    and lives in :func:`enrich_packets`. Returns sorted, deduplicated
    keys; ``[]`` when nothing is extractable. ``include_handle=False``
    skips the handle key (used for outlet feeds: see ``enrich_packets``).
    """
    found: list[str] = []

    def _add(key: str) -> None:
        if key and key not in found:
            found.append(key)

    if include_handle:
        _add(_handle_key(creator_handle))
    for source_text in (text or "", description or ""):
        for name in extract_mentions(source_text):
            _add(normalize_entity(name))
        for name in extract_description_credits(source_text):
            _add(normalize_entity(name))
        for key in _acronyms(source_text):
            _add(key)
        for key in _quoted_phrases(source_text):
            _add(key)
    return sorted(found)


def _candidate_phrases(tokens: list[str]):
    """Bigrams/trigrams of one packet's normalized tokens, filtered."""
    for n in (2, 3):
        for i in range(len(tokens) - n + 1):
            gram = tuple(tokens[i:i + n])
            if gram[0] in PHRASE_EDGE_STOPWORDS or gram[-1] in PHRASE_EDGE_STOPWORDS:
                continue
            if any(len(t) < 2 for t in gram):
                continue
            if any(t.startswith(("@", "#")) for t in gram):
                continue  # @mentions / #tags are entities by their own
            # path (extract_entities); a stray "@" token must never join
            # into a phrase key ("@" + "pubgmpk" -> "@pubgmpk").
            if any(t in GENERIC_TOKENS for t in gram):
                continue
            if all(t.isdigit() for t in gram):
                continue
            yield gram


def _token_doc_frequencies(packets: list[AssetPacket]) -> dict[str, int]:
    """Document frequency per normalized token (one packet counts once)."""
    counts: dict[str, int] = {}
    for packet in packets:
        tokens = set(normalize_tokens(packet.text or ""))
        description = (packet.metrics or {}).get("description")
        if description:
            tokens |= set(normalize_tokens(str(description)))
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1
    return counts


def _packet_tokens(packet: AssetPacket) -> list[str]:
    tokens = normalize_tokens(packet.text or "")
    description = (packet.metrics or {}).get("description")
    if description:
        tokens = tokens + normalize_tokens(str(description))
    return tokens


def _ceiling(n: int, min_docs: int = MIN_DOCS,
             max_doc_fraction: float = MAX_DOC_FRACTION) -> int:
    """Max documents an entity may appear in and still be salient."""
    return max(min_docs, int(n * max_doc_fraction))


def mine_recurring_phrases(packets: list[AssetPacket],
                           min_docs: int = MIN_DOCS,
                           max_doc_fraction: float = MAX_DOC_FRACTION,
                           ) -> dict[tuple[str, ...], int]:
    """Phrases recurring across packets, with document counts.

    A phrase qualifies when it appears in >= ``min_docs`` packets and in
    no more than ``max_doc_fraction`` of the corpus, AND at least one of
    its tokens is itself not wallpaper (token document frequency at or
    below the same ceiling) — so a phrase built only from corpus-common
    words (``arrested for``) never qualifies however often it recurs.
    Counts are document frequencies (one packet counts once per phrase,
    however often the phrase repeats inside it).
    """
    n = len(packets)
    if n == 0:
        return {}
    ceiling = _ceiling(n, min_docs, max_doc_fraction)
    token_df = _token_doc_frequencies(packets)
    doc_counts: dict[tuple[str, ...], int] = {}
    for packet in packets:
        for gram in set(_candidate_phrases(_packet_tokens(packet))):
            doc_counts[gram] = doc_counts.get(gram, 0) + 1
    return {g: c for g, c in doc_counts.items()
            if min_docs <= c <= ceiling
            and any(token_df.get(t, 0) <= ceiling for t in g)}


def enrich_packets(packets: list[AssetPacket],
                   min_docs: int = MIN_DOCS,
                   max_doc_fraction: float = MAX_DOC_FRACTION,
                   ) -> list[AssetPacket]:
    """Return packets with ``metrics["entities"]`` populated.

    Per-packet extraction (handle, mentions, credits, acronyms, quoted
    phrases) plus the corpus-mined recurring phrases that occur in each
    packet's text. Existing ``metrics["entities"]`` entries are kept
    (unioned, re-normalized). Then TWO uniform salience rules are applied
    to every key whatever its source (see the module docstring): the
    document-frequency ceiling, and the handle-concentration rule. Without
    them a shared show/host/outlet name fuses unrelated packets and
    union-find transitivity builds one mega-cluster (measured: 1,216 of
    1,601 packets on the first run, 974 after the frequency ceiling
    alone). One more exclusion: on ``news``/``podcasts`` platforms the
    handle names an outlet, not a creator — two unrelated articles from
    the same outlet must never merge on it (measured false merge: an
    iDiva Ramayana-trailer piece chaining onto the FWICE cluster via
    ``idiva``), so the handle key is not emitted for those platforms.
    Inputs are never mutated: new AssetPacket objects are returned with
    a copied ``metrics`` dict.
    """
    recurring = mine_recurring_phrases(packets, min_docs, max_doc_fraction)
    ceiling = _ceiling(len(packets), min_docs, max_doc_fraction)

    # First pass: complete candidate sets, then the salience filters.
    candidate_sets: list[set[str]] = []
    for packet in packets:
        metrics = packet.metrics or {}
        entities: set[str] = set()
        for raw in metrics.get("entities") or []:
            key = normalize_entity(str(raw))
            if key:
                entities.add(key)
        description = metrics.get("description")
        include_handle = (packet.platform or "").lower() not in {"news", "podcasts"}
        entities.update(extract_entities(
            packet.text or "", packet.creator_handle or "",
            str(description) if description else "",
            include_handle=include_handle))
        packet_grams = set(_candidate_phrases(_packet_tokens(packet)))
        for gram in packet_grams:
            if gram in recurring:
                entities.add("".join(gram))
        candidate_sets.append(entities)

    key_df: dict[str, int] = {}
    key_handles: dict[str, set[str]] = {}
    for packet, entities in zip(packets, candidate_sets):
        handle_key = normalize_entity(packet.creator_handle or "")
        for key in entities:
            key_df[key] = key_df.get(key, 0) + 1
            if handle_key:
                key_handles.setdefault(key, set()).add(handle_key)
    salient = set()
    for key, count in key_df.items():
        if count > ceiling:
            continue
        handles = key_handles.get(key) or set()
        if (handles and len(handles) <= CONCENTRATION_MAX_HANDLES
                and count >= CONCENTRATION_MIN_DOCS):
            continue
        salient.add(key)

    enriched: list[AssetPacket] = []
    for packet, entities in zip(packets, candidate_sets):
        metrics = dict(packet.metrics or {})
        metrics["entities"] = sorted(entities & salient)
        enriched.append(AssetPacket(
            packet_id=packet.packet_id,
            source_url=packet.source_url,
            captured_at=packet.captured_at,
            creator_handle=packet.creator_handle,
            platform=packet.platform,
            kind=packet.kind,
            text=packet.text,
            metrics=metrics,
            raw_path=packet.raw_path,
            blocked_reason=packet.blocked_reason,
        ))
    return enriched
